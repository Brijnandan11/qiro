# Qiro — Phase 2: Latency Optimization Report

Scope: the existing Groq pipeline only. No provider change, no model default
change, no prompt rewrite, no change to push-to-talk or Wayland insertion.

**Measurement status — read this first.** The current runtime has no
`$XDG_RUNTIME_DIR/qiro/trace.jsonl`, so no real dictation measurements are
available here. API-side before/after latency, model comparisons, and cleanup
skip rate remain unmeasured. Do not treat synthetic test timings or Phase 1
example timings as real API measurements.

## 1. Files modified

| File | Change |
|---|---|
| `bin/qiro` | cleanup reasoning effort, auto-detect aware cleanup gate, STT model env override, one-spawn file/history cleanup, extra trace fields |
| `test_features.sh` | cleanup-gate and behavior regression cases |
| `README.md`, `etc/config.example` | document `QIRO_STT_MODEL` and `CLEANUP_REASONING` |
| `PHASE2_LATENCY_REPORT.md` | this report |
| `latency_audit.py` | report cleanup server response separately; TTFT is unavailable without streaming |

`LATENCY_AUDIT_REPORT.md` and Phase 1 tracing are unchanged.

## 2. Optimizations implemented

### A. Cleanup reasoning effort (largest API-side win)

`openai/gpt-oss-20b` is a reasoning model and **defaults to `medium` reasoning
effort** (Groq docs: API reference, reasoning guide). Qiro was paying for
hidden reasoning tokens before every cleaned/translated line.

- New `CLEANUP_REASONING` / `QIRO_CLEANUP_REASONING`, default **`low`**.
- Sent as `reasoning_effort` **only for `openai/gpt-oss-*` models**; other chat
  models reject the field, so it is omitted for them.
- `CLEANUP_REASONING=medium` restores the previous request byte-for-byte
  (apart from this field), making rollback one line of config.
- Prompt text, `max_tokens`, temperature, model and fallbacks are untouched.

Reduced reasoning effort may affect output quality. Without real A/B
dictations this remains a configurable, unverified tradeoff rather than a
demonstrated safe optimization.

### B. Auto-detect now feeds the cleanup gate

Previously, `LANGUAGE=""` (auto-detect) in transcription mode sent every
transcript through the cleanup model, because the gate only ran when the
hint was literally `en`. Now auto-detect requests `response_format=verbose_json`,
saves the detected language (the same way translate mode already did), and
applies the existing clean-English gate when the detected language is English.

- Text output is unchanged: still `jq -r '.text'`.
- Non-English detection leaves cleanup on, unchanged.
- Missing/unreadable language leaves cleanup on.
- `CLEANUP_ALWAYS=1` still forces cleanup.
- Translate mode is unchanged: non-English source always gets the pass.

This removes a whole round trip for clean English dictations by users who
chose auto-detect. Estimated saving equals one cleanup request
(~0.7–1.5 s from Phase 1), not measured here.

### C. STT model is configurable, default untouched

- `QIRO_STT_MODEL` overrides `STT_MODEL` from the environment; a config-file
  `STT_MODEL` still wins over it.
- Default remains `whisper-large-v3`.
- Existing translate-mode rule is preserved: a turbo model is upgraded to
  `whisper-large-v3` for translation requests, because turbo cannot translate.

No model default was changed. `whisper-large-v3-turbo` was **not** benchmarked
against Hindi/Hinglish quality here, so it is offered as an opt-in only.

### D. Smaller local work on the Stop path

- History timestamp and log-file month now come from one `date` spawn instead
  of two (`${stamp:0:7}`), saving ~0.44 ms.
- The WAV and FLAC are deleted with one `rm` invocation instead of two,
  saving ~0.37 ms.
- Both preserve paths, formats and ordering.

### E. Instrumentation additions

`pipeline end` now also records `stt_model`, `cleanup_ran`,
`cleanup_reasoning`, `first_visible_ms` and `final_visible_ms`. (Without
streaming, both visible fields equal the total, as insertion is the final
step.) Existing fields and opt-in behavior (`QIRO_TRACE=1`) are unchanged.

## 3. Locally measured results

| Measurement | Result |
|---|---|
| `needs_cleanup()` | local test cases only; individual timings are dominated by process/test-run overhead |
| FLAC encode, 5 s speech, ffmpeg level 0 vs 5 | 42–47 ms both; level 5 is 11 KB smaller |
| FLAC encode, 30 s noise, levels 0/1/3/5/8 | 58/68/56/51/67 ms; size within 5% |
| Two `date` spawns → one | 876 µs → ~440 µs |
| Two `rm` spawns → one | 769 µs → ~400 µs |

Audio preparation is process-startup bound: changing FLAC compression level
does not buy time, so it was left at level 5. The gate is small but not free;
it was not restructured because that risk buys <1% of the Stop-to-text time.

## 4. Deliberately not implemented

- **Persistent HTTP client / connection reuse.** Real saving is one
  DNS+TCP+TLS setup per request, estimated at ~50–150 ms each in Phase 1 but
  never measured. Implementing it means a resident client plus multipart,
  timeout, retry and error-message compatibility — a large surface for a
  few percent, and the brief says not to if overhead is insignificant.
  The trace already records `dns_ms`, `connect_ms`, `tls_ms` and
  `new_connection`; Phase 3 should decide from that data.
- **Streaming cleanup with progressive typing.** Partial model text cannot be
  validated and `local_correction()` needs the final string. Typing partials
  could leave the focused field corrupted, so final-only insertion is kept.
  Streaming would not reduce final completion time; it would only add risk.
- **Cleanup prompt rewrite.** The prompt is long and repetitive, but prefill is
  a few milliseconds at Groq speeds. Removing reinforcement text risks changing
  cleanup/translation behavior for no meaningful latency win.
- **Changing the default STT model.** No API access to benchmark Hindi,
  Hinglish, numbers or self-corrections, so no default change.
- **Opus/MP3 upload.** Smaller, but lossy; that could change transcription.

## 5. Quality and regression tests

`bash test_features.sh` → **167 passed, 0 failed**. Tests use canned API
responses; they validate request routing and local behavior, not real
recognition or translation quality.

Added local gate cases cover clean English, filler words, repeated words,
number and time corrections, empty input, and romanized Hinglish. A narrow set
of distinctive Hindi words keeps likely Hinglish from being mistaken for clean
English when Whisper reports an English language. Ordinary English negative
cases pass. This heuristic cannot identify every mixed-language utterance;
unknown or detected non-English languages still take the cleanup path.

New coverage:
- gate: time correction (`10 PM, no no, 12 PM`), empty transcript;
- request: default `reasoning_effort=low`, `medium` override, omission for
  non-gpt models;
- `QIRO_STT_MODEL` override and unchanged default;
- auto-detect clean English skips cleanup, auto-detect Hindi does not;
- translate mode still cleans Hindi and romanised Hinglish;
- trace records STT model and final-visible timing.

Existing translation, retraction, fallback, history, Wayland insertion and
API-key-redaction tests all still pass.

## 6. Limitations / unverified

- Cleanup skip rate after the gate change is not measured on real audio.
- `reasoning_effort=low` output equivalence is not A/B verified. Expected to be
  identical for simple cleanup, but this is an estimate.
- No wall-clock before/after Stop-to-text number exists for this phase. The
  trace directory contained no `trace.jsonl` when inspected.

## 7. How to verify on a real machine

```bash
# A: current behavior baseline (medium reasoning)
QIRO_TRACE=1 QIRO_TIMING=1 CLEANUP_ALWAYS=1 CLEANUP_REASONING=medium qiro toggle
python3 latency_audit.py --all

# B: new default
QIRO_TRACE=1 QIRO_TIMING=1 CLEANUP_ALWAYS=1 CLEANUP_REASONING=low qiro toggle
python3 latency_audit.py --all
```

Compare `cleanup_ms` between A and B over 5–10 identical phrases per language,
and compare the inserted text. If `tls_ms + connect_ms` is a large share of the
total, connection reuse is worth Phase 3.

## 8. Recommended Phase 3

1. Capture 5–10 real traces per language/mode; fill in the API-side numbers.
2. If `connect_ms + tls_ms` is consistently >100 ms per request, add one small
   persistent client used by both requests, with the current curl path as
   fallback, and keep 429/5xx retry semantics.
3. Only then consider streaming cleanup, and only if validated partial text is
   genuinely insertable.
