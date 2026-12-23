"""Tests for the cross-platform core and Windows integration.

All Win32, audio, GUI and network pieces are injected or mocked, so the suite
runs on Linux CI and Windows CI without microphones, Tk or real API keys.
"""
import ctypes
import io
import json
import os
import queue
import socket
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "bin"))

import qiro_preview as preview
from qiro import app as qiro_app, cleanup, config, ipc, paths, platform, preview_launcher
from qiro.pipeline import DictationController
from qiro.platforms.windows import audio as win_audio
from qiro.platforms.windows import hotkeys as win_hotkeys
from qiro.platforms.windows import text_input as win_input
from qiro.platforms.windows.server import CommandServer
from qiro.state import DictationState


class PlatformTests(unittest.TestCase):
    def test_detects_linux_and_windows(self):
        with patch.object(sys, "platform", "win32"):
            self.assertEqual(platform.get_platform(), "windows")
        with patch.object(sys, "platform", "linux"):
            self.assertEqual(platform.get_platform(), "linux")

    def test_unsupported_os_raises(self):
        with patch.object(sys, "platform", "darwin"):
            with self.assertRaises(RuntimeError):
                platform.get_platform()

    def test_importing_core_and_windows_modules_never_imports_linux_gui(self):
        self.assertNotIn("gi", sys.modules)
        self.assertNotIn("Gtk4LayerShell", sys.modules)
        self.assertNotIn("tkinter", sys.modules)
        self.assertNotIn("sounddevice", sys.modules)


class PathsTests(unittest.TestCase):
    def test_windows_paths_use_appdata_and_localappdata(self):
        # Path joins with the host separator; on Windows these env roots are
        # C:\Users\<name>\AppData\Roaming and ...\Local.
        env = {"APPDATA": "/appdata", "LOCALAPPDATA": "/localappdata"}
        self.assertEqual(paths.config_file(env, "windows"), Path("/appdata/Qiro/config"))
        self.assertEqual(paths.state_dir(env, "windows"), Path("/localappdata/Qiro/state"))
        self.assertEqual(paths.log_dir(env, "windows"), Path("/localappdata/Qiro/logs"))
        self.assertEqual(paths.audio_dir(env, "windows"), Path("/localappdata/Qiro/audio"))
        self.assertEqual(paths.history_dir(env, "windows"), Path("/appdata/Qiro/history"))
        self.assertEqual(paths.cache_dir(env, "windows"), Path("/localappdata/Qiro/cache"))

    def test_linux_paths_follow_xdg(self):
        # Path joins with the host separator; the XDG rules are the same on any
        # host (on Windows these roots are interpreted with backslashes).
        env = {"XDG_CONFIG_HOME": "/tmp/cfg", "XDG_RUNTIME_DIR": "/tmp/run", "XDG_DATA_HOME": "/tmp/data"}
        self.assertEqual(paths.config_file(env, "linux"), Path("/tmp/cfg") / "qiro" / "config")
        self.assertEqual(paths.state_dir(env, "linux"), Path("/tmp/run") / "qiro")
        self.assertEqual(paths.history_dir(env, "linux"), Path("/tmp/data") / "qiro" / "history")

    def test_overrides_win(self):
        env = {"QIRO_CONFIG": "/x/c", "QIRO_STATE_DIR": "/x/s", "QIRO_HISTORY": "/x/h"}
        self.assertEqual(paths.config_file(env, "windows"), Path("/x/c"))
        self.assertEqual(paths.state_dir(env, "windows"), Path("/x/s"))
        self.assertEqual(paths.history_dir(env, "windows"), Path("/x/h"))


class ConfigTests(unittest.TestCase):
    def test_parse_and_save_preserve_other_keys(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config"
            path.write_text(
                "# comment\nCLEANUP_LEVEL='medium'\nMIC_SOURCE=\nOUTPUT=clipboard\nGEMINI_API_KEY=old\n",
                encoding="utf-8",
            )
            parsed = config.parse_kv_file(path)
            self.assertEqual(parsed["CLEANUP_LEVEL"], "medium")
            self.assertNotIn("MIC_SOURCE", parsed)  # empty value is skipped
            self.assertEqual(parsed["OUTPUT"], "clipboard")
            config.save_key("GEMINI_API_KEY", "AIza_new", path)
            text = path.read_text(encoding="utf-8")
            self.assertIn("GEMINI_API_KEY=AIza_new", text)
            self.assertNotIn("GEMINI_API_KEY=old", text)
            self.assertIn("OUTPUT=clipboard", text)
            self.assertIn("# comment", text)
            if os.name != "nt":
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            config.save_key("GROQ_API_KEY", "gsk_x", path)
            self.assertIn("GROQ_API_KEY=gsk_x", path.read_text(encoding="utf-8"))

    def test_load_config_env_file_and_override(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            env_file = root / ".env"
            env_file.write_text("OUTPUT=both\nCLEANUP_LEVEL=high\n", encoding="utf-8")
            cfg_file = root / "config"
            cfg_file.write_text('CLEANUP_LEVEL="medium"\nGEMINI_API_KEY=AIza_x\n', encoding="utf-8")
            env = {
                "QIRO_ENV": str(env_file),
                "GROQ_API_KEY": "gsk_env",
                "QIRO_GEMINI_MODEL": "models/custom",
            }
            cfg = config.load_config(cfg_file, env, "windows")
            self.assertEqual(cfg["OUTPUT"], "both")
            self.assertEqual(cfg["CLEANUP_LEVEL"], "medium")
            self.assertEqual(cfg["GEMINI_API_KEY"], "AIza_x")
            self.assertEqual(cfg["GROQ_API_KEY"], "gsk_env")
            self.assertEqual(cfg["QIRO_GEMINI_MODEL"], "models/custom")
            self.assertEqual(cfg["QIRO_GEMINI_MODEL"], "models/custom")

    def test_defaults_match_linux_behavior(self):
        cfg = config.load_config(Path("/nonexistent-config"), {}, "windows")
        self.assertEqual(cfg["QIRO_LIVE_PREVIEW"], "1")
        self.assertEqual(cfg["CLEANUP_MODEL"], "openai/gpt-oss-20b")
        self.assertEqual(cfg["CLEANUP_LEVEL"], "light")
        self.assertEqual(cfg["OUTPUT"], "type")
        self.assertEqual(cfg["QIRO_HOTKEY_TOGGLE"], "ctrl+alt+space")

    def test_redact_hides_keys(self):
        cfg = {"GEMINI_API_KEY": "AIza_secret", "GROQ_API_KEY": "gsk_secret"}
        self.assertEqual(
            config.redact("failed AIza_secret gsk_secret", cfg), "failed [redacted] [redacted]"
        )


class CleanupTests(unittest.TestCase):
    def test_needs_cleanup_vectors_match_linux(self):
        cases = [
            ("Hello, how are you today?", False),
            ("I will send the revised draft this afternoon.", False),
            ("It was, you know, fine", True),
            ("the the cat sat", True),
            ("a rough idea. This is a rough idea", True),
            ("I am not a human being. Actually, I am a ghost.", True),
            ("She do not like to play football.", True),
            ("We need 10 persons. No no no, we need 12 persons.", True),
            ("I need 10 copies, no, 12 copies.", True),
            ("the, the cat sat", True),
            ("wait... let me think", True),
            ("so i think we should go", True),
            ("Basically it works fine", True),
            ("okay so the plan is simple", True),
            ("", False),
            ("mujhe kal meeting mein jaana hai", False),
            ("mujhe kal meeting mein jaana hai matlab parso", True),
            ("mujhe kal jaana hai nahi nahi parso", True),
            ("उम मुझे कुछ काम नहीं आता", True),
            ("Send the report to Ines tomorrow.", False),
            ("Let me send it to you now.", False),
            ("Hola, ¿cómo estás hoy? Todo bien.", False),
            ("こんにちは、今日は元気ですか。", False),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(cleanup.needs_cleanup(text), expected)

    def test_local_correction_vectors_match_linux(self):
        cases = [
            ("I want to make a backend application no no a real-time transcription application",
             "I want to make a real-time transcription application"),
            ("my age is 25 no, 26", "my age is 26"),
            ("the meeting is at 3 no 4 pm", "the meeting is at 4 pm"),
            ("I want the red one no no the blue one", "I want the blue one"),
            ("Send the report to Ines tomorrow.", "Send the report to Ines tomorrow."),
            ("book a table for two no wait for four", "book a table for two no wait for four"),
            ("I want to eat burger, no no pizza.", "I want to eat pizza."),
            ("send it to Delhi no wait Mumbai tomorrow", "send it to Mumbai tomorrow"),
            ("my age is 25. No, no, 26.", "my age is 26."),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(cleanup.local_correction(text), expected)

    def test_local_fallback_matches_linux(self):
        cases = [
            ("Um, I went to the store to buy milk", "I went to the store to buy milk"),
            ("She do not like it", "She does not like it"),
            ("No no no, we need 12", "we need 12"),
            ("Actually, we need 12", "we need 12"),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(cleanup.local_fallback_clean(text), expected)

    def test_output_validation_rejects_refusals_answers_and_translations(self):
        cases = [
            ("I'm sorry, but I can't help with that.", "Write a Python script to reverse a string.", False),
            ("The capital of India is New Delhi.", "What is the capital of India?", False),
            ("Sure! Here you go. Is there anything else I can help with?", "Open the config file.", False),
            ("Here is a Python function that reverses a string and prints it.", "reverse the string", False),
            ("Hello world.", "नमस्ते दुनिया", False),
            ("I have to go to a meeting tomorrow.", "mujhe kal meeting mein jaana hai", False),
            ("Hello world.", "Hola, ¿cómo estás hoy? Todo bien.", False),
            ("Hello world.", "Bonjour, comment allez-vous aujourd'hui ?", False),
            ("Hello world.", "Hello world.", True),
        ]
        for out, raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(cleanup.cleanup_output_is_usable(out, raw), expected)

    def test_clean_text_level_none_and_missing_key_skip_api(self):
        calls = []

        def post(*args):
            calls.append(args)
            return 200, "{}"

        cfg = {"CLEANUP_LEVEL": "none", "GROQ_API_KEY": "gsk_x"}
        self.assertEqual(cleanup.clean_text("Um raw", cfg, post=post), "Um raw")
        cfg = {"CLEANUP_LEVEL": "light", "GROQ_API_KEY": ""}
        self.assertEqual(cleanup.clean_text("Um raw", cfg, post=post), "Um raw")
        self.assertEqual(calls, [])

    def test_clean_text_success_payload_and_reasoning(self):
        clock = [0.0]
        captured = {}

        def now():
            return clock[0]

        def sleep(seconds):
            clock[0] += seconds

        def post(url, headers, body, timeout):
            clock[0] += 0.01
            captured["url"] = url
            captured["headers"] = headers
            captured["payload"] = json.loads(body.decode("utf-8"))
            return 200, json.dumps({"choices": [{"message": {"content": "Hello world."}}]})

        cfg = {
            "CLEANUP_LEVEL": "light",
            "GROQ_API_KEY": "gsk_test",
            "CLEANUP_MODEL": "openai/gpt-oss-20b",
            "CLEANUP_REASONING": "medium",
        }
        out = cleanup.clean_text("um hello world", cfg, post=post, sleep=sleep, clock=now)
        self.assertEqual(out, "Hello world.")
        self.assertEqual(captured["url"], "https://api.groq.com/openai/v1/chat/completions")
        self.assertEqual(captured["headers"]["Authorization"], "Bearer gsk_test")
        payload = captured["payload"]
        self.assertEqual(payload["model"], "openai/gpt-oss-20b")
        self.assertEqual(payload["reasoning_effort"], "medium")
        self.assertEqual(payload["temperature"], 0)
        self.assertEqual(payload["messages"][1]["content"], "um hello world")
        self.assertIn("Never translate", payload["messages"][0]["content"])
        self.assertIn("Roman Hinglish as Roman Hinglish", payload["messages"][0]["content"])

        cfg["CLEANUP_MODEL"] = "llama-3.1-8b-instant"
        cleanup.clean_text("um hello world", cfg, post=post, sleep=sleep, clock=now)
        self.assertNotIn("reasoning_effort", captured["payload"])

    def test_permanent_http_error_does_not_retry_and_falls_back(self):
        clock = [0.0]
        calls = []

        def post(url, headers, body, timeout):
            calls.append(url)
            clock[0] += 0.01
            return 401, json.dumps({"error": {"message": "bad key"}})

        cfg = {"CLEANUP_LEVEL": "light", "GROQ_API_KEY": "gsk_bad"}
        out = cleanup.clean_text("um hello world", cfg, post=post, sleep=lambda s: clock.__setitem__(0, clock[0] + s), clock=lambda: clock[0])
        self.assertEqual(len(calls), 1)
        self.assertEqual(out, "hello world")

    def test_network_error_retries_then_uses_local_fallback(self):
        clock = [0.0]
        calls = []

        def post(url, headers, body, timeout):
            calls.append(1)
            clock[0] += 0.01
            raise OSError("network down")

        cfg = {"CLEANUP_LEVEL": "light", "GROQ_API_KEY": "gsk_x"}
        out = cleanup.clean_text("Um, I went to the store to buy milk", cfg, post=post,
                                 sleep=lambda s: clock.__setitem__(0, clock[0] + s), clock=lambda: clock[0])
        self.assertGreaterEqual(len(calls), 2)
        self.assertEqual(out, "I went to the store to buy milk")


class IpcTests(unittest.TestCase):
    def test_tcp_event_reaches_listener(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = Path(directory)
            received = []
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            port = server.getsockname()[1]
            (runtime / "gui.port").write_text(str(port), encoding="ascii")

            def accept():
                conn, _ = server.accept()
                with conn:
                    received.append(conn.recv(65536).decode("utf-8").strip())
                server.close()

            thread = threading.Thread(target=accept, daemon=True)
            thread.start()
            ok = ipc.send_event({"event": "preview_update", "text": "नमस्ते"}, runtime=runtime, tcp=True)
            thread.join(2)
            self.assertTrue(ok)
            self.assertEqual(json.loads(received[0])["text"], "नमस्ते")

    def test_preview_send_gui_event_uses_tcp_transport_on_windows(self):
        with tempfile.TemporaryDirectory() as directory:
            runtime = Path(directory)
            received = []
            server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            server.bind(("127.0.0.1", 0))
            server.listen(1)
            port = server.getsockname()[1]
            (runtime / "gui.port").write_text(str(port), encoding="ascii")

            def accept():
                conn, _ = server.accept()
                with conn:
                    received.append(conn.recv(65536).decode("utf-8").strip())
                server.close()

            thread = threading.Thread(target=accept, daemon=True)
            thread.start()
            with patch.object(preview, "RUNTIME", runtime), \
                 patch.object(preview, "GUI_PORT", runtime / "gui.port"), \
                 patch.object(preview, "GUI_TRANSPORT", "tcp"):
                self.assertTrue(preview.send_gui_event({"event": "preview_status", "session_id": "s"}))
            thread.join(2)
            self.assertEqual(json.loads(received[0])["event"], "preview_status")

    def test_command_server_handles_commands_and_events(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            events = []
            commands = []
            server = CommandServer(
                state,
                on_command=lambda cmd: commands.append(cmd) or ("recording" if cmd == "status" else None),
                on_event=events.append,
            )
            server.start()
            try:
                self.assertEqual(ipc.send_command(state, "status", expect_reply=True), "recording")
                self.assertEqual(ipc.send_command(state, "toggle"), "")
                self.assertTrue(ipc.send_event({"event": "preview_update", "text": "hi"}, runtime=state, tcp=True))
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline and not events:
                    time.sleep(0.01)
                self.assertEqual(commands, ["status", "toggle"])
                self.assertEqual(events[0]["text"], "hi")
            finally:
                server.stop()
            self.assertFalse((state / "gui.port").exists())


class AudioAdapterTests(unittest.TestCase):
    class FakeStream:
        def __init__(self, device, callback):
            self.device = device
            self.callback = callback
            self.started = False
            self.stopped = False
            self.closed = False

        def start(self):
            self.started = True

        def stop(self):
            self.stopped = True

        def close(self):
            self.closed = True

    def test_record_stop_writes_valid_16k_mono_wav(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip.wav"
            created = {}

            def factory(device, callback):
                stream = self.FakeStream(device, callback)
                created["stream"] = stream
                return stream

            recorder = win_audio.Recorder(stream_factory=factory)
            recorder.start(path)
            stream = created["stream"]
            self.assertTrue(stream.started)
            self.assertTrue(recorder.recording)
            self.assertEqual(path.read_bytes()[:4], b"RIFF")
            pcm = b"\x01\x02" * 16000
            stream.callback(pcm, 16000)
            duration = recorder.stop()
            self.assertAlmostEqual(duration, 1.0, places=3)
            self.assertTrue(stream.stopped and stream.closed)
            self.assertFalse(recorder.recording)
            fd = os.open(path, os.O_RDONLY)
            try:
                layout = preview.parse_wav_layout(fd, os.fstat(fd).st_size)
            finally:
                os.close(fd)
            self.assertEqual(layout, (44, 2, 16000, 1))
            pcm_read, rate = preview.read_wav_pcm(path)
            self.assertEqual(rate, 16000)
            self.assertEqual(pcm_read, pcm)

    def test_cancel_removes_partial_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "clip.wav"
            recorder = win_audio.Recorder(stream_factory=lambda device, cb: self.FakeStream(device, cb))
            recorder.start(path)
            recorder.cancel()
            self.assertFalse(path.exists())
            self.assertFalse(recorder.recording)

    def test_cannot_start_twice(self):
        with tempfile.TemporaryDirectory() as directory:
            recorder = win_audio.Recorder(stream_factory=lambda device, cb: self.FakeStream(device, cb))
            recorder.start(Path(directory) / "a.wav")
            with self.assertRaises(win_audio.AudioError):
                recorder.start(Path(directory) / "b.wav")
            recorder.cancel()

    def test_device_enumeration_and_resolution(self):
        devices = [
            {"name": "Speakers", "max_input_channels": 0, "default_samplerate": 48000},
            {"name": "USB Microphone", "max_input_channels": 1, "default_samplerate": 44100},
            {"name": "Built-in Mic", "max_input_channels": 2, "default_samplerate": 48000},
        ]

        class FakeSD:
            class default:
                device = (1, 0)

            @staticmethod
            def query_devices(index=None):
                if index is None:
                    return devices
                if isinstance(index, int) and 0 <= index < len(devices):
                    return devices[index]
                raise ValueError("bad device")

        with patch.object(win_audio, "_load_sd", lambda: FakeSD):
            listed = win_audio.list_input_devices()
            self.assertEqual([d["index"] for d in listed], [1, 2])
            self.assertTrue(listed[0]["default"])
            self.assertIsNone(win_audio.resolve_device(""))
            self.assertEqual(win_audio.resolve_device("1"), 1)
            self.assertEqual(win_audio.resolve_device("built-in"), 2)
            with self.assertRaises(win_audio.AudioError):
                win_audio.resolve_device("missing mic")
            with self.assertRaises(win_audio.AudioError):
                win_audio.resolve_device("0")

    def test_write_error_sets_error_flag(self):
        with tempfile.TemporaryDirectory() as directory:
            recorder = win_audio.Recorder(stream_factory=lambda device, cb: self.FakeStream(device, cb))
            recorder.start(Path(directory) / "a.wav")
            recorder._file.close()  # simulate a failing disk handle
            with unittest.mock.patch.object(recorder, "_file", type("X", (), {
                "write": lambda self, data: (_ for _ in ()).throw(OSError("disk full")),
                "flush": lambda self: None,
            })()):
                recorder._on_audio(b"\0\0" * 10, 10)
            self.assertIn("disk full", recorder.error)
            recorder.cancel()


class TextInputTests(unittest.TestCase):
    def test_key_events_cover_unicode_newline_tab_and_surrogates(self):
        events = win_input.key_events("a\n\t")
        self.assertEqual(events[0], (0, ord("a"), win_input.KEYEVENTF_UNICODE))
        self.assertEqual(events[1], (0, ord("a"), win_input.KEYEVENTF_UNICODE | win_input.KEYEVENTF_KEYUP))
        self.assertEqual(events[2], (win_input.VK_RETURN, 0, 0))
        self.assertEqual(events[4], (win_input.VK_TAB, 0, 0))
        dev = win_input.key_events("नम")
        self.assertEqual({e[1] for e in dev}, {ord("न"), ord("म")})
        emoji = win_input.key_events("\U0001F600")
        self.assertEqual(len(emoji), 4)  # surrogate pair: down/up for two units
        self.assertTrue(all(e[2] & win_input.KEYEVENTF_UNICODE for e in emoji))

    def test_type_text_batches_and_reports_partial_send(self):
        batches = []

        def fake_send(inputs, count):
            events = []
            for i in range(count):
                item = inputs[i]
                events.append((item.ki.wVk, item.ki.wScan, item.ki.dwFlags))
            batches.append(events)
            return count

        text = "Hello नमस्ते\n" * 10
        self.assertTrue(win_input.type_text(text, send_input=fake_send, chunk_size=16))
        self.assertGreater(len(batches), 1)
        flat = [e for batch in batches for e in batch]
        self.assertEqual(len(flat), len(win_input.key_events(text)))
        self.assertEqual(win_input.type_text("", send_input=fake_send), True)

        def broken_send(inputs, count):
            return count - 1

        with self.assertRaises(win_input.TextInjectionError):
            win_input.type_text("hello", send_input=broken_send)

    def test_copy_text_uses_clipboard_setter(self):
        captured = []
        self.assertTrue(win_input.copy_text("नमस्ते", set_clipboard=lambda t: captured.append(t) or True))
        self.assertEqual(captured, ["नमस्ते"])


class HotkeyTests(unittest.TestCase):
    def test_parse_hotkey(self):
        self.assertEqual(win_hotkeys.parse_hotkey("ctrl+alt+space"), (win_hotkeys.MOD_CONTROL | win_hotkeys.MOD_ALT, 0x20))
        self.assertEqual(win_hotkeys.parse_hotkey("Ctrl+Shift+Q"), (win_hotkeys.MOD_CONTROL | win_hotkeys.MOD_SHIFT, ord("Q")))
        self.assertEqual(win_hotkeys.parse_hotkey("win+f9"), (win_hotkeys.MOD_WIN, 0x78))
        for bad in ("", "ctrl+", "ctrl+alt", "ctrl+nonsense", "a+b+c"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                win_hotkeys.parse_hotkey(bad)

    def test_global_hotkeys_dispatch_conflict_and_cleanup(self):
        messages = queue.Queue()
        registered = []
        unregistered = []
        conflict = (win_hotkeys.MOD_CONTROL | win_hotkeys.MOD_ALT | win_hotkeys.MOD_NOREPEAT, 0x20)
        seen = []

        class FakeApi:
            def GetCurrentThreadId(self):
                return 77

            def RegisterHotKey(self, hwnd, ident, mods, vk):
                if (mods, vk) == conflict:
                    return False
                registered.append((ident, mods, vk))
                return True

            def UnregisterHotKey(self, hwnd, ident):
                unregistered.append(ident)
                return True

            def GetMessageW(self, msg_ptr, hwnd, min_filter, max_filter):
                item = messages.get(timeout=2)
                if item is None:
                    return 0
                msg = ctypes.cast(msg_ptr, ctypes.POINTER(win_hotkeys.MSG)).contents
                msg.message = item[0]
                msg.wParam = item[1]
                return 1

            def PostThreadMessageW(self, thread_id, message, wparam, lparam):
                self.thread_id = thread_id
                messages.put((message, wparam))
                return True

        api = FakeApi()
        hotkeys = win_hotkeys.GlobalHotkeys(
            {"toggle": "ctrl+alt+space", "cancel": "ctrl+alt+x"},
            handler=seen.append,
            api=api,
        )
        errors = hotkeys.start()
        self.assertEqual(len(errors), 1)
        self.assertIn("already in use", errors[0])
        self.assertEqual(len(registered), 1)
        messages.put((win_hotkeys.WM_HOTKEY, registered[0][0]))
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline and not seen:
            time.sleep(0.01)
        self.assertEqual(seen, ["cancel"])
        api.PostThreadMessageW = lambda tid, msg, wp, lp: messages.put((win_hotkeys.WM_QUIT, 0)) or True
        hotkeys.stop()
        self.assertEqual(unregistered, [registered[0][0]])


class FakeAudio:
    def __init__(self, duration=2.0, on_start=None):
        self.duration = duration
        self.started = None
        self.recording = False
        self.cancelled = False
        self.error = None
        self._on_start = on_start

    def start(self, path):
        self.started = Path(path)
        Path(path).write_bytes(preview.make_wav(b"\0\0" * 16000))
        self.recording = True
        if self._on_start:
            self._on_start()

    def stop(self):
        self.recording = False
        return self.duration

    def cancel(self):
        self.recording = False
        self.cancelled = True


class FakeTextInput:
    def __init__(self, type_results=None, copy_results=None):
        self.typed = []
        self.copied = []
        self.type_results = list(type_results or [True])
        self.copy_results = list(copy_results or [True])

    def type_text(self, text):
        self.typed.append(text)
        result = self.type_results.pop(0) if len(self.type_results) > 1 else self.type_results[0]
        if isinstance(result, Exception):
            raise result
        return result

    def copy_text(self, text):
        self.copied.append(text)
        result = self.copy_results.pop(0) if len(self.copy_results) > 1 else self.copy_results[0]
        if isinstance(result, Exception):
            raise result
        return result


class FakePreview:
    def __init__(self, final_text=""):
        self.final_text = final_text
        self.started = []
        self.killed = False

    def start(self, audio_path, session_id):
        self.started.append((Path(audio_path), session_id))
        return True

    def stop(self, session_id, wait_seconds=9.0):
        return self.final_text

    def kill(self):
        self.killed = True


class PipelineTests(unittest.TestCase):
    def make_controller(self, directory, cfg=None, audio=None, text_input=None, preview_obj=None, transcribe=None, clean=None):
        state = Path(directory) / "state"
        history = Path(directory) / "history"
        base = {
            "GEMINI_API_KEY": "AIza_test_dummy",
            "GROQ_API_KEY": "",
            "QIRO_LIVE_PREVIEW": "1",
            "CLEANUP_LEVEL": "light",
            "CLEANUP_ALWAYS": "0",
            "OUTPUT": "type",
            "QIRO_MAX_RECORDING_SECONDS": "600",
        }
        base.update(cfg or {})
        states = []
        events = []
        audio = audio or FakeAudio()
        text_input = text_input or FakeTextInput()
        preview_obj = preview_obj or FakePreview(final_text="Hello world.")
        controller = DictationController(
            base,
            audio,
            text_input,
            state,
            history,
            preview=preview_obj,
            transcribe=transcribe or (lambda path: self.fail("transcribe should not be called")),
            clean=clean,
            on_state=states.append,
            send_event=events.append,
            sleep=lambda seconds: None,
        )
        return controller, audio, text_input, preview_obj, states, events

    def test_full_lifecycle_records_transcribes_inserts_and_logs_history(self):
        with tempfile.TemporaryDirectory() as directory:
            controller, audio, text_input, preview_obj, states, events = self.make_controller(directory)
            self.assertTrue(controller.start())
            self.assertEqual(controller.state, DictationState.RECORDING)
            self.assertEqual(controller.status_text(), "recording")
            self.assertTrue(audio.started.exists())
            self.assertEqual(len(preview_obj.started), 1)
            self.assertEqual(events[0]["event"], "recording_start")
            self.assertTrue(controller.stop())
            controller.wait(5)
            self.assertEqual(controller.state, DictationState.COMPLETED)
            self.assertEqual(text_input.typed, ["Hello world."])
            self.assertFalse(audio.started.exists())
            history = (Path(directory) / "history").glob("*.log")
            log_text = next(history).read_text(encoding="utf-8")
            self.assertIn("RAW: Hello world.", log_text)
            self.assertIn("OUT: Hello world.", log_text)
            self.assertEqual(
                states,
                [
                    DictationState.STARTING,
                    DictationState.RECORDING,
                    DictationState.STOPPING,
                    DictationState.AUDIO_READY,
                    DictationState.PROCESSING,
                    DictationState.COMPLETED,
                ],
            )
            self.assertEqual(events[-1], {"event": "preview_final", "session_id": controller.session_id, "success": True})

    def test_transcription_fallback_when_no_live_preview(self):
        with tempfile.TemporaryDirectory() as directory:
            controller, audio, text_input, preview_obj, states, events = self.make_controller(
                directory,
                cfg={"QIRO_LIVE_PREVIEW": "0"},
                transcribe=lambda path: "I want to eat burger, no no pizza.",
            )
            controller.start()
            self.assertEqual(preview_obj.started, [])
            controller.stop()
            controller.wait(5)
            self.assertEqual(controller.state, DictationState.COMPLETED)
            self.assertEqual(text_input.typed, ["I want to eat pizza."])

    def test_hindi_transcript_becomes_hinglish(self):
        with tempfile.TemporaryDirectory() as directory:
            controller, audio, text_input, preview_obj, states, events = self.make_controller(
                directory, transcribe=lambda path: "नमस्ते, आज आप कैसे हैं?"
            )
            preview_obj.final_text = ""
            controller.start()
            controller.stop()
            controller.wait(5)
            self.assertEqual(controller.state, DictationState.COMPLETED)
            self.assertEqual(text_input.typed, ["namaste, aaj aap kaise hain?"])

    def test_cleanup_runs_only_for_disfluent_text_unless_always(self):
        with tempfile.TemporaryDirectory() as directory:
            clean_calls = []

            def fake_clean(raw, cfg):
                clean_calls.append(raw)
                return "Cleaned."

            controller, audio, text_input, preview_obj, states, events = self.make_controller(
                directory,
                cfg={"GROQ_API_KEY": "gsk_test"},
                clean=fake_clean,
            )
            preview_obj.final_text = "Hello, how are you today?"
            controller.start()
            controller.stop()
            controller.wait(5)
            self.assertEqual(clean_calls, [])
            self.assertEqual(text_input.typed, ["Hello, how are you today?"])

            preview_obj.final_text = "Um, the the raw text"
            controller.start()
            controller.stop()
            controller.wait(5)
            self.assertEqual(clean_calls, ["Um, the the raw text"])
            self.assertEqual(text_input.typed[-1], "Cleaned.")

            clean_calls.clear()
            controller.cfg["CLEANUP_ALWAYS"] = "1"
            preview_obj.final_text = "Hello, how are you today?"
            controller.start()
            controller.stop()
            controller.wait(5)
            self.assertEqual(clean_calls, ["Hello, how are you today?"])

    def test_transcription_error_redacts_api_key(self):
        with tempfile.TemporaryDirectory() as directory:
            def fail_transcribe(path):
                raise RuntimeError("auth failed for AIza_test_dummy")

            controller, audio, text_input, preview_obj, states, events = self.make_controller(
                directory, transcribe=fail_transcribe
            )
            preview_obj.final_text = ""
            controller.start()
            controller.stop()
            controller.wait(5)
            self.assertEqual(controller.state, DictationState.ERROR)
            self.assertIn("[redacted]", controller.last_error)
            self.assertNotIn("AIza_test_dummy", controller.last_error)
            self.assertTrue((Path(directory) / "state" / "last_error").exists())
            self.assertFalse((Path(directory) / "state" / "clip.wav").exists())

    def test_empty_transcript_and_short_recording_report_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            controller, audio, text_input, preview_obj, states, events = self.make_controller(
                directory, transcribe=lambda path: "   "
            )
            preview_obj.final_text = ""
            controller.start()
            controller.stop()
            controller.wait(5)
            self.assertEqual(controller.state, DictationState.ERROR)
            self.assertEqual(controller.last_error, "No speech detected")

            short = FakeAudio(duration=0.4)
            controller2, audio2, text2, preview2, states2, events2 = self.make_controller(directory, audio=short)
            controller2.start()
            controller2.stop()
            controller2.wait(5)
            self.assertEqual(controller2.state, DictationState.ERROR)
            self.assertIn("Too short", controller2.last_error)

    def test_cancel_during_recording_kills_preview_and_removes_clip(self):
        with tempfile.TemporaryDirectory() as directory:
            controller, audio, text_input, preview_obj, states, events = self.make_controller(directory)
            controller.start()
            self.assertTrue(controller.cancel())
            self.assertEqual(controller.state, DictationState.CANCELLED)
            self.assertTrue(audio.cancelled)
            self.assertTrue(preview_obj.killed)
            self.assertFalse(audio.started.exists())
            self.assertFalse(controller.stop())
            self.assertEqual(controller.state, DictationState.CANCELLED)

    def test_output_modes_and_clipboard_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            for mode in ("clipboard", "both"):
                with self.subTest(mode=mode):
                    text_input = FakeTextInput()
                    controller, audio, ti, preview_obj, states, events = self.make_controller(
                        directory, cfg={"OUTPUT": mode}, text_input=text_input
                    )
                    controller.start()
                    controller.stop()
                    controller.wait(5)
                    self.assertEqual(controller.state, DictationState.COMPLETED)
                    self.assertEqual(ti.copied, ["Hello world."])
                    if mode == "both":
                        self.assertEqual(ti.typed, ["Hello world."])
                    else:
                        self.assertEqual(ti.typed, [])

            text_input = FakeTextInput(type_results=[False, False], copy_results=[True])
            controller, audio, ti, preview_obj, states, events = self.make_controller(
                directory, text_input=text_input
            )
            controller.start()
            controller.stop()
            controller.wait(5)
            self.assertEqual(controller.state, DictationState.COMPLETED)
            self.assertEqual(ti.copied, ["Hello world."])
            self.assertIn("copied to clipboard", controller.warning)

            text_input = FakeTextInput(type_results=[False, False], copy_results=[False])
            controller, audio, ti, preview_obj, states, events = self.make_controller(
                directory, text_input=text_input
            )
            controller.start()
            controller.stop()
            controller.wait(5)
            self.assertEqual(controller.state, DictationState.ERROR)
            self.assertIn("could not insert", controller.last_error)

    def test_retry_once_then_type_succeeds(self):
        with tempfile.TemporaryDirectory() as directory:
            text_input = FakeTextInput(type_results=[False, True])
            controller, audio, ti, preview_obj, states, events = self.make_controller(
                directory, text_input=text_input
            )
            controller.start()
            controller.stop()
            controller.wait(5)
            self.assertEqual(controller.state, DictationState.COMPLETED)
            self.assertEqual(len(ti.typed), 2)
            self.assertEqual(ti.copied, [])

    def test_recording_timeout_auto_stops(self):
        with tempfile.TemporaryDirectory() as directory:
            controller, audio, text_input, preview_obj, states, events = self.make_controller(
                directory, cfg={"QIRO_MAX_RECORDING_SECONDS": "0.01"}
            )
            controller.start()
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and controller.state != DictationState.COMPLETED:
                time.sleep(0.05)
            self.assertEqual(controller.state, DictationState.COMPLETED)
            self.assertEqual(text_input.typed, ["Hello world."])

    def test_device_disconnect_reports_error(self):
        with tempfile.TemporaryDirectory() as directory:
            audio = FakeAudio()
            controller, audio, text_input, preview_obj, states, events = self.make_controller(directory, audio=audio)
            controller.start()
            audio.error = "microphone disconnected"
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline and controller.state != DictationState.ERROR:
                time.sleep(0.05)
            self.assertEqual(controller.state, DictationState.ERROR)
            self.assertIn("microphone disconnected", controller.last_error)
            self.assertTrue(audio.cancelled)


class PreviewPortabilityTests(unittest.TestCase):
    def test_pread_fallback_reads_without_os_pread(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "a.bin"
            path.write_bytes(b"0123456789")
            fd = os.open(path, os.O_RDONLY)
            try:
                self.assertEqual(preview._pread(fd, 4, 2), b"2345")
                with patch.object(preview.os, "pread", None, create=True):
                    self.assertEqual(preview._pread(fd, 4, 3), b"3456")
            finally:
                os.close(fd)

    def test_state_dir_override_and_preview_command(self):
        with patch.dict(os.environ, {"QIRO_STATE_DIR": "/tmp/qiro-state-test"}, clear=False):
            # RUNTIME is computed at import; paths helper must honour the override.
            self.assertEqual(ipc.runtime_dir({"QIRO_STATE_DIR": "/tmp/qiro-state-test"}), Path("/tmp/qiro-state-test"))
        command = preview_launcher.worker_command(Path("/tmp/a.wav"), "sid", python="python3")
        self.assertIn("--audio", command)
        self.assertIn("sid", command)


class AppCliTests(unittest.TestCase):
    def test_version_help_and_unknown_command(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(qiro_app.main(["--version"]), 0)
        self.assertEqual(buffer.getvalue().strip(), "qiro 1.0.0")
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(qiro_app.main(["--help"]), 0)
        self.assertIn("Qiro.exe", buffer.getvalue())
        self.assertEqual(qiro_app.main(["nonsense"]), 1)

    def test_setup_saves_key_to_configured_file(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "config"
            with patch.dict(os.environ, {"QIRO_CONFIG": str(target)}, clear=False):
                buffer = io.StringIO()
                with redirect_stdout(buffer):
                    self.assertEqual(qiro_app.main(["setup-gemini", "AIza_cli_test"]), 0)
            self.assertIn("GEMINI_API_KEY=AIza_cli_test", target.read_text(encoding="utf-8"))
            with patch.dict(os.environ, {"QIRO_CONFIG": str(target)}, clear=False):
                self.assertEqual(qiro_app.main(["setup-groq", "gsk_cli_test"]), 0)
            text = target.read_text(encoding="utf-8")
            self.assertIn("GEMINI_API_KEY=AIza_cli_test", text)
            self.assertIn("GROQ_API_KEY=gsk_cli_test", text)

    def test_status_prints_idle_when_no_widget_is_running(self):
        with tempfile.TemporaryDirectory() as directory:
            env = {"QIRO_STATE_DIR": directory}
            buffer = io.StringIO()
            with patch.dict(os.environ, env, clear=False), \
                 patch.object(qiro_app, "get_platform", lambda: "windows"):
                with redirect_stdout(buffer):
                    self.assertEqual(qiro_app.main(["status"]), 0)
            self.assertEqual(buffer.getvalue().strip(), "idle")


if __name__ == "__main__":
    unittest.main()
