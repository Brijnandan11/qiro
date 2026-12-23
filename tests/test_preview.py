import asyncio
import base64
import contextlib
import io
import json
import os
import shlex
import signal
import sys
import subprocess
import tempfile
import threading
import time
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import qiro_preview as preview
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks/scripts"))
import summarize_qiro_usage as usage_summary

# This suite drives the Linux pipeline: it runs the bash bin/qiro, reads it as
# text, uses /tmp paths and os.pread. Windows coverage lives in
# test_windows_migration.py.
if sys.platform == "win32":
    raise unittest.SkipTest("Linux-only suite; Windows coverage is in test_windows_migration.py")


def pcm_wav(seconds=1):
    return preview.make_wav(b"\0\0" * (16000 * seconds))


class PreviewConfigTests(unittest.TestCase):
    def test_defaults_are_bounded_and_one_at_a_time(self):
        self.assertEqual(preview.load_config({}), preview.PreviewConfig())

    def test_invalid_configuration_rejected(self):
        for env in (
            {"QIRO_PREVIEW_CHUNK_SECONDS": "4"},
            {"QIRO_PREVIEW_INTERVAL_SECONDS": "9"},
            {"QIRO_PREVIEW_MAX_CONCURRENT_REQUESTS": "2"},
        ):
            with self.subTest(env=env), self.assertRaises(ValueError):
                preview.load_config(env)


class AudioWindowTests(unittest.TestCase):
    def test_valid_pcm_window_is_standard_wav(self):
        payload = pcm_wav(2)
        with wave.open(io.BytesIO(payload), "rb") as source:
            self.assertEqual(source.getframerate(), 16000)
            self.assertEqual(source.getnchannels(), 1)
            self.assertEqual(source.getsampwidth(), 2)
            self.assertEqual(source.getnframes(), 32000)

    def test_parse_growing_recording_and_frame_alignment(self):
        with open("/tmp/qiro-test-growing.wav", "wb") as stream:
            stream.write(pcm_wav(1))
        fd = os.open("/tmp/qiro-test-growing.wav", os.O_RDONLY)
        try:
            layout = preview.parse_wav_layout(fd, os.fstat(fd).st_size)
            self.assertEqual(layout, (44, 2, 16000, 1))
            offset, frame_bytes, _rate, _channels = layout
            self.assertEqual((os.fstat(fd).st_size - offset) % frame_bytes, 0)
        finally:
            os.close(fd)
            os.unlink("/tmp/qiro-test-growing.wav")

    def test_incomplete_header_pauses_instead_of_reading_bad_audio(self):
        read_fd, write_fd = os.pipe()
        try:
            os.write(write_fd, b"RIFF\x00")
            self.assertIsNone(preview.parse_wav_layout(read_fd, 5))
        finally:
            os.close(read_fd)
            os.close(write_fd)


class HinglishTransliterationTests(unittest.TestCase):
    def test_devanagari_becomes_hinglish(self):
        self.assertEqual(preview.devanagari_to_hinglish("मुझे कल जाना है"), "mujhe kal jana hai")
        self.assertEqual(preview.devanagari_to_hinglish("नमस्ते, आज आप कैसे हैं?"), "namaste, aaj aap kaise hain?")
        self.assertEqual(preview.devanagari_to_hinglish("हिंदी और हिंग्लिश"), "hindi aur hinglish")
        self.assertEqual(preview.devanagari_to_hinglish("मतलब यानी उम"), "matlab yaani um")

    def test_other_scripts_and_hinglish_are_unchanged(self):
        self.assertEqual(preview.devanagari_to_hinglish("Hola, ¿cómo estás?"), "Hola, ¿cómo estás?")
        self.assertEqual(preview.devanagari_to_hinglish("mujhe kal jana hai"), "mujhe kal jana hai")
        self.assertEqual(preview.devanagari_to_hinglish("Hinglish ठीक है"), "Hinglish thik hai")


class SessionOrderingTests(unittest.TestCase):
    def test_rejects_old_session_and_out_of_order_sequence(self):
        accepted, sequence = preview.accept_preview_event("new", 2, {
            "session_id": "old", "sequence": 3, "text": "stale"
        })
        self.assertFalse(accepted)
        self.assertEqual(sequence, 2)
        accepted, sequence = preview.accept_preview_event("new", 2, {
            "session_id": "new", "sequence": 1, "text": "late"
        })
        self.assertFalse(accepted)
        self.assertEqual(sequence, 2)
        self.assertTrue(preview.accept_preview_event("new", 2, {
            "session_id": "new", "sequence": 3, "text": "fresh"
        })[0])

    def test_live_preview_defaults_on(self):
        repo = Path(__file__).resolve().parents[1]
        qiro = (repo / "bin/qiro").read_text()
        self.assertIn('QIRO_LIVE_PREVIEW="${QIRO_LIVE_PREVIEW:-1}"', qiro)

    def test_preview_ui_is_nonfocusable_and_has_no_insertion_call(self):
        source = (Path(__file__).resolve().parents[1] / "bin/qiro-gui.py").read_text()
        self.assertIn("Gtk4LayerShell.KeyboardMode.NONE", source)
        self.assertIn("self.preview_window.set_focusable(False)", source)
        start = source.index("    def _handle_preview_event(")
        end = source.index("    def _icon_widget(", start)
        handler = source[start:end]
        self.assertNotIn("type_text(", handler)
        self.assertNotIn("clean_text(", handler)


class GeminiLiveTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.events = []
        self.metrics = []
        self.received = []
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._stack = contextlib.AsyncExitStack()

    async def asyncTearDown(self):
        preview.STOP_REQUESTED = False
        await self._stack.aclose()
        self.tmp.cleanup()

    async def launch(self, audio_path, handler, session_id="test-session"):
        server = await self._stack.enter_async_context(websockets.serve(handler, "127.0.0.1", 0))
        port = server.sockets[0].getsockname()[1]
        runtime = self.root / "run"
        runtime.mkdir(parents=True, exist_ok=True)
        self._stack.enter_context(patch.object(preview, "RUNTIME", runtime))
        self._stack.enter_context(patch.object(preview, "METRICS", runtime / "preview-metrics.jsonl"))
        self._stack.enter_context(patch.object(preview, "GUI_SOCKET", runtime / "gui.sock"))
        self._stack.enter_context(patch.object(preview, "GEMINI_LIVE_WS_URL", f"ws://127.0.0.1:{port}/"))
        self._stack.enter_context(patch.object(preview, "send_gui_event", side_effect=lambda e: self.events.append(e) or True))
        self._stack.enter_context(patch.object(preview, "log_metric", side_effect=lambda *a, **kw: self.metrics.append((a, kw))))
        preview.STOP_REQUESTED = False
        return asyncio.create_task(preview.gemini_live_worker(
            audio_path, session_id, "AIza_test_fake", preview.PreviewConfig(timeout_seconds=5.0)
        ))

    def test_preview_uses_live_preview_model(self):
        self.assertEqual(preview.GEMINI_MODEL, "models/gemini-3.5-transcribe-live")

    async def test_streams_setup_audio_and_ordered_updates(self):
        full = asyncio.Event()
        pcm = pcm_wav(1)
        expected = pcm[44:]

        async def handler(ws):
            setup = json.loads(await ws.recv())
            self.received.append(setup)
            await ws.send(json.dumps({"setupComplete": {}}))
            await ws.send(json.dumps({"serverContent": {"interimInputTranscription": {"text": "नमस्ते"}}}))
            await ws.send(json.dumps({"serverContent": {"inputTranscription": {"text": "नमस्ते दुनिया"}}}))
            chunks = []
            async for raw in ws:
                msg = json.loads(raw)
                ri = msg.get("realtimeInput", {})
                if isinstance(ri.get("audio"), dict):
                    chunks.append((ri["audio"].get("mimeType"), base64.b64decode(ri["audio"]["data"])))
                    if sum(len(data) for _, data in chunks) >= len(expected):
                        full.set()
                elif ri.get("audioStreamEnd"):
                    self.received.append({"audioStreamEnd": True, "chunks": chunks})
                    await ws.send(json.dumps({"serverContent": {"generationComplete": True}}))
                    break

        wav = self.root / "clip.wav"
        wav.write_bytes(pcm)
        task = await self.launch(wav, handler)
        await asyncio.wait_for(full.wait(), timeout=3)
        preview.STOP_REQUESTED = True
        await asyncio.wait_for(task, timeout=3)

        setup = self.received[0]["setup"]
        self.assertEqual(setup["model"], preview.GEMINI_MODEL)
        self.assertEqual(setup["generationConfig"]["responseModalities"], ["TEXT"])
        self.assertEqual(setup["inputAudioTranscription"]["languageCodes"], [])
        end = next(m for m in self.received if m.get("audioStreamEnd"))
        chunks = end["chunks"]
        self.assertGreaterEqual(len(chunks), 1)
        self.assertEqual(b"".join(data for _, data in chunks), expected)
        for mime, data in chunks:
            self.assertEqual(mime, "audio/pcm;rate=16000")
            self.assertLessEqual(len(data), preview.CHUNK_FRAMES * 2)
        updates = [e for e in self.events if e.get("event") == "preview_update"]
        seqs = [e["sequence"] for e in updates]
        self.assertEqual(seqs, sorted(set(seqs)))
        self.assertEqual(seqs[0], 1)
        self.assertTrue(any("नमस्ते" in e["text"] for e in updates))
        self.assertTrue(any(e.get("interim") is False for e in updates))
        self.assertTrue(any("नमस्ते दुनिया" in e["text"] for e in updates))

    async def test_growing_recording_streams_incrementally(self):
        first, second = asyncio.Event(), asyncio.Event()
        received = []

        async def handler(ws):
            await ws.recv()
            await ws.send(json.dumps({"setupComplete": {}}))
            async for raw in ws:
                msg = json.loads(raw)
                ri = msg.get("realtimeInput", {})
                if isinstance(ri.get("audio"), dict):
                    received.append(base64.b64decode(ri["audio"]["data"]))
                    if len(received) == 1:
                        first.set()
                    if len(received) >= 2:
                        second.set()
                elif ri.get("audioStreamEnd"):
                    await ws.send(json.dumps({"serverContent": {"generationComplete": True}}))
                    break

        wav = self.root / "growing.wav"
        wav.write_bytes(preview.make_wav(b"\0\0" * 1600))
        task = await self.launch(wav, handler)
        await asyncio.wait_for(first.wait(), timeout=3)
        with wav.open("ab") as stream:
            stream.write(b"\0\0" * 1600)
        await asyncio.wait_for(second.wait(), timeout=3)
        preview.STOP_REQUESTED = True
        await asyncio.wait_for(task, timeout=3)
        self.assertEqual(len(b"".join(received)), 6400)

    async def test_final_transcript_file_written_after_stream_end(self):
        async def handler(ws):
            setup = json.loads(await ws.recv())
            self.received.append(setup)
            await ws.send(json.dumps({"setupComplete": {}}))
            sent = False
            async for raw in ws:
                msg = json.loads(raw)
                ri = msg.get("realtimeInput", {})
                if isinstance(ri.get("audio"), dict):
                    if not sent:
                        sent = True
                        await ws.send(json.dumps({"serverContent": {"inputTranscription": {"text": "नमस्ते दुनिया"}}}))
                elif ri.get("audioStreamEnd"):
                    await ws.send(json.dumps({"serverContent": {"generationComplete": True}}))
                    break

        wav = self.root / "clip.wav"
        wav.write_bytes(pcm_wav(1))
        task = await self.launch(wav, handler, session_id="final-session")
        await asyncio.sleep(0.3)
        preview.STOP_REQUESTED = True
        await asyncio.wait_for(task, timeout=3)
        final = self.root / "run" / "preview-final-final-session.txt"
        self.assertTrue(final.exists())
        self.assertEqual(final.read_text(encoding="utf-8").strip(), "नमस्ते दुनिया")

    async def test_final_transcript_file_is_not_written_when_flush_is_incomplete(self):
        async def handler(ws):
            await ws.recv()
            await ws.send(json.dumps({"setupComplete": {}}))
            async for raw in ws:
                msg = json.loads(raw)
                ri = msg.get("realtimeInput", {})
                if isinstance(ri.get("audio"), dict):
                    await ws.send(json.dumps({"serverContent": {"inputTranscription": {"text": "partial"}}}))
                elif ri.get("audioStreamEnd"):
                    await asyncio.sleep(5)

        wav = self.root / "clip.wav"
        wav.write_bytes(pcm_wav(1))
        task = await self.launch(wav, handler, session_id="partial-session")
        await asyncio.sleep(0.3)
        preview.STOP_REQUESTED = True
        await asyncio.wait_for(task, timeout=10)
        final = self.root / "run" / "preview-final-partial-session.txt"
        self.assertFalse(final.exists())

    async def test_one_shot_transcribe_writes_spoken_language(self):
        async def handler(ws):
            setup = json.loads(await ws.recv())
            self.received.append(setup)
            await ws.send(json.dumps({"setupComplete": {}}))
            async for raw in ws:
                msg = json.loads(raw)
                ri = msg.get("realtimeInput", {})
                if not isinstance(ri.get("audio"), dict):
                    await ws.send(json.dumps({"serverContent": {"inputTranscription": {"text": "मेरा नाम बृजनंदन है।"}}}))
                    await ws.send(json.dumps({"serverContent": {"generationComplete": True}}))
                    break

        server = await self._stack.enter_async_context(websockets.serve(handler, "127.0.0.1", 0))
        port = server.sockets[0].getsockname()[1]
        self._stack.enter_context(patch.object(preview, "GEMINI_LIVE_WS_URL", f"ws://127.0.0.1:{port}/"))
        wav = self.root / "clip.wav"
        wav.write_bytes(pcm_wav(1))
        text = await asyncio.wait_for(preview.gemini_transcribe_once(wav, "AIza_test_fake", timeout=5.0), timeout=6)
        self.assertEqual(text, "मेरा नाम बृजनंदन है।")
        setup = self.received[0]["setup"]
        self.assertEqual(setup["generationConfig"]["responseModalities"], ["TEXT"])
        self.assertEqual(setup["inputAudioTranscription"]["languageCodes"], [])

    async def test_missing_api_key_reports_error(self):
        old_env = os.environ.pop("GEMINI_API_KEY", None)
        try:
            with patch.object(preview, "send_gui_event") as send, patch.object(preview, "log_metric") as log:
                self.assertEqual(preview.run_worker(self.root / "clip.wav", "sess"), 0)
        finally:
            if old_env is not None:
                os.environ["GEMINI_API_KEY"] = old_env
        send.assert_any_call({
            "event": "preview_status", "session_id": "sess",
            "status": "error", "reason": "missing_api_key",
        })
        log.assert_any_call("sess", "preview_request_failed", reason="missing_api_key")

    async def test_setup_error_reports_failure(self):
        async def handler(ws):
            await ws.recv()
            await ws.send(json.dumps({"error": {"message": "bad model"}}))
            await asyncio.sleep(0.05)

        wav = self.root / "clip.wav"
        wav.write_bytes(pcm_wav(1))
        task = await self.launch(wav, handler)
        await asyncio.wait_for(task, timeout=3)
        self.assertTrue(any(
            e.get("event") == "preview_status" and e.get("status") == "error"
            and e.get("reason") == "setup_failed"
            for e in self.events
        ))



class MetadataTests(unittest.TestCase):
    def test_metric_allowlist_excludes_sensitive_fields_and_keeps_usage(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(preview, "RUNTIME", root), patch.object(preview, "METRICS", root / "metrics.jsonl"):
                preview.log_metric(
                    "session-1", "preview_usage", request_count=2, success_count=2,
                    failure_count=0, audio_seconds_total=18.0, requests_per_minute=7.0,
                    chunk_seconds=10, interval_seconds=8, overlap_seconds=2,
                    language_tag="hinglish",
                    transcript="private words", api_key="secret",
                )
                row = json.loads((root / "metrics.jsonl").read_text())
        self.assertEqual(row["audio_seconds_total"], 18.0)
        self.assertEqual(row["chunk_seconds"], 10)
        self.assertEqual(row["language_tag"], "hinglish")
        self.assertNotIn("transcript", row)
        self.assertNotIn("api_key", row)

    def test_usage_summary_is_aggregate_and_transcript_free(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "metrics.jsonl"
            rows = [
                {"session_id":"s1","event":"recording_started_at","ts_ns":1},
                {"session_id":"s1","event":"preview_first_text_at","ts_ns":2,"text":"private"},
                {"session_id":"s1","event":"preview_request_completed_at","duration_ms":50},
                {"session_id":"s1","event":"preview_usage","request_count":1,"success_count":1,
                 "failure_count":0,"cancelled_count":0,"audio_seconds_total":10.0,
                 "average_audio_seconds_per_request":10.0,"requests_per_minute":7.5},
                {"session_id":"s1","event":"final_api_request_completed","request_kind":"transcription","success":True,"duration_ms":1200},
                {"session_id":"s1","event":"final_api_retry_scheduled","request_kind":"cleanup","retry_reason":"rate_limited"},
                {"session_id":"s1","event":"final_stage","stage":"audio_encode","duration_ms":35,"outcome":"ok"},
            ]
            path.write_text("\n".join(json.dumps(row) for row in rows))
            groups = usage_summary.read_sessions(path)
            summary = usage_summary.summarize("s1", groups["s1"])
        self.assertIn("audio_seconds_requested=10.0", summary)
        self.assertIn("final_api=transcription=1/1", summary)
        self.assertIn("audio_encode=35ms/ok", summary)
        self.assertIn("retry_reasons=rate_limited:1", summary)
        self.assertIn("transcription_request_p95_ms=NA", summary)
        self.assertNotIn("private", summary)


class RecordingLifecycleRaceTests(unittest.TestCase):
    def test_cancel_during_startup_does_not_spawn_a_late_preview_worker(self):
        repo = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fakebin = root / "bin"
            fakebin.mkdir()
            marker = root / "metric-paused"
            release = root / "release-metric"
            real_python = sys.executable
            py_wrapper = fakebin / "python3"
            py_wrapper.write_text(
                "#!/usr/bin/env bash\n"
                "for arg in \"$@\"; do\n"
                f"  if [[ \"$arg\" == --audio ]]; then touch {shlex.quote(str(marker))}; "
                f"while [[ ! -e {shlex.quote(str(release))} ]]; do /bin/sleep 0.01; done; fi\n"
                "done\n"
                f"exec {shlex.quote(real_python)} \"$@\"\n"
            )
            py_wrapper.chmod(0o755)
            recorder = fakebin / "pw-record"
            recorder.write_text(
                "#!/usr/bin/env bash\n"
                "wav=\"${!#}\"; printf 'RIFF....WAVE' >\"$wav\"\n"
                "trap 'exit 0' INT TERM\n"
                "while :; do /bin/sleep 0.02; done\n"
            )
            recorder.chmod(0o755)
            runtime = root / "runtime"
            runtime.mkdir()
            env = {
                **os.environ,
                "PATH": f"{fakebin}:{os.environ.get('PATH','')}",
                "XDG_RUNTIME_DIR": str(runtime),
                "QIRO_ENV": str(root / "missing-env"),
                "QIRO_CONFIG": str(root / "missing-config"),
                "QIRO_LIVE_PREVIEW": "1",
                "GROQ_API_KEY": "gsk_test_only",
                "QIRO_QUIET": "1",
            }
            started = subprocess.Popen([str(repo / "bin/qiro"), "start"], env=env,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline and not marker.exists():
                    time.sleep(0.01)
                self.assertTrue(marker.exists(), "start did not reach the controlled race point")
                cancelled = subprocess.run([str(repo / "bin/qiro"), "cancel"], env=env,
                                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                           timeout=5)
                self.assertEqual(cancelled.returncode, 0)
                release.touch()
                self.assertEqual(started.wait(timeout=5), 0)
                self.assertFalse((runtime / "qiro/preview.pid").exists())
            finally:
                release.touch()
                if started.poll() is None:
                    started.wait(timeout=5)
                subprocess.run([str(repo / "bin/qiro"), "cancel"], env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)


if __name__ == "__main__":
    unittest.main()
