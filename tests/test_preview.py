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

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bin"))
import qiro_preview as preview
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "benchmarks/scripts"))
import summarize_qiro_usage as usage_summary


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


class PreviewRequestTests(unittest.TestCase):
    class FakeProcess:
        def __init__(self, stdout, returncode=0):
            self.stdout = stdout
            self.returncode = returncode

        def communicate(self, input=None, timeout=None):
            return self.stdout, b""

    def request(self, stdout, returncode=0):
        with patch.object(preview.subprocess, "Popen", return_value=self.FakeProcess(stdout, returncode)):
            return preview.translate_chunk(pcm_wav(), "test-key", 20)

    def test_valid_empty_malformed_and_http_responses(self):
        self.assertEqual(self.request(b'{"text":" hello "}\n200')[0], "hello")
        self.assertEqual(self.request(b'{"text":" "}\n200')[2], "empty")
        self.assertEqual(self.request(b"not-json\n200")[2], "malformed_json")
        self.assertEqual(self.request(b"{}\n429")[2], "rate_limited")
        self.assertEqual(self.request(b"{}\n500")[2], "provider_error")
        self.assertEqual(self.request(b"{}\n503")[2], "provider_error")

    def test_nonzero_curl_and_timeout(self):
        self.assertEqual(self.request(b"{}\n200", returncode=22)[2], "curl_error")

        class TimeoutProcess:
            returncode = -9
            def communicate(self, input=None, timeout=None):
                raise preview.subprocess.TimeoutExpired("curl", timeout)
            def kill(self):
                pass

        with patch.object(preview.subprocess, "Popen", return_value=TimeoutProcess()):
            self.assertEqual(preview.translate_chunk(pcm_wav(), "test-key", 20)[2], "timeout")

    def test_response_parse_duration_is_reported_separately(self):
        result = self.request(b'{"text":"translated"}\n200')
        self.assertEqual(result[2], "ready")
        self.assertGreaterEqual(result[4], 0)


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
                f"  if [[ \"$arg\" == recording_started_at ]]; then touch {shlex.quote(str(marker))}; "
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


class ConcurrentRecordingTests(unittest.TestCase):
    def test_recording_file_can_grow_during_active_preview_request(self):
        entered = threading.Event()
        release = threading.Event()
        calls = []

        def fake_translate(audio, key, timeout):
            calls.append(audio)
            entered.set()
            self_outer.assertTrue(release.wait(3))
            return "provisional", 200, "ready", 1.0, 0.01

        self_outer = self
        old_stop = preview.STOP_REQUESTED
        old_term = signal.getsignal(signal.SIGTERM)
        old_int = signal.getsignal(signal.SIGINT)
        logged = []
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip.wav"
            path.write_bytes(pcm_wav(5))
            with patch.dict(os.environ, {
                "GROQ_API_KEY": "mock-key",
                "QIRO_PREVIEW_CHUNK_SECONDS": "5",
                "QIRO_PREVIEW_INTERVAL_SECONDS": "3",
                "QIRO_PREVIEW_OVERLAP_SECONDS": "2",
            }), patch.object(preview, "translate_chunk", side_effect=fake_translate), \
                    patch.object(preview, "send_gui_event", return_value=True), \
                    patch.object(preview, "log_metric", side_effect=lambda *args, **kwargs: logged.append((args, kwargs))):
                preview.STOP_REQUESTED = False
                errors = []
                def append_while_request_runs():
                    if not entered.wait(3):
                        errors.append("worker did not start its preview request")
                        return
                    before = path.stat().st_size
                    with path.open("ab") as recording:
                        recording.write(b"\0\0" * 32000)
                        recording.flush()
                    if path.stat().st_size <= before:
                        errors.append("recording file did not grow")
                    preview.STOP_REQUESTED = True
                    release.set()
                appender = threading.Thread(target=append_while_request_runs)
                appender.start()
                try:
                    preview.run_worker(path, "session-a")
                    appender.join(3)
                    self.assertFalse(appender.is_alive())
                    self.assertEqual(errors, [])
                    self.assertEqual(len(calls), 1)
                    usage = next(fields for args, fields in logged if args[1] == "preview_usage")
                    self.assertEqual(usage["request_count"], 1)
                    self.assertEqual(usage["success_count"], 1)
                    self.assertEqual(usage["failure_count"], 0)
                    self.assertEqual(usage["audio_seconds_total"], 5.0)
                    self.assertEqual(usage["average_audio_seconds_per_request"], 5.0)
                finally:
                    preview.STOP_REQUESTED = True
                    release.set()
                    appender.join(3)
                    signal.signal(signal.SIGTERM, old_term)
                    signal.signal(signal.SIGINT, old_int)
                    preview.STOP_REQUESTED = old_stop

    def test_stop_signal_terminates_in_flight_request(self):
        class ActiveRequest:
            def poll(self):
                return None
            def terminate(self):
                self.was_terminated = True

        active = ActiveRequest()
        old_active = preview.ACTIVE_CURL
        old_stop = preview.STOP_REQUESTED
        try:
            preview.ACTIVE_CURL = active
            preview.STOP_REQUESTED = False
            preview._signal_stop(signal.SIGTERM, None)
            self.assertTrue(active.was_terminated)
            self.assertTrue(preview.STOP_REQUESTED)
        finally:
            preview.ACTIVE_CURL = old_active
            preview.STOP_REQUESTED = old_stop

    def test_preview_http_failure_does_not_stop_later_windows(self):
        old_stop = preview.STOP_REQUESTED
        old_term = signal.getsignal(signal.SIGTERM)
        old_int = signal.getsignal(signal.SIGINT)
        calls, events, logged = [], [], []
        def fake_translate(audio, key, timeout):
            calls.append(audio)
            if len(calls) == 1:
                return "", 429, "rate_limited", 25.0, 0.0
            return "later window", 200, "ready", 30.0, 0.02
        def capture(event):
            events.append(event)
            if event.get("event") == "preview_update": preview.STOP_REQUESTED = True
            return True
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip.wav"
            path.write_bytes(pcm_wav(12))
            with patch.dict(os.environ, {
                "GROQ_API_KEY": "mock-key",
                "QIRO_PREVIEW_CHUNK_SECONDS": "5",
                "QIRO_PREVIEW_INTERVAL_SECONDS": "3",
                "QIRO_PREVIEW_OVERLAP_SECONDS": "2",
            }), patch.object(preview, "translate_chunk", side_effect=fake_translate), \
                    patch.object(preview, "send_gui_event", side_effect=capture), \
                    patch.object(preview, "log_metric", side_effect=lambda *a, **kw: logged.append((a, kw))):
                preview.STOP_REQUESTED = False
                try:
                    preview.run_worker(path, "failure-session")
                    self.assertEqual(len(calls), 2)
                    self.assertTrue(any(e.get("status") == "error" for e in events))
                    self.assertEqual(sum(e.get("event") == "preview_update" for e in events), 1)
                    usages = [fields for args, fields in logged if args[1] == "preview_usage"]
                    self.assertEqual(usages[-1]["request_count"], 2)
                    self.assertEqual(usages[-1]["success_count"], 1)
                    self.assertEqual(usages[-1]["failure_count"], 1)
                    self.assertEqual(usages[-1]["audio_seconds_total"], 10.0)
                finally:
                    preview.STOP_REQUESTED = old_stop
                    signal.signal(signal.SIGTERM, old_term)
                    signal.signal(signal.SIGINT, old_int)

    def test_stop_before_first_complete_window_sends_no_request(self):
        old_stop = preview.STOP_REQUESTED
        old_term = signal.getsignal(signal.SIGTERM)
        old_int = signal.getsignal(signal.SIGINT)
        calls = []
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip.wav"
            path.write_bytes(pcm_wav(1))
            with patch.dict(os.environ, {
                "GROQ_API_KEY": "mock-key",
                "QIRO_PREVIEW_CHUNK_SECONDS": "5",
                "QIRO_PREVIEW_INTERVAL_SECONDS": "3",
                "QIRO_PREVIEW_OVERLAP_SECONDS": "2",
            }), patch.object(preview, "translate_chunk", side_effect=lambda *a: calls.append(a)), \
                    patch.object(preview, "send_gui_event", return_value=True), \
                    patch.object(preview, "log_metric"):
                preview.STOP_REQUESTED = False
                stopper = threading.Thread(target=lambda: (time.sleep(0.2), setattr(preview, "STOP_REQUESTED", True)))
                stopper.start()
                try:
                    preview.run_worker(path, "short-session")
                    stopper.join(2)
                    self.assertEqual(calls, [])
                finally:
                    preview.STOP_REQUESTED = old_stop
                    signal.signal(signal.SIGTERM, old_term)
                    signal.signal(signal.SIGINT, old_int)


if __name__ == "__main__":
    unittest.main()
