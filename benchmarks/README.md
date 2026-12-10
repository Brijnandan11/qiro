# Real speech benchmark workflow

This workflow uses real scripted speech recorded by the user and Qiro's normal
Groq pipeline. Do not use sensitive speech. Nothing in the timing exporter
reads or stores transcript text. Human quality review is a separate local file.

## 1. Prepare

From the repository root, configure one test cell at a time. `qiro` inherits
these environment variables:

```bash
export QIRO_TRACE=1 QIRO_AUDIT=1 QIRO_TIMING=1
export MODE=translate
export CLEANUP_ALWAYS=0
export CLEANUP_REASONING=low
```

Choose the correct Qiro language/mode configuration for the test. For Hindi or
Hinglish to English, use translate mode. Do not change model or prompt within a
sample group. The project `.env` supplies the API key; never print it or copy it
into benchmark files.

Before each phrase, set only non-sensitive tags, then use the usual push-to-talk
action and speak the row from `phrases.md`:

```bash
export QIRO_BENCHMARK_SAMPLE_ID=en-s-01
export QIRO_BENCHMARK_LANGUAGE=english
export QIRO_BENCHMARK_CATEGORY=short
qiro toggle
```

Press the same push-to-talk action to stop. Qiro stores timings in
`$XDG_RUNTIME_DIR/qiro/trace.jsonl` and audio metadata in
`$XDG_RUNTIME_DIR/qiro/audit.jsonl`. It does not save benchmark audio as part of
this workflow. Verify the text inserted in the focused test editor and record
a human-reviewed quality row separately.

To retain one audio sample for exact-replay A/B, record it yourself outside
the repository (Ctrl+C stops `pw-record`):

```bash
mkdir -p "$HOME/qiro-private-benchmark-audio"
pw-record --rate 16000 --channels 1 --format s16 --container wav \
  "$HOME/qiro-private-benchmark-audio/en-m-04.wav"
```

Speak one scripted phrase after recording starts. Keep these audio files
private, use only non-sensitive speech, and delete them after A/B review.

Collect at least 25 samples: 10 short, 10 medium, 5 long; ensure at least 5
English, 5 Hindi, 5 Hinglish, and 5 containing a self-correction. The phrase
set provides more than the minimum and overlaps these categories. Run normal
cleanup-gate samples separately from `CLEANUP_ALWAYS=1` comparisons.

## 2. Reasoning effort A/B

Use the same scripted phrase/audio conditions, and alternate order by sample
pair (A then B, next pair B then A). Keep STT model, mode, cleanup level, prompt,
and audio wording fixed. Force cleanup for both arms:

```bash
export CLEANUP_ALWAYS=1 CLEANUP_REASONING=medium
# Record and review the selected A sample(s).
export CLEANUP_REASONING=low
# Repeat the same phrase(s), alternating order across pairs.
```

For a strict paired A/B, record one non-sensitive scripted utterance as a WAV
with the user's consent, then replay that same file in both arms using the
provided helper. The helper copies the source to Qiro's runtime directory,
leaves the source WAV untouched, forces cleanup in both runs, tags each run,
and types one result per invocation:

```bash
benchmarks/scripts/replay_sample.sh ./private-samples/en-m-04.wav en-m-04-medium english medium+number_correction medium
benchmarks/scripts/replay_sample.sh ./private-samples/en-m-04.wav en-m-04-low english medium+number_correction low
```

Keep the source audio outside the repository and remove it when the review is
complete. Alternate which arm runs first across paired samples.

## 3. Export timing metadata

From the repository root:

```bash
python3 benchmarks/scripts/export_results.py \
  --trace "${XDG_RUNTIME_DIR:-/tmp}/qiro/trace.jsonl" \
  --audit "${XDG_RUNTIME_DIR:-/tmp}/qiro/audit.jsonl" \
  --output benchmarks/results/timing.csv
```

Use `--sample-prefix pilot-` or another ID prefix to export only a selected
benchmark batch.

The exporter creates one row per dictation, including sample tags, Whisper's
detected source-language metadata, duration, file size, model, reasoning
level, cleanup decision, HTTP status and request breakdown. Detected language
is not a human quality judgment. The exporter does not export transcripts,
audio paths, API keys, or errors.
Results are ignored by Git by default.

Review the summary with:

```bash
python3 latency_audit.py --file "${XDG_RUNTIME_DIR:-/tmp}/qiro/trace.jsonl" --all
python3 latency_audit.py --file "${XDG_RUNTIME_DIR:-/tmp}/qiro/trace.jsonl" --json
```

For each quality sample, copy the expected meaning into a local copy of
`expected/quality_review_template.csv`. Manually inspect Qiro's inserted final
text and rate meaning, language recognition, correction handling, and
readability. Do not use exact string equality as the quality criterion.

## 4. Minimum sample targets

- 10 short, 10 medium, 5 long recordings.
- 5 English, 5 Hindi, 5 Hinglish.
- 5 self-correction recordings (include number/time corrections).
- At least 10 normal cleanup-gate samples across language groups.
- At least 5 paired medium/low reasoning comparisons with reviewed output.

These are minimums; report actual counts and missing categories. Calculate
p50/p95 separately by phrase size, language, mode, and reasoning level. Mark
small groups as exploratory. Never present local stubs or synthetic fixtures as
real API results.

## 5. Phase 5 connection reuse comparison

For a connection reuse A/B, convert three or more non-sensitive sample files
to the same 16 kHz mono FLAC format Qiro uploads, then run the paired helper:

```bash
python3 benchmarks/scripts/pipeline_connection_reuse_experiment.py \
  --sample WA-2=/path/to/WA-2.flac \
  --sample WA-3=/path/to/WA-3.flac \
  --sample WA-5=/path/to/WA-5.flac \
  --output /tmp/qiro-connection-results.json
```

The helper alternates arm order, compares fresh curl connections with one
persistent connection reused between Whisper and cleanup, includes initial
setup in the persistent total, and retries one empty usable Whisper result like
Qiro. A preflight transcription pins cleanup request bytes across both arms
when Whisper's wording varies. Request and response bodies stay in memory; the
result file contains timings, HTTP statuses, sample IDs, and equality flags
only. Use only audio approved for cloud transcription. Results with a small
sample count are exploratory; p95 is especially coarse.

## 6. Phase 8 preview-window sweep

From the repository root, load Qiro's normal `.env` without printing the key,
then run the four window settings against one labeled recording per language:

```bash
bash -c 'source ./bin/qiro --version >/dev/null; PYTHONPATH=bin python3 benchmarks/scripts/phase8_window_sweep.py \
  --recording english=/path/to/english.ogg \
  --recording hindi=/path/to/hindi.ogg \
  --recording hinglish=/path/to/hinglish.ogg'
```

The helper decodes each recording locally, sends only the first configured
window to the existing Groq preview endpoint, and prints per-attempt status,
duration, and output character count. It never prints or stores returned
speech text. `--repeats 3` runs three serial API requests per cell; use matching
reference phrases and report small samples as exploratory. This measures
request latency, not live microphone startup, UI presentation, or quality.

## Privacy

Trace and audit files contain timing/audio metadata, not transcript content.
They are runtime files under `$XDG_RUNTIME_DIR`, not Git artifacts. Human
quality sheets can contain speech text and must remain local/ignored. Do not
commit raw audio, API credentials, or unreviewed transcripts.
