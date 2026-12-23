"""Windows microphone recording through sounddevice (PortAudio/WASAPI).

Writes the same 16 kHz mono 16-bit PCM WAV format that the Linux pipeline and
the Gemini Live preview worker expect.
"""
from __future__ import annotations

import logging
import struct
import threading
from pathlib import Path

from qiro import paths

SAMPLE_RATE = 16000
CHANNELS = 1
SAMPLE_WIDTH = 2
BYTES_PER_FRAME = CHANNELS * SAMPLE_WIDTH

log = logging.getLogger("qiro.audio")


class AudioError(Exception):
    """Recording cannot start or continue."""


def _load_sd():
    try:
        import sounddevice as sd
    except Exception as exc:
        raise AudioError(
            "Windows microphone recording needs the 'sounddevice' package "
            "(install with: pip install sounddevice)"
        ) from exc
    return sd


def list_input_devices() -> list[dict]:
    """Return input microphones with index, name and default flag."""
    sd = _load_sd()
    devices: list[dict] = []
    try:
        default_in = sd.default.device[0]
    except Exception:
        default_in = None
    try:
        queried = sd.query_devices()
    except Exception as exc:
        raise AudioError(f"could not query audio devices: {exc}") from exc
    for idx, device in enumerate(queried):
        try:
            channels = int(device.get("max_input_channels", 0))
        except Exception:
            channels = 0
        if channels < 1:
            continue
        devices.append(
            {
                "index": idx,
                "name": str(device.get("name", f"Device {idx}")),
                "default": idx == default_in,
                "sample_rate": int(device.get("default_samplerate") or 0),
                "channels": channels,
            }
        )
    return devices


def resolve_device(mic_source: str = ""):
    """Map MIC_SOURCE (empty, numeric index or name substring) to a device."""
    text = (mic_source or "").strip()
    if not text:
        return None
    sd = _load_sd()
    if text.isdigit():
        idx = int(text)
    else:
        matches = [d for d in list_input_devices() if text.lower() in d["name"].lower()]
        if not matches:
            raise AudioError(
                f"microphone '{text}' not found — run 'Qiro.exe devices' (Linux: qiro devices) to list microphones"
            )
        idx = matches[0]["index"]
    try:
        info = sd.query_devices(idx)
        channels = int(info.get("max_input_channels", 0))
        name = str(info.get("name", f"Device {idx}"))
    except Exception as exc:
        raise AudioError(f"microphone device {idx} is not available") from exc
    if channels < 1:
        raise AudioError(f"device {idx} ({name}) is not an input microphone")
    return idx


def wav_header(data_bytes: int = 0) -> bytes:
    return struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_bytes,
        b"WAVE",
        b"fmt ",
        16,
        1,
        CHANNELS,
        SAMPLE_RATE,
        SAMPLE_RATE * BYTES_PER_FRAME,
        BYTES_PER_FRAME,
        SAMPLE_WIDTH * 8,
        b"data",
        data_bytes,
    )


class Recorder:
    """Thread-safe 16 kHz mono WAV recorder.

    The WAV header is written first and patched on stop, so the live preview
    worker can tail the growing file exactly as it does with ``pw-record``.
    """

    def __init__(self, mic_source: str = "", max_seconds: float = 600.0, stream_factory=None):
        self.mic_source = mic_source
        self.max_seconds = max_seconds
        self._stream_factory = stream_factory
        self._lock = threading.RLock()
        self._stream = None
        self._file = None
        self._path: Path | None = None
        self._frames = 0
        self._state = "idle"  # idle | recording | stopping
        self._error: str | None = None
        self._closed = False
        self._limit_hit = False

    @property
    def recording(self) -> bool:
        with self._lock:
            return self._state == "recording"

    @property
    def error(self) -> str | None:
        with self._lock:
            return self._error

    @property
    def limit_hit(self) -> bool:
        with self._lock:
            return self._limit_hit

    def _default_stream(self, device, callback):
        sd = _load_sd()

        def _finished():
            # Fires for our own stop too; only flag an unexpected end.
            with self._lock:
                if (
                    self._state == "recording"
                    and not self._closed
                    and self._error is None
                ):
                    self._error = "microphone disconnected or audio stream stopped"
            log.warning("audio stream finished while recording")

        return sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            device=device,
            callback=callback,
            finished_callback=_finished,
        )

    def _on_audio(self, indata, frames, time_info=None, status=None) -> None:
        with self._lock:
            if self._closed or self._file is None:
                return
            if status and str(status):
                log.debug("audio callback status: %s", status)
            if hasattr(indata, "tobytes"):
                data = indata.tobytes()
            else:
                data = bytes(indata)
            usable = len(data) - (len(data) % BYTES_PER_FRAME)
            if usable <= 0:
                return
            try:
                self._file.write(data[:usable])
                self._file.flush()
            except OSError as exc:
                self._error = f"could not write the recording: {exc}"
                return
            self._frames += usable // BYTES_PER_FRAME
            if self.max_seconds > 0 and self._frames >= self.max_seconds * SAMPLE_RATE:
                self._limit_hit = True

    def start(self, path) -> None:
        with self._lock:
            if self._state != "idle":
                raise AudioError("already recording")
            target = Path(path)
            paths.ensure_dir(target.parent)
            self._path = target
            self._error = None
            self._limit_hit = False
            self._closed = False
            self._frames = 0
            try:
                self._file = target.open("wb")
                self._file.write(wav_header(0))
                self._file.flush()
            except OSError as exc:
                self._file = None
                raise AudioError(f"could not create the recording file: {exc}") from exc
            try:
                device = (
                    None if self._stream_factory is not None else resolve_device(self.mic_source)
                )
                factory = self._stream_factory or self._default_stream
                stream = factory(device, self._on_audio)
            except Exception as exc:
                self._close_file(finalize=False, delete=True)
                if isinstance(exc, AudioError):
                    raise
                raise AudioError(f"could not open the microphone: {exc}") from exc
            self._stream = stream
            self._state = "recording"
            try:
                stream.start()
            except Exception as exc:
                try:
                    stream.close()
                except Exception:
                    pass
                self._stream = None
                self._state = "idle"
                self._close_file(finalize=False, delete=True)
                raise AudioError(f"could not start the microphone: {exc}") from exc

    def _close_file(self, finalize: bool, delete: bool) -> None:
        file_obj = self._file
        self._file = None
        path = self._path
        frames = self._frames
        if file_obj is not None:
            try:
                if finalize:
                    file_obj.seek(0)
                    file_obj.write(wav_header(frames * BYTES_PER_FRAME))
                    file_obj.flush()
            except OSError:
                pass
            try:
                file_obj.close()
            except OSError:
                pass
        if delete and path is not None:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def _close_stream(self) -> None:
        stream = self._stream
        self._stream = None
        if stream is None:
            return
        try:
            stream.stop()
        except Exception:
            pass
        try:
            stream.close()
        except Exception:
            pass

    def stop(self) -> float:
        with self._lock:
            if self._state != "recording":
                if self._state == "idle":
                    return self._frames / SAMPLE_RATE
                raise AudioError("recorder is busy")
            self._state = "stopping"
            self._closed = True
        self._close_stream()
        with self._lock:
            self._close_file(finalize=True, delete=False)
            duration = self._frames / SAMPLE_RATE
            self._state = "idle"
            return duration

    def cancel(self) -> None:
        with self._lock:
            if self._state == "idle":
                return
            self._state = "stopping"
            self._closed = True
        self._close_stream()
        with self._lock:
            self._close_file(finalize=False, delete=True)
            self._frames = 0
            self._state = "idle"
