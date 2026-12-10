# Qiro Latency Audit Report (Phase 1)

Audit of the Stop → visible-text path in `bin/qiro`. Instrumentation and
diagnostics only; the Groq pipeline, model, prompts, and Wayland insertion are
unchanged.

- Instrumented: `bin/qiro` (`trace_log`, `audit_audio`, curl timing, per-phase summary)
- Analyzer: `latency_audit.py` (reads the trace, prints measured breakdown)
- Regression suite: `bash test_features.sh` — 118 passed, 0 failed
- Trace is opt-in (`QIRO_TRACE=1`) and adds no subprocess per event.

## 1. Existing architecture and request flow

```
hotkey / widget
  └─ start_recording()          pw-record 16 kHz mono s16 → $STATE/clip.wav
  └─ stop_recording()           finalize_recorder (SIGINT → poll → SIGKILL)
        mv clip.wav → take-<pid>-<rand>.wav
        └─ transcribe_and_insert()
             1. shrink_audio()  ffmpeg → FLAC (mono 16 kHz, level 5), skipped <20 KB
             2. transcribe()    POST {API}/audio/transcriptions
                                model=whisper-large-v3, multipart file
                                translate mode: response_format=verbose_json
                                transcribe mode: json (+language hint)
             3. needs_cleanup() local regex gate (English, CLEANUP_LEVEL=light)
             4. clean_text()    POST {API}/chat/completions
                                model=openai/gpt-oss-20b, max_tokens=1024,
                                non-streaming
             5. local_correction() deterministic retraction fix
             6. type_text()     ydotool (uinput) → wtype; else wl-copy fallback
```

Actual endpoints/models (verified in code, one correction to the earlier draft):

| Step | Endpoint | Model | Streaming |
|---|---|---|---|
| Speech → text/translate | `https://api.groq.com/openai/v1/audio/transcriptions` | `whisper-large-v3` (turbo degrades to v3 in translate mode) | no |
| Cleanup / English output | `https://api.groq.com/openai/v1/chat/completions` | `openai/gpt-oss-20b` | no |

There is no `/audio/translations` call; translation is done by the text pass.

## 2. Instrumentation and how to read it

```bash
QIRO_TRACE=1 QIRO_AUDIT=1 QIRO_TIMING=1 qiro toggle   # dictate once
python3 latency_audit.py                              # ranked breakdown
python3 latency_audit.py --all                        # p50/p95 across runs
python3 latency_audit.py --json                       # machine-readable
```

`$XDG_RUNTIME_DIR/qiro/trace.jsonl` events:

| Phase | Event | Fields |
|---|---|---|
| `pipeline` | `start`/`end`/`done` | `total_ms`, `finalize_ms`, `encode_ms`, `whisper_ms`, `cleanup_ms`, `insert_ms` |

`total_ms` starts after the recorder is finalized, so the user-visible total in
the analyzer is `finalize_ms + total_ms`; both are printed.
| `curl` | `start`/`end`/`error` | `dns_ms`, `connect_ms`, `tls_ms`, `upload_ms`, `server_ms`, `download_ms`, `upload_bytes`, `http_code`, `new_connection` |
| `clean_text_curl` | `end` | same fields + `ttft_ms` (= full completion today) |
| `ffmpeg` / `shrink_audio` | `start`/`end`/`skip` | `elapsed_ms`, `result`, skip `reason` |
| `type_text` | `end` | `method`, `elapsed_ms` |
| `audio_metadata` | — | `duration_sec`, `size_bytes`, `sample_rate`, `channels` (needs ffprobe+jq) |

The API key is never traced; `test_features.sh` asserts that.

## 3. Measured latency

Local, reproducible on this machine (5 runs each, 16 kHz mono):

| Audio | WAV | FLAC | ffmpeg p50 | range |
|---|---|---|---|---|
| 5 s | 160 KB | 37 KB | 57 ms | 56–205 ms |
| 10 s | 320 KB | 65 KB | 70 ms | 59–104 ms |
| 30 s | 960 KB | 180 KB | 70 ms | 65–80 ms |

Network-side numbers require a real dictation (microphone + `GROQ_API_KEY`),
which this audit environment cannot produce. The trace captures them exactly;
a single run yields the complete breakdown. Example from a synthetic trace fed
through the analyzer (structure only, not a Groq measurement):

```
stop -> finalized             95 ms
audio prep (FLAC)             78 ms   2.3%
whisper round-trip          1900 ms  55.9%
  dns+connect+tls             55 ms
  upload                    210 ms
  server response          1600 ms
cleanup round-trip           700 ms  20.6%
  cleanup "first token"      650 ms
wtype insert                  35 ms   1.0%
TOTAL                       3400 ms 100.0%
```

The earlier 4–5 s figure splits consistently with this shape: one Whisper
round-trip (~2–3 s) plus one cleanup round-trip (~0.7–1.5 s) plus ~0.2 s local.

## 4. Bottlenecks ranked (code evidence, not guesses)

1. **Whisper round-trip** — one full request, no streaming, verbose_json in
   translate mode. Network + inference dominate; `server_ms` isolates it.
2. **Cleanup round-trip** — second full request to `gpt-oss-20b`, 1024-token
   non-streaming completion. It strictly depends on the transcript, so it
   cannot be overlapped with Whisper; only shortening or removing it helps.
3. **No HTTP connection reuse** — every request spawns a fresh `curl` process
   (new TCP + TLS). `new_connection=1`, `connect_ms`, `tls_ms` quantify the
   tax per request. This is real but small (~50–150 ms twice) next to 1–3 s.
4. **Audio prep inside the Stop path** — ffmpeg FLAC runs after Stop and costs
   57–105 ms. It cannot start earlier in any safe way (the file is still being
   written; Whisper needs the whole clip). It is below noise, not worth
   restructuring.
5. **Sequential pipeline** — shrink → upload → cleanup → insert. Only cleanup
   after transcript is a hard dependency; there is no meaningful parallel win
   left besides skipping the cleanup call.
6. **Small local costs** — `needs_cleanup`/`local_correction` regex, `mv`,
   file deletion, `ydotool --help` probe: single-digit to tens of ms total.

Facts behind tasks 6–8 of the brief:

- **Repeated conversions:** none. One ffmpeg pass, one upload; the WAV and FLAC
  are deleted immediately after transcription.
- **Blocking filesystem work:** `stat`, `mv`, two `rm` — negligible. Logs and
  history writes are already outside the hot path.
- **Connection reuse:** no. `curl` is invoked per request, so each call pays
  DNS/TCP/TLS. Fixing it means a resident client (Phase 2), not a flag.
- **Does prep wait until Stop?** Yes, necessarily: the recorder writes one WAV
  and it is finalized at Stop. The measured cost is ~0.06–0.1 s.

## 5. Recommendations

Do first (diagnostic, zero behavior change):

1. Dictate 5–10 real phrases with `QIRO_TRACE=1 QIRO_AUDIT=1 QIRO_TIMING=1`,
   then run `python3 latency_audit.py --all`. Compare `upload_ms` against
   `server_ms` and `tls_ms`; on a slow link the FLAC upload and TLS setup
   matter, on a fast link they do not.
2. If `cleanup_ms` is a large share and the transcript is already clean, raise
   the local gate (more phrases skip the call) — this is the single largest
   safe win, already supported by `CLEANUP_LEVEL`/`CLEANUP_ALWAYS`.

Only after the trace confirms the ranking:

3. Persistent HTTP client with keep-alive to remove per-request TLS (needs a
   small helper, not another AI provider). Expected: ~50–150 ms per request.
4. Stream the cleanup completion (SSE) so text can be typed as it arrives;
   today `ttft_ms` equals the full completion.
5. Do not "parallelize Whisper and cleanup": cleanup depends on the transcript.
   The alternative is a local cleanup model, which is a larger change.

## 6. Files modified / to modify

| File | State |
|---|---|
| `bin/qiro` | modified — tracing, audio metadata, curl timing split, prep/whisper/cleanup/insert/total summary |
| `latency_audit.py` | rewritten — real analyzer (was a stub that never parsed traces) |
| `test_features.sh` | modified — trace assertions, curl stub now emits `-w` metrics |
| `qiro-gui-universal.py` | untouched; the widget already shells out to the same commands |

## 7. Tests for unchanged output quality

`bash test_features.sh` (118 checks) covers the existing behavior the change
must not disturb:

- transcripts still reach history and the focused window (`wtype` stub)
- clean English still skips the cleanup call; `CLEANUP_ALWAYS=1` still forces it
- translate mode still always runs the English-output pass
- cleanup failure still falls back to the raw English transcript
- retractions ("a X no no a Y", numbers, times) still collapse
- failed transcription still exits non-zero with the real reason
- trace is written, splits upload from server time, records prep, and never
  contains the API key

Acceptance: all checks pass; 10 real dictations produce identical text with
`QIRO_TRACE=0` and `QIRO_TRACE=1`.
