# Qiro Phase 8 — Speech Quality Report

## Status

**Exploratory; acceptance not met.** The user supplied three short spoken recordings in the prompted order (English, Hindi, Hinglish) and their matching phrase references. The production final path returned nonempty English output for all three. This is one sample per language, and no output was retained in benchmark artifacts.

## Reference check

The references cover a design review on Friday, a correction from 3:30 PM to 4:15 PM, and sending notes to Riya. Each recording was passed through Qiro's existing transcription and cleanup path, with `type_text` redirected to a private temporary capture. Temporary copies, outputs, and history were removed after each run.

| Language | Final path | Token-sequence similarity to intended corrected English | Literal `Riya` check | Literal `4:15` check |
|---|---|---:|---|---|
| English | nonempty; success | 88.2% | absent | absent |
| Hindi | nonempty; success | 52.2% | absent | absent |
| Hinglish | nonempty; success | 68.4% | absent | present |

The similarity is an exploratory `difflib.SequenceMatcher` score over lowercased ASCII letter/number tokens. It is **not WER**, and can penalize equivalent number spelling, name transliteration, or alternate English wording. The literal checks can also miss spoken-number or name variants. They do flag that the expected name and corrected time were not reliably present in the exact expected spelling, so these runs do not demonstrate reliable semantic preservation. A human review of the transcript against the audio/reference is still required before any output-quality claim.

## Preview versus final

The first-window preview request sweep returned nonempty responses for all 12 one-shot language/window combinations. A repeated sweep returned nonempty HTTP 200 for all 36 calls (three repeats per cell), but the script deliberately stores only response length/status/timing, not text. Therefore preview hypotheses were not compared word-for-word with either the spoken references or Qiro's final output. Nonempty preview responses are availability results, not quality results.

The first four-window sweep used these sizes:

- 10/8/2, 8/6/2, 6/4/2, and 5/4/1 seconds (window/interval/overlap).
- One request per language/configuration; no repeated-trial quality estimate.

See [the latency report](PHASE8_LATENCY_REPORT.md) for request times. Smaller windows shortened audio fill but did not consistently shorten API time. This data cannot establish that shorter or adaptive windows preserve meaning.

## Decision

- Keep the 10/8/2 defaults and preview opt-in.
- Keep the final model, translation path, cleanup gate, cleanup behavior, local corrections, and one final insertion unchanged.
- Do not promote an adaptive initial window. A short initial fragment has fewer words and less context; this sweep has neither repeated trials nor per-window reference scoring.
- Treat exact names, times, number words, and spoken retractions as acceptance cases in the next recorded test set.

## Not verified

- At least three human-reference trials per language/window configuration.
- Qiro-captured live microphone preview compared with the exact reference.
- Hinglish code-switching accuracy beyond this one clip.
- Human scoring of meaning preservation, hallucinations, punctuation, and self-correction handling.
- Preview-to-final wording/revision comparison.
- Verified text in a real target application's buffer.
- A labeled Qiro-captured microphone session. One ambiguous take was canceled before finalization to avoid typing into an unverified focused window.

The separate local tiny-model pilot also discarded its three output hypotheses. It provides latency and memory measurements only and is not a speech-quality comparison.
