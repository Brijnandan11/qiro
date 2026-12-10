#!/usr/bin/env bash
# qiro smoke tests: exercises the real functions from bin/qiro with a stubbed
# curl (no audio, no network, no API key) and statically checks the widget.
#
# Usage: bash test_features.sh
set -uo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE" || exit 1

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

PASS=0
FAIL=0
declare -a FAILED=()

# ---- curl stub -------------------------------------------------------------
mkdir -p "$TMP/bin"
cat >"$TMP/bin/curl" <<'STUB'
#!/usr/bin/env bash
# Records argv, then prints a canned Groq-shaped response.
{ printf '%s\n' "===CALL==="; printf '%s\n' "$@"; } >>"$STUB_CAPTURE"
if [[ "${STUB_FAIL:-0}" == "1" ]]; then
  echo "curl: (7) Failed to connect" >&2
  exit 7
fi
if [[ "${STUB_TIMEOUT:-0}" == "1" ]]; then
  echo "curl: (28) Operation timed out" >&2
  exit 28
fi
url=""
for a in "$@"; do
  [[ "$a" == http* ]] && url="$a"
done
if [[ "${STUB_FAIL_CHAT:-0}" == "1" && "$url" == */chat/completions ]]; then
  echo "curl: (7) Failed to connect" >&2
  exit 7
fi
# Emit a curl -w line with the fields qiro's latency trace parses.
METRICS="${STUB_HTTP_STATUS:-200} 0.001 0.010 0.030 0.035 0.050 0.900 0.920 12345"
case "$url" in
  */audio/translations)
    # translate_audio only reads the http_code tail; keep it a plain code.
    printf '{"text":"%s"}\n200' "${STUB_TRANSLATE_TEXT:-Translated fallback.}" ;;
  */audio/transcriptions)
    if [[ "${STUB_HTTP_STATUS:-200}" != "200" ]]; then
      printf '{"error":{"message":"stub HTTP failure"}}\n%s' "$METRICS"
    elif [[ "${STUB_ALWAYS_EMPTY:-0}" == "1" ]]; then
      printf '{"text":"","language":"English"}\n%s' "$METRICS"
    elif [[ "${STUB_EMPTY_FIRST:-0}" == "1" ]] && [[ "$(grep -c '^===CALL===$' "$STUB_CAPTURE")" == "1" ]]; then
      printf '{"text":"","language":"English"}\n%s' "$METRICS"
    elif [[ -n "${STUB_AUDIO_JSON:-}" ]]; then
      printf '%s\n%s' "$STUB_AUDIO_JSON" "$METRICS"
    else
      printf '{"text":"%s","language":"%s"}\n%s' "${STUB_TEXT:-hola mundo}" "${STUB_LANGUAGE:-Spanish}" "$METRICS"
    fi ;;
  */chat/completions)
    if [[ "${STUB_CHAT_STATUS:-200}" != "200" ]]; then
      printf '{"error":{"message":"stub chat failure"}}\n%s' "${STUB_CHAT_STATUS} ${METRICS#* }"
    else
      printf '{"choices":[{"message":{"content":"%s"}}]}\n%s' "${STUB_CHAT_TEXT:-Hello world.}" "$METRICS"
    fi ;;
  *)
    printf '{}\n%s' "$METRICS" ;;
esac
STUB
chmod +x "$TMP/bin/curl"

# Text-injection stub: the pipeline must really reach the focused window.
cat >"$TMP/bin/wtype" <<'WSTUB'
#!/usr/bin/env bash
[[ "${STUB_TYPE_FAIL:-0}" == "1" ]] && exit 1
[[ "${1:-}" == -- ]] && shift
printf '%s\n' "$*" >>"$STUB_TYPED"
WSTUB
chmod +x "$TMP/bin/wtype"
cat >"$TMP/bin/wl-copy" <<'CSTUB'
#!/usr/bin/env bash
exit 1
CSTUB
chmod +x "$TMP/bin/wl-copy"
cat >"$TMP/bin/ydotool" <<'YDSTUB'
#!/usr/bin/env bash
if [[ "${1:-}" == type && "${2:-}" == --help ]]; then
  printf 'Usage: type\n  -d, --key-delay=N\n  -H, --key-hold=N\n'
  exit 0
fi
[[ "${STUB_TYPE_FAIL:-0}" == "1" ]] && exit 1
[[ "${1:-}" == type ]] && shift
for arg in "$@"; do
  [[ "$arg" == -- ]] && break
  printf '%s\n' "$arg"
done >"$STUB_YDOTOOL_CAPTURE"
YDSTUB
chmod +x "$TMP/bin/ydotool"

export PATH="$TMP/bin:$PATH"
export STUB_CAPTURE="$TMP/capture"
export STUB_TYPED="$TMP/typed"
export STUB_YDOTOOL_CAPTURE="$TMP/ydotool-args"
: >"$STUB_TYPED"
export STUB_FAIL=0
export STUB_FAIL_CHAT=0

# ---- load the real implementation -----------------------------------------
# Keep the install's .env and the user's config out of the test.
export QIRO_ENV="$TMP/no-env"
export QIRO_CONFIG="$TMP/no-config"
export XDG_RUNTIME_DIR="$TMP/run"
mkdir -p "$XDG_RUNTIME_DIR"
export GROQ_API_KEY="gsk_test_dummy"

# Sourcing runs the CLI dispatcher; "--version" makes it exit without recording.
# shellcheck disable=SC1091
source "./bin/qiro" --version >/dev/null
set +u   # the sourced script enables -u; tests read optional vars

now_ms() { printf '%s' "${EPOCHREALTIME/./}"; }
ms_since() { # $1 start (EPOCHREALTIME style) → milliseconds elapsed
  local a="${1/./}" b; b="$(now_ms)"
  printf '%d' $(( (10#$b - 10#$a) / 1000 ))
}

check() { # check <description> <expected> <actual> <elapsed_ms>
  local desc="$1" want="$2" got="$3" ms="$4"
  if [[ "$got" == "$want" ]]; then
    PASS=$((PASS + 1))
    printf '  PASS  %-52s %5sms\n' "$desc" "$ms"
  else
    FAIL=$((FAIL + 1)); FAILED+=("$desc (want=$want got=$got)")
    printf '  FAIL  %-52s %5sms   want=%s got=%s\n' "$desc" "$ms" "$want" "$got"
  fi
}

section() { printf '\n== %s ==\n' "$1"; }

# ===========================================================================
section "needs_cleanup() — English"
# expected: 0 = cleanup needed, 1 = clean
t0="$EPOCHREALTIME"; needs_cleanup "Hello, how are you today?"; rc=$?; check "clean sentence" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "I will send the revised draft this afternoon."; rc=$?; check "clean English sentence" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "The meeting is at 3 PM."; rc=$?; check "clean English time sentence" 1 "$rc" "$(ms_since "$t0")"

for filler in um uh erm hmm ah; do
  t0="$EPOCHREALTIME"; needs_cleanup "I was $filler thinking about it"; rc=$?
  check "filler: $filler" 0 "$rc" "$(ms_since "$t0")"
done

t0="$EPOCHREALTIME"; needs_cleanup "It was, you know, fine"; rc=$?; check "filler: you know" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "Um, I think we should leave now."; rc=$?; check "English sentence with filler" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "I mean it is fine"; rc=$?; check "filler: I mean" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "It is sort of blue"; rc=$?; check "filler: sort of" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "It is kind of blue"; rc=$?; check "filler: kind of" 0 "$rc" "$(ms_since "$t0")"

t0="$EPOCHREALTIME"; needs_cleanup "the the cat sat"; rc=$?; check "stuttered word" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "We should should leave soon."; rc=$?; check "English sentence with repeated word" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "a rough idea. This is a rough idea"; rc=$?; check "repeated phrase" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "I am not a human being. Actually, I am a ghost."; rc=$?; check "spoken correction" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "She do not like to play football."; rc=$?; check "subject/verb agreement" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "We need 10 persons. No no no, we need 12 persons."; rc=$?; check "no-no-no correction" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "I need 10 copies, no, 12 copies."; rc=$?; check "number self-correction" 0 "$rc" "$(ms_since "$t0")"

# Situations that used to slip through the gate and type the disfluency raw.
t0="$EPOCHREALTIME"; needs_cleanup "the, the cat sat"; rc=$?; check "stutter split by a comma" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "wait... let me think"; rc=$?; check "hesitation ellipsis" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "so i think we should go"; rc=$?; check "bare lowercase i (unpunctuated)" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "Basically it works fine"; rc=$?; check "filler: basically" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "er I forgot the name"; rc=$?; check "filler: er" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "okay so the plan is simple"; rc=$?; check "filler: okay so" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "so like the plan is fine"; rc=$?; check "filler: bare 'like' after so/and" 0 "$rc" "$(ms_since "$t0")"

# Capitals and ordinary prose must still skip the pass.
t0="$EPOCHREALTIME"; needs_cleanup "The meeting is at 3 PM."; rc=$?; check "clean prose still skips" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "The meeting is at 10 PM, no no, 12 PM."; rc=$?; check "time correction needs cleanup" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "The meeting is at 10 PM, no, make that 12 PM."; rc=$?; check "spoken time self-correction" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup ""; rc=$?; check "empty transcript is not sent to cleanup" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "mujhe kal meeting mein jaana hai"; rc=$?; check "Hinglish-like input is conservatively cleaned" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "Send the report to Ines tomorrow."; rc=$?; check "name with capital I still skips" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "Let me send it to you now."; rc=$?; check "'let me' is not a filler" 1 "$rc" "$(ms_since "$t0")"

# Literal comparisons must not be treated as fillers.
t0="$EPOCHREALTIME"; needs_cleanup "Sort of blue means a shade of blue."; rc=$?; check "literal 'sort of' (documented gap)" 0 "$rc" "$(ms_since "$t0")"

# ===========================================================================
section "needs_cleanup() — other languages (English-only detector)"
es="Hola, ¿cómo estás hoy? Todo bien."
de="Guten Tag, wie geht es dir heute?"
fr="Bonjour, comment allez-vous aujourd'hui ?"
ja="こんにちは、今日は元気ですか。"
hi="नमस्ते, आज आप कैसे हैं?"
ar="مرحبا كيف حالك اليوم؟"
t0="$EPOCHREALTIME"; needs_cleanup "$es"; rc=$?; check "Spanish clean (no false trigger)" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "$de"; rc=$?; check "German clean (no false trigger)" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "$fr"; rc=$?; check "French clean (no false trigger)" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "$ja"; rc=$?; check "Japanese clean (no false trigger)" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "$hi"; rc=$?; check "Hindi clean (no false trigger)" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "$ar"; rc=$?; check "Arabic clean (no false trigger)" 1 "$rc" "$(ms_since "$t0")"

# Non-English filler is NOT detected locally by design: the detector is
# English-only, so non-English transcripts skip the gate and always get the
# cleanup pass (see transcribe_and_insert), where the model handles them.
t0="$EPOCHREALTIME"; needs_cleanup "este, eh, bueno, o sea"; rc=$?; check "Spanish filler (detector is EN-only)" 1 "$rc" "$(ms_since "$t0")"

# ===========================================================================
section "clean_text() — CLEANUP_LEVEL=none passthrough"
MODE="transcribe"
CLEANUP_LEVEL="none"
: >"$STUB_CAPTURE"
t0="$EPOCHREALTIME"; out="$(clean_text "Um, the the raw text")"; rc=$?; ms="$(ms_since "$t0")"
check "returns raw text unchanged" "Um, the the raw text" "$out" "$ms"
check "makes no API call" "" "$(cat "$STUB_CAPTURE")" 0

# ===========================================================================
section "clean_text() — API success"
CLEANUP_LEVEL="light"; CLEANUP_MODEL="openai/gpt-oss-20b"; MODE="transcribe"
: >"$STUB_CAPTURE"
t0="$EPOCHREALTIME"; out="$(clean_text "um hello world")"; rc=$?; ms="$(ms_since "$t0")"
check "parses model output" "Hello world." "$out" "$ms"
t0="$EPOCHREALTIME"
grep -q "$API_BASE/chat/completions" "$STUB_CAPTURE"; check "posts to chat/completions" 0 "$?" "$(ms_since "$t0")"
grep -q "Expect:" "$STUB_CAPTURE"; check "cleanup disables Expect 100-continue" 0 "$?" 0
grep -q '"model": *"openai/gpt-oss-20b"' "$STUB_CAPTURE" || grep -q 'openai/gpt-oss-20b' "$STUB_CAPTURE"
check "sends CLEANUP_MODEL" 0 "$?" 0
# gpt-oss defaults to medium reasoning; low cuts hidden reasoning tokens.
grep -q '"reasoning_effort": *"low"' "$STUB_CAPTURE"
check "default cleanup reasoning effort is low" 0 "$?" 0
CLEANUP_REASONING="medium"
: >"$STUB_CAPTURE"
out="$(clean_text "um hello world")"
grep -q '"reasoning_effort": *"medium"' "$STUB_CAPTURE"
check "CLEANUP_REASONING=medium is honoured" 0 "$?" 0
# Non-gpt models reject the field, so it must not be sent to them.
CLEANUP_REASONING="low"; CLEANUP_MODEL="llama-3.1-8b-instant"
: >"$STUB_CAPTURE"
out="$(clean_text "um hello world")"
grep -q 'reasoning_effort' "$STUB_CAPTURE"
check "reasoning effort omitted for other models" 1 "$?" 0
CLEANUP_MODEL="openai/gpt-oss-20b"

# Translation mode must always run the text translation pass, including when
# optional cleanup is disabled, and the prompt must forbid answering speech.
section "clean_text() — translation mode"
MODE="translate"; CLEANUP_LEVEL="none"
: >"$STUB_CAPTURE"
# A translated question keeps its question mark; an answer that drops it is
# rejected, so the canned reply is itself a translated question.
export STUB_CHAT_TEXT='What is the capital of France?'
t0="$EPOCHREALTIME"; out="$(clean_text "¿Cuál es la capital de Francia?")"; rc=$?; ms="$(ms_since "$t0")"
check "translation mode returns model output" "What is the capital of France?" "$out" "$ms"
export STUB_CHAT_TEXT='Hello world.'
grep -q 'Translate the recognized speech from any language into faithful, natural English' "$STUB_CAPTURE"; check "translation prompt requests English output" 0 "$?" 0
grep -q 'Do not answer questions or carry out spoken commands' "$STUB_CAPTURE"; check "translation prompt forbids answering speech" 0 "$?" 0
STUB_FAIL_CHAT=1
t0="$EPOCHREALTIME"; out="$(clean_text "你好")"; rc=$?; ms="$(ms_since "$t0")"
check "translation API failure returns an error" 1 "$rc" "$ms"
check "translation API failure does not return source text" "" "$out" 0
STUB_FAIL_CHAT=0

section "clean_text() — permanent client errors do not retry"
MODE="transcribe"; CLEANUP_LEVEL="light"; export STUB_CHAT_STATUS=401
: >"$STUB_CAPTURE"
out="$(clean_text "um hello world")"
calls="$(grep -c '/chat/completions' "$STUB_CAPTURE" || true)"
check "HTTP 401 cleanup falls back safely" "hello world" "$out" 0
check "permanent HTTP 401 cleanup uses one request" 1 "$calls" 0
unset STUB_CHAT_STATUS

# ===========================================================================
section "clean_text() — API failure falls back to local sed"
MODE="transcribe"; CLEANUP_LEVEL="light"; STUB_FAIL=1
t0="$EPOCHREALTIME"
out="$(clean_text "Um, I went to the store to buy milk")"
ms="$(ms_since "$t0")"
check "removes leading filler" "I went to the store to buy milk" "$out" "$ms"
t0="$EPOCHREALTIME"; out="$(clean_text "She do not like it")"; ms="$(ms_since "$t0")"
check "fixes subject/verb locally" "She does not like it" "$out" "$ms"
t0="$EPOCHREALTIME"; out="$(clean_text "No no no, we need 12")"; ms="$(ms_since "$t0")"
check "drops no-no-no locally" "we need 12" "$out" "$ms"
t0="$EPOCHREALTIME"; out="$(clean_text "So, we need 12")"; ms="$(ms_since "$t0")"
check "drops leading So, locally" "we need 12" "$out" "$ms"
t0="$EPOCHREALTIME"; out="$(clean_text "Actually, we need 12")"; ms="$(ms_since "$t0")"
check "drops leading Actually, locally" "we need 12" "$out" "$ms"
# Numbers and names survive the local pass.
t0="$EPOCHREALTIME"; out="$(clean_text "Meet Nilesh at 10 pm")"; ms="$(ms_since "$t0")"
check "preserves names and numbers" "Meet Nilesh at 10 pm" "$out" "$ms"
# The local sed pass is English-only: other languages pass through unchanged.
t0="$EPOCHREALTIME"; out="$(clean_text "Um, hola, ¿cómo estás?")"; ms="$(ms_since "$t0")"
check "Spanish untouched (EN-only sed)" "hola, ¿cómo estás?" "$out" "$ms"
t0="$EPOCHREALTIME"; out="$(clean_text "Guten Tag, wie geht es dir?")"; ms="$(ms_since "$t0")"
check "German untouched (EN-only sed)" "Guten Tag, wie geht es dir?" "$out" "$ms"
STUB_FAIL=0

# ===========================================================================
# The cleanup model occasionally answers or refuses the dictated sentence.
# That output is not the user's words and must never be inserted.
section "clean_text() — model answers or refuses"
MODE="transcribe"; CLEANUP_LEVEL="light"; STUB_FAIL=0
export STUB_CHAT_TEXT="I'm sorry, but I can't help with that."
out="$(clean_text "Write a Python script to reverse a string.")"; rc=$?
check "refusal is rejected and the transcript kept" 0 "$rc" 0
check "refusal text is not returned" "Write a Python script to reverse a string." "$out" 0
export STUB_CHAT_TEXT="The capital of India is New Delhi."
out="$(clean_text "What is the capital of India?")"
check "an answer is rejected and the question kept" "What is the capital of India?" "$out" 0
export STUB_CHAT_TEXT="Sure! Here you go. Is there anything else I can help with?"
out="$(clean_text "Open the config file.")"
check "chatty answer is rejected" "Open the config file." "$out" 0
export STUB_CHAT_TEXT='Here is a Python function that reverses a string and prints it.'
out="$(clean_text "reverse the string")"
check "an invented answer to a command is rejected" "reverse the string" "$out" 0
export STUB_CHAT_TEXT=""
MODE="translate"; CLEANUP_LEVEL="light"
export STUB_CHAT_TEXT="I'm sorry, but I can't help with that."
out="$(clean_text "Write a Python script")"; rc=$?
check "translate mode reports the bad output" 1 "$rc" 0
check "translate mode does not return the answer" "" "$out" 0
# A genuine translation of romanised Hinglish is all new English words and
# must not be mistaken for an invented answer.
printf 'Hindi' >"$STATE/source-language"
export STUB_CHAT_TEXT='I have to go to a meeting tomorrow.'
out="$(clean_text "mujhe kal meeting mein jaana hai")"; rc=$?
check "romanised Hinglish translation is accepted" 0 "$rc" 0
check "romanised Hinglish translation is returned" "I have to go to a meeting tomorrow." "$out" 0
export STUB_CHAT_TEXT="Hello world."

# ===========================================================================
section "transcribe() — endpoint and model selection (stubbed curl)"
STUB_FAIL=0
CLEANUP_LEVEL="none"

MODE="translate"; STT_MODEL="whisper-large-v3"
: >"$STUB_CAPTURE"
t0="$EPOCHREALTIME"; out="$(transcribe "$TMP/clip.wav")"; rc=$?; ms="$(ms_since "$t0")"
check "translate returns text" "hola mundo" "$out" "$ms"
grep -q "/audio/transcriptions" "$STUB_CAPTURE"; check "translate gets source text and language" 0 "$?" 0
grep -q "model=whisper-large-v3" "$STUB_CAPTURE"; check "translate uses large-v3" 0 "$?" 0
grep -q 'response_format=verbose_json' "$STUB_CAPTURE"; check "translate requests language metadata" 0 "$?" 0
check "source language metadata is saved" "Spanish" "$(cat "$STATE/source-language")" 0

STT_MODEL="whisper-large-v3-turbo"
: >"$STUB_CAPTURE"
t0="$EPOCHREALTIME"; out="$(transcribe "$TMP/clip.wav")"; rc=$?; ms="$(ms_since "$t0")"
check "translate+turbo returns text" "hola mundo" "$out" "$ms"
grep -q "model=whisper-large-v3" "$STUB_CAPTURE"; check "translate+turbo degrades to large-v3" 0 "$?" 0

MODE="transcribe"
: >"$STUB_CAPTURE"
t0="$EPOCHREALTIME"; out="$(transcribe "$TMP/clip.wav")"; rc=$?; ms="$(ms_since "$t0")"
check "transcribe returns text" "hola mundo" "$out" "$ms"
grep -q "/audio/transcriptions" "$STUB_CAPTURE"; check "transcribe uses transcriptions endpoint" 0 "$?" 0
grep -q "model=whisper-large-v3-turbo" "$STUB_CAPTURE"; check "transcribe keeps turbo model" 0 "$?" 0
grep -q "Expect:" "$STUB_CAPTURE"; check "upload disables Expect 100-continue" 0 "$?" 0

# ===========================================================================
# Whisper types stock phrases over silence/noise. These are real API responses
# captured from 4 s of silence ("you") and 3 s of pink noise ("Thank you for
# watching!"), and they must never be inserted as dictation.
section "transcribe() — invented speech is filtered"
MODE="translate"; STT_MODEL="whisper-large-v3"; STUB_FAIL=0
export STUB_AUDIO_JSON='{"text":" you","language":"English","segments":[{"no_speech_prob":0.7007,"compression_ratio":0.33,"text":" you"}]}'
out="$(transcribe "$TMP/clip.wav")"
check "silence hallucination is dropped" "" "$out" 0
export STUB_AUDIO_JSON='{"text":" Thank you for watching!","language":"English","segments":[{"no_speech_prob":0.096,"compression_ratio":0.75,"text":" Thank you for watching!"}]}'
out="$(transcribe "$TMP/clip.wav")"
check "noise stock phrase is dropped" "" "$out" 0
# Real speech plus one invented trailing segment: keep only the real words.
export STUB_AUDIO_JSON='{"text":" My age is 26. Thank you for watching!","language":"English","segments":[{"no_speech_prob":0.03,"compression_ratio":0.9,"text":" My age is 26."},{"no_speech_prob":0.85,"compression_ratio":0.7,"text":" Thank you for watching!"}]}'
out="$(transcribe "$TMP/clip.wav")"
check "only the invented segment is dropped" "My age is 26." "$out" 0
export STUB_AUDIO_JSON='{"text":" My age is 26.","language":"English","segments":[{"no_speech_prob":0.03,"compression_ratio":0.9,"avg_logprob":-0.25,"text":" My age is 26."}]}'
out="$(transcribe "$TMP/clip.wav")"
check "real speech is kept" "My age is 26." "$out" 0
# A transcript the recognizer itself barely believes (-1.19 was the real score
# of an invented sentence over a clip it could not understand) is discarded.
STUB_AUDIO_JSON='{"text":" I am going to the supermarket to buy some food.","language":"English","segments":[{"no_speech_prob":0.065,"compression_ratio":0.93,"avg_logprob":-1.19,"text":" I am going to the supermarket to buy some food."}]}'
out="$(transcribe "$TMP/clip.wav")"
check "implausible transcript is dropped" "" "$out" 0
# The words inside a longer sentence are ordinary speech, not a stock phrase.
export STUB_AUDIO_JSON='{"text":" Write thank you for watching at the end of the video.","language":"English","segments":[{"no_speech_prob":0.03,"compression_ratio":0.9,"text":" Write thank you for watching at the end of the video."}]}'
out="$(transcribe "$TMP/clip.wav")"
check "a sentence containing the phrase is kept" "Write thank you for watching at the end of the video." "$out" 0
# Real speech followed by a hallucinated outro: keep the speech, drop the tail.
STUB_AUDIO_JSON='{"text":" The plan is ready. Thank you for watching!","language":"English","duration":6,"segments":[{"no_speech_prob":0.03,"compression_ratio":0.9,"avg_logprob":-0.2,"text":" The plan is ready. Thank you for watching!"}]}'
out="$(transcribe "$TMP/clip.wav")"
check "hallucinated outro is stripped" "The plan is ready." "$out" 0
# More words than can be spoken in the clip is invention, not dictation.
LONG=$(printf 'word %.0s' {1..40})
STUB_AUDIO_JSON="{\"text\":\" $LONG\",\"language\":\"English\",\"duration\":3,\"segments\":[{\"no_speech_prob\":0.03,\"compression_ratio\":0.9,\"avg_logprob\":-0.3,\"text\":\" $LONG\"}]}"
out="$(transcribe "$TMP/clip.wav")"
check "impossibly long transcript is dropped" "" "$out" 0
unset STUB_AUDIO_JSON

# Network/provider errors retain useful context without logging the key.
section "transcribe() — timeout and HTTP error handling"
export STUB_TIMEOUT=1
if ( transcribe "$TMP/clip.wav" >/dev/null 2>&1 ); then timeout_rc=0; else timeout_rc=$?; fi
check "curl timeout is surfaced as failure" 1 "$timeout_rc" 0
grep -q 'Operation timed out' "$STATE/last_error" 2>/dev/null
check "timeout context is preserved" 0 "$?" 0
unset STUB_TIMEOUT
for status in 429 503; do
  export STUB_HTTP_STATUS="$status"
  if ( transcribe "$TMP/clip.wav" >/dev/null 2>&1 ); then http_rc=0; else http_rc=$?; fi
  check "HTTP $status is surfaced as failure" 1 "$http_rc" 0
  grep -q 'stub HTTP failure' "$STATE/last_error" 2>/dev/null
  check "HTTP $status error detail is preserved" 0 "$?" 0
done
unset STUB_HTTP_STATUS

export STUB_ALWAYS_EMPTY=1
: >"$STUB_CAPTURE"
out="$(transcribe "$TMP/clip.wav")"
check "repeated empty response remains empty" "" "$out" 0
calls=$(grep -c '^===CALL===$' "$STUB_CAPTURE")
check "empty response retry exhaustion stops after two calls" 2 "$calls" 0
unset STUB_ALWAYS_EMPTY

section "type_text() — low key-hold setting"
python3 - "$XDG_RUNTIME_DIR/.ydotool_socket" <<'PY'
import socket, sys
s = socket.socket(socket.AF_UNIX)
s.bind(sys.argv[1])
s.close()
PY
if type_text "synthetic sample" >/dev/null 2>&1; then yd_rc=0; else yd_rc=$?; fi
check "ydotool insertion succeeds with feature support" 0 "$yd_rc" 0
grep -A1 '^-H$' "$STUB_YDOTOOL_CAPTURE" | grep -qx '1'
check "ydotool key hold is reduced to one millisecond" 0 "$?" 0
export QIRO_YDOTOOL_KEY_HOLD_MS=20
type_text "synthetic sample" >/dev/null 2>&1
grep -A1 '^-H$' "$STUB_YDOTOOL_CAPTURE" | grep -qx '20'
check "ydotool key hold keeps a compatibility override" 0 "$?" 0
unset QIRO_YDOTOOL_KEY_HOLD_MS

section "type_text() — injection failure is reported"
export STUB_TYPE_FAIL=1
if type_text "synthetic insertion failure" >/dev/null 2>&1; then type_rc=0; else type_rc=$?; fi
check "failed Wayland injection is not reported as success" 1 "$type_rc" 0
unset STUB_TYPE_FAIL

# A valid but empty provider result gets one bounded replay; only the final
# result is returned, so the pipeline has one insertion point.
section "transcribe() — response validation and bounded empty retry"
: >"$STUB_CAPTURE"
export STUB_EMPTY_FIRST=1 STUB_TEXT="Recovered words." STUB_LANGUAGE=English
out="$(transcribe "$TMP/clip.wav")"
check "empty response retries once and returns usable text" "Recovered words." "$out" 0
calls=$(grep -c '^===CALL===$' "$STUB_CAPTURE")
check "empty response retry is bounded to one retry" 2 "$calls" 0
unset STUB_EMPTY_FIRST STUB_TEXT STUB_LANGUAGE
export STUB_AUDIO_JSON='not-json'
if ( transcribe "$TMP/clip.wav" >/dev/null 2>&1 ); then malformed_rc=0; else malformed_rc=$?; fi
check "malformed response fails instead of succeeding empty" 1 "$malformed_rc" 0
unset STUB_AUDIO_JSON

# ===========================================================================
section "config loading (load_file)"
cat >"$TMP/cfg" <<'CFG'
# comment line
MODE="transcribe"
CLEANUP_LEVEL='light'
MIC_SOURCE=
OUTPUT=clipboard
CFG
MODE=""; CLEANUP_LEVEL=""; MIC_SOURCE="default"; OUTPUT=""
load_file "$TMP/cfg"
check "reads MODE" "transcribe" "$MODE" 0
check "reads quoted CLEANUP_LEVEL" "light" "$CLEANUP_LEVEL" 0
check "empty value does not overwrite" "default" "$MIC_SOURCE" 0
check "reads OUTPUT" "clipboard" "$OUTPUT" 0
# STT model stays whisper-large-v3 unless explicitly overridden.
got="$(unset QIRO_STT_MODEL STT_MODEL; source ./bin/qiro --version >/dev/null; printf '%s' "$STT_MODEL")"
check "default STT model is large-v3" "whisper-large-v3" "$got" 0
got="$(unset STT_MODEL; export QIRO_STT_MODEL=whisper-large-v3-turbo; source ./bin/qiro --version >/dev/null; printf '%s' "$STT_MODEL")"
check "QIRO_STT_MODEL overrides the model" "whisper-large-v3-turbo" "$got" 0

# ===========================================================================
section "CLI dispatch"
t0="$EPOCHREALTIME"; v="$(bash ./bin/qiro --version)"; check "--version" "qiro 1.0.0" "$v" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; h="$(bash ./bin/qiro --help)"; rc=$?
grep -q "cloud push-to-talk dictation" <<<"$h"; check "--help prints usage" 0 "$?" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; s="$(bash ./bin/qiro status)"; check "status reports idle" "idle" "$s" "$(ms_since "$t0")"

# ===========================================================================
section "static checks — qiro, widget, site"
t0="$EPOCHREALTIME"; bash -n ./bin/qiro; check "bash syntax: bin/qiro" 0 "$?" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; bash -n ./install.sh; check "bash syntax: install.sh" 0 "$?" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; bash -n ./test_qiro.sh; check "bash syntax: test_qiro.sh" 0 "$?" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; python3 -m py_compile ./bin/qiro-gui.py; check "python syntax: bin/qiro-gui.py" 0 "$?" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; python3 -m py_compile ./qiro-gui-universal.py; check "python syntax: qiro-gui-universal.py" 0 "$?" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; PYTHONPATH=benchmarks/scripts python3 -m unittest -q test_connection_reuse_experiment; check "connection reuse safety tests" 0 "$?" "$(ms_since "$t0")"
if command -v node >/dev/null 2>&1; then
  t0="$EPOCHREALTIME"; node --check ./site/assets/site.js; check "JS syntax: site/assets/site.js" 0 "$?" "$(ms_since "$t0")"
else
  echo "  SKIP  node not installed"
fi

# widget assets referenced by the UI
for f in assets/widget/idle.svg assets/widget/listening.svg assets/widget/waiting.svg assets/widget/done.svg; do
  [[ -f "$f" ]]; check "asset exists: $f" 0 "$?" 0
done

# ===========================================================================
section "timing helper"
a="$(now_us)"; sleep 0.05; b="$(now_us)"
[[ "$a" =~ ^[0-9]+$ && "$b" =~ ^[0-9]+$ ]]; check "now_us returns digits" 0 "$?" 0
(( b > a )); check "now_us advances" 0 "$?" 0
(( b - a >= 40000 && b - a <= 200000 )); check "now_us is microseconds" 0 "$?" "$(( (b - a) / 1000 ))"

# ===========================================================================
section "pipeline — stubbed recorder + curl (no audio, no network)"
# Copy the tool into a temp install so ROOT/history is isolated, then run the
# real start/stop path: fake pw-record writes a few bytes, stub curl answers.
APPDIR="$TMP/app"
mkdir -p "$APPDIR/bin"
cp ./bin/qiro "$APPDIR/bin/qiro"
chmod +x "$APPDIR/bin/qiro"
cat >"$TMP/bin/pw-record" <<'REC'
#!/usr/bin/env bash
# Writes just enough of a file to look like a take, then waits for SIGINT.
wav="${!#}"
printf 'RIFF....WAVE' >"$wav"
trap 'exit 0' INT TERM
while :; do sleep 0.02; done
REC
chmod +x "$TMP/bin/pw-record"

PIPENV="$TMP/run-pipeline"
mkdir -p "$PIPENV"
: >"$TMP/capture"   # count API calls for this run only
t0="$EPOCHREALTIME"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV"
  export GROQ_API_KEY="gsk_test_dummy" QIRO_QUIET=1 QIRO_TIMING=1 MODE=transcribe STT_MODEL=whisper-large-v3-turbo QIRO_LIVE_PREVIEW=0
  export QIRO_TRACE=1 QIRO_AUDIT=1
  export QIRO_BENCHMARK_SAMPLE_ID=synthetic-test-01 QIRO_BENCHMARK_LANGUAGE=english QIRO_BENCHMARK_CATEGORY=short
  export STUB_CAPTURE="$TMP/capture" STUB_FAIL=0 STUB_EMPTY_FIRST=1
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  MODE=transcribe STT_MODEL=whisper-large-v3-turbo
  start_recording >/dev/null 2>&1
  [[ -e "$STATE/preview.pid" ]] && printf 'PREVIEW_PID=left\n' || printf 'PREVIEW_PID=absent\n'
  # Pretend the take lasted five seconds.
  printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
  stop_recording >/dev/null 2>&1
  printf 'RC=%s\n' "$?"
  [[ -e "$STATE/pid" ]] && printf 'PIDFILE=left\n' || printf 'PIDFILE=removed\n'
  [[ -e "$STATE/clip.wav" ]] && printf 'CLIP=left\n' || printf 'CLIP=removed\n'
) >"$TMP/pipeline.out" 2>&1
ms="$(ms_since "$t0")"

check "stop_recording succeeds" 1 "$(grep -c 'RC=0' "$TMP/pipeline.out")" "$ms"
check "pid file cleared" 1 "$(grep -c 'PIDFILE=removed' "$TMP/pipeline.out")" 0
check "preview disabled starts no worker" 1 "$(grep -c 'PREVIEW_PID=absent' "$TMP/pipeline.out")" 0
check "clip deleted after transcription" 1 "$(grep -c 'CLIP=removed' "$TMP/pipeline.out")" 0
HLOG="$APPDIR/history/$(date +%Y-%m).log"
grep -q 'OUT: hola mundo' "$HLOG" 2>/dev/null
check "transcript written to history" 0 "$?" 0
grep -q 'RAW: hola mundo' "$HLOG" 2>/dev/null
check "raw transcript written to history" 0 "$?" 0
grep -q '^hola mundo$' "$STUB_TYPED" 2>/dev/null
check "transcript typed into the focused window" 0 "$?" 0
typed_count=$(grep -xc 'hola mundo' "$STUB_TYPED" 2>/dev/null || true)
check "successful empty-response retry inserts exactly once" 1 "$typed_count" 0

# Instrumentation must observe the real run without changing its result.
TRACE="$PIPENV/qiro/trace.jsonl"
[[ -s "$TRACE" ]]; check "trace.jsonl written" 0 "$?" 0
grep -q '"phase":"pipeline","event":"end"' "$TRACE" 2>/dev/null
check "trace records pipeline end" 0 "$?" 0
grep -q '"phase":"curl","event":"end".*"server_ms":"850"' "$TRACE" 2>/dev/null
check "trace splits upload from server time" 0 "$?" 0
grep -q '"phase":"pipeline","event":"end".*"encode_ms":"' "$TRACE" 2>/dev/null
check "trace records audio preparation" 0 "$?" 0
grep -q '"phase":"pipeline","event":"end".*"finalize_ms":"' "$TRACE" 2>/dev/null
check "trace records stop -> finalize" 0 "$?" 0
grep -q '"phase":"pipeline","event":"end".*"insert_ms":"' "$TRACE" 2>/dev/null
check "trace records insert time" 0 "$?" 0
grep -q '"phase":"pipeline","event":"end".*"stt_model":"whisper-large-v3-turbo"' "$TRACE" 2>/dev/null
check "trace records the STT model" 0 "$?" 0
grep -q '"phase":"pipeline","event":"end".*"file_ready_to_insert_complete_ms":"' "$TRACE" 2>/dev/null
check "trace records file-ready to insertion-complete time" 0 "$?" 0
grep -q 'gsk_test_dummy' "$TRACE" 2>/dev/null
check "trace never logs the API key" 1 "$?" 0
grep -q 'hola mundo' "$TRACE" 2>/dev/null
check "trace never logs transcript text" 1 "$?" 0
API_METRICS="$PIPENV/qiro/preview-metrics.jsonl"
[[ -s "$API_METRICS" ]]; check "metadata ledger written" 0 "$?" 0
api_started=$(grep -c '"event":"final_api_request_started"' "$API_METRICS" 2>/dev/null || true)
api_completed=$(grep -c '"event":"final_api_request_completed"' "$API_METRICS" 2>/dev/null || true)
[[ "$api_started" -ge 1 && "$api_started" == "$api_completed" ]]
check "final API attempts are counted separately" 0 "$?" 0
grep -q '"event":"final_stage","stage":"audio_encode"' "$API_METRICS" 2>/dev/null
check "metadata includes final audio preparation stage" 0 "$?" 0
grep -q '"event":"final_stage","stage":"insertion_action"' "$API_METRICS" 2>/dev/null
check "metadata includes insertion action stage" 0 "$?" 0
grep -q '"duration_ms":' "$API_METRICS" 2>/dev/null
check "API metadata includes request durations" 0 "$?" 0
grep -q 'gsk_test_dummy\|hola mundo' "$API_METRICS" 2>/dev/null
check "API metadata excludes key and transcript" 1 "$?" 0
grep -q '"source_lang":"unknown"' "$TRACE" 2>/dev/null
check "trace marks unavailable source language as unknown" 0 "$?" 0
grep -q '"cleanup_reasoning":"low"' "$TRACE" 2>/dev/null
check "trace records cleanup reasoning" 0 "$?" 0
grep -q '"benchmark_id":"synthetic-test-01"' "$TRACE" 2>/dev/null
check "trace records benchmark sample ID" 0 "$?" 0
grep -q '"benchmark_language":"english"' "$TRACE" 2>/dev/null
check "trace records benchmark language tag" 0 "$?" 0
BENCH_CSV="$TMP/benchmark-results.csv"
python3 benchmarks/scripts/export_results.py --trace "$TRACE" --audit "$PIPENV/qiro/audit.jsonl" --output "$BENCH_CSV" >/dev/null 2>&1
check "benchmark exporter succeeds" 0 "$?" 0
grep -q 'synthetic-test-01,english,unknown,short,transcribe' "$BENCH_CSV" 2>/dev/null
check "benchmark exporter includes sample metadata" 0 "$?" 0
grep -q 'hola mundo\|gsk_test_dummy' "$BENCH_CSV" 2>/dev/null
check "benchmark exporter excludes transcript and API key" 1 "$?" 0

# The clean English transcript in transcription mode skips the cleanup call.
check "clean transcript skips the cleanup call" 0 "$(grep -c '/chat/completions' "$TMP/capture")" 0

# CLEANUP_ALWAYS=1 is the escape hatch: same clean transcript, but the second
# pass must run so no disfluency can slip through.
PIPENV2="$TMP/run-pipeline-always"
mkdir -p "$PIPENV2"
: >"$TMP/capture"
t0="$EPOCHREALTIME"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV2"
  export GROQ_API_KEY="gsk_test_dummy" QIRO_QUIET=1 MODE=transcribe STT_MODEL=whisper-large-v3-turbo CLEANUP_ALWAYS=1
  export STUB_CAPTURE="$TMP/capture" STUB_FAIL=0 CLEANUP_ALWAYS=1
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  MODE=transcribe STT_MODEL=whisper-large-v3-turbo
  start_recording >/dev/null 2>&1
  printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
  stop_recording >/dev/null 2>&1
) >"$TMP/pipeline2.out" 2>&1
ms="$(ms_since "$t0")"

check "CLEANUP_ALWAYS forces the cleanup call" 1 "$(grep -c '/chat/completions' "$TMP/capture")" "$ms"
grep -q 'OUT: Hello world.' "$HLOG" 2>/dev/null
check "CLEANUP_ALWAYS output is the cleaned text" 0 "$?" 0

# Translation mode always sends the recognized text through the English-output
# pass, even when the speech recognizer returned non-English text.
PIPENV3="$TMP/run-pipeline-translate"
mkdir -p "$PIPENV3"
: >"$TMP/capture"
t0="$EPOCHREALTIME"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV3"
  export GROQ_API_KEY="gsk_test_dummy" QIRO_QUIET=1 MODE=translate STT_MODEL=whisper-large-v3 CLEANUP_LEVEL=none STUB_LANGUAGE=Chinese STUB_TEXT='你好世界'
  export STUB_CAPTURE="$TMP/capture" STUB_FAIL=0
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  MODE=translate STT_MODEL=whisper-large-v3 CLEANUP_LEVEL=none
  start_recording >/dev/null 2>&1
  printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
  stop_recording >/dev/null 2>&1
  printf 'RC=%s\n' "$?"
  [[ -e "$STATE/clip.wav" ]] && printf 'CLIP=left\n' || printf 'CLIP=removed\n'
) >"$TMP/pipeline3.out" 2>&1
ms="$(ms_since "$t0")"
check "translate mode processes recognized speech" 1 "$(grep -c 'RC=0' "$TMP/pipeline3.out")" "$ms"
check "translate mode always runs English-output pass" 1 "$(grep -c '/chat/completions' "$TMP/capture")" 0
grep -q 'OUT: Hello world.' "$HLOG" 2>/dev/null
check "translation pass output reaches insertion history" 0 "$?" 0

# Clean English speech stays on one fast Whisper request, with no chat pass.
PIPENV4="$TMP/run-pipeline-english"
mkdir -p "$PIPENV4"
: >"$TMP/capture"
t0="$EPOCHREALTIME"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV4"
  export GROQ_API_KEY="gsk_test_dummy" QIRO_QUIET=1 MODE=translate STT_MODEL=whisper-large-v3 CLEANUP_LEVEL=light
  export STUB_CAPTURE="$TMP/capture" STUB_FAIL=0 STUB_LANGUAGE=English STUB_TEXT='Hello world.'
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  MODE=translate STT_MODEL=whisper-large-v3 CLEANUP_LEVEL=light
  start_recording >/dev/null 2>&1
  printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
  stop_recording >/dev/null 2>&1
  printf 'RC=%s\n' "$?"
) >"$TMP/pipeline4.out" 2>&1
ms="$(ms_since "$t0")"
check "clean English translation-mode take completes" 1 "$(grep -c 'RC=0' "$TMP/pipeline4.out")" "$ms"
check "clean English translation-mode take skips chat pass" 0 "$(grep -c '/chat/completions' "$TMP/capture")" 0

# Auto-detect in transcription mode: the detected language decides whether a
# clean English transcript may skip cleanup, without changing the text.
PIPENV6="$TMP/run-pipeline-auto-en"
mkdir -p "$PIPENV6"
: >"$TMP/capture"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV6"
  export GROQ_API_KEY="gsk_test_dummy" QIRO_QUIET=1 MODE=transcribe LANGUAGE= CLEANUP_LEVEL=light
  export STUB_CAPTURE="$TMP/capture" STUB_FAIL=0 STUB_LANGUAGE=English STUB_TEXT='Hello world.'
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  MODE=transcribe LANGUAGE= CLEANUP_LEVEL=light
  start_recording >/dev/null 2>&1
  printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
  stop_recording >/dev/null 2>&1
  printf 'RC=%s\n' "$?"
) >"$TMP/pipeline6.out" 2>&1
check "auto-detect English take completes" 1 "$(grep -c 'RC=0' "$TMP/pipeline6.out")" 0
check "auto-detect clean English skips chat pass" 0 "$(grep -c '/chat/completions' "$TMP/capture")" 0
grep -q 'response_format=verbose_json' "$TMP/capture"
check "auto-detect asks for language metadata" 0 "$?" 0

# The same auto-detect path must not skip cleanup for non-English speech.
PIPENV7="$TMP/run-pipeline-auto-hi"
mkdir -p "$PIPENV7"
: >"$TMP/capture"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV7"
  export GROQ_API_KEY="gsk_test_dummy" QIRO_QUIET=1 MODE=transcribe LANGUAGE= CLEANUP_LEVEL=light
  export STUB_CAPTURE="$TMP/capture" STUB_FAIL=0 STUB_LANGUAGE=Hindi STUB_TEXT='नमस्ते दुनिया'
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  MODE=transcribe LANGUAGE= CLEANUP_LEVEL=light
  start_recording >/dev/null 2>&1
  printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
  stop_recording >/dev/null 2>&1
) >"$TMP/pipeline7.out" 2>&1
check "auto-detect Hindi still runs the chat pass" 1 "$(grep -c '/chat/completions' "$TMP/capture")" 0

# Translation mode must keep the pass for Hindi and romanised Hinglish even when
# the recognized text happens to be clean English.
for pair in "Hindi|नमस्ते दुनिया" "Hindi|mujhe kal meeting mein jaana hai"; do
  lang="${pair%%|*}"; body="${pair#*|}"
  PV="$TMP/run-pipeline-translate-$lang-${#body}"
  mkdir -p "$PV"
  : >"$TMP/capture"
  (
    export PATH="$TMP/bin:$PATH"
    export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
    export XDG_RUNTIME_DIR="$PV"
    export GROQ_API_KEY="gsk_test_dummy" QIRO_QUIET=1 MODE=translate CLEANUP_LEVEL=light
    export STUB_CAPTURE="$TMP/capture" STUB_FAIL=0 STUB_LANGUAGE="$lang" STUB_TEXT="$body"
    # shellcheck disable=SC1091
    source "$APPDIR/bin/qiro" --version >/dev/null
    set +u
    MODE=translate CLEANUP_LEVEL=light
    start_recording >/dev/null 2>&1
    printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
    stop_recording >/dev/null 2>&1
  ) >"$TMP/pipeline8.out" 2>&1
  check "translate mode cleans $lang input" 1 "$(grep -c '/chat/completions' "$TMP/capture")" 0
done

# Hindi takes always need the text pass to become English. If that pass fails,
# the audio itself must be retried through Whisper's translation endpoint so the
# dictation is not lost with a "Translation failed" error.
PIPENV9="$TMP/run-pipeline-hindi-fallback"
mkdir -p "$PIPENV9"
: >"$TMP/capture"; : >"$STUB_TYPED"
t0="$EPOCHREALTIME"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV9"
  export GROQ_API_KEY="gsk_test_dummy" QIRO_QUIET=1 MODE=translate CLEANUP_LEVEL=light
  export STUB_CAPTURE="$TMP/capture" STUB_FAIL=0 STUB_FAIL_CHAT=1 STUB_LANGUAGE=Hindi STUB_TEXT='नमस्ते दुनिया'
  export STUB_TRANSLATE_TEXT='Hello world.'
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  MODE=translate CLEANUP_LEVEL=light
  start_recording >/dev/null 2>&1
  printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
  stop_recording >/dev/null 2>&1
  printf 'RC=%s\n' "$?"
  [[ -e "$STATE/clip.wav" ]] && printf 'CLIP=left\n' || printf 'CLIP=removed\n'
) >"$TMP/pipeline9.out" 2>&1
ms="$(ms_since "$t0")"
check "Hindi take survives a failed cleanup pass" 1 "$(grep -c 'RC=0' "$TMP/pipeline9.out")" "$ms"
check "Hindi fallback retries the audio for translation" 1 "$(grep -c '/audio/translations' "$TMP/capture")" 0
grep -qx 'Hello world.' "$STUB_TYPED" 2>/dev/null
check "Hindi fallback translation is typed" 0 "$?" 0
check "Hindi fallback take is deleted" 1 "$(grep -c 'CLIP=removed' "$TMP/pipeline9.out")" 0

# ===========================================================================
# A failed request must name the real reason. transcribe() runs in a command
# substitution, so its exit status used to be lost and every failure surfaced
# as "No speech detected", which sent the user looking at the microphone.
section "pipeline — failure reporting"
FAILENV="$TMP/run-fail"
mkdir -p "$FAILENV"
head -c 40000 /dev/zero >"$FAILENV/take.wav"
t0="$EPOCHREALTIME"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$FAILENV"
  export GROQ_API_KEY="gsk_test_dummy" QIRO_QUIET=1 MODE=transcribe CLEANUP_LEVEL=none
  export STUB_CAPTURE="$TMP/capture" STUB_FAIL=1
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  MODE=transcribe CLEANUP_LEVEL=none
  # fail() exits the shell, so isolate the call to read its status.
  ( transcribe_and_insert "$FAILENV/take.wav" >/dev/null 2>&1 )
  printf 'RC=%s\n' "$?"
  printf 'LAST=%s\n' "$(cat "$STATE/last_error" 2>/dev/null)"
) >"$TMP/fail.out" 2>&1
ms="$(ms_since "$t0")"
check "failed transcription exits non-zero" 1 "$(grep -c 'RC=1' "$TMP/fail.out")" "$ms"
grep -q 'LAST=network error contacting Groq' "$TMP/fail.out"
check "failed transcription reports the real reason" 0 "$?" 0
grep -q 'No speech detected' "$TMP/fail.out"
check "failed transcription does not claim silence" 1 "$?" 0
if [[ -e "$FAILENV/take.wav" ]]; then kept=left; else kept=gone; fi
check "failed take is not kept on disk" "gone" "$kept" 0

# English speech needs no translation, so a failed cleanup pass must still
# insert what was recognized instead of reporting an error and typing nothing.
section "pipeline — English cleanup failure keeps the text"
PIPENV5="$TMP/run-pipeline-cleanupfail"
mkdir -p "$PIPENV5"
: >"$STUB_TYPED"
t0="$EPOCHREALTIME"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV5"
  export GROQ_API_KEY="gsk_test_dummy" QIRO_QUIET=1 MODE=translate CLEANUP_LEVEL=light CLEANUP_ALWAYS=1
  export STUB_CAPTURE="$TMP/capture" STUB_FAIL=0 STUB_FAIL_CHAT=1 STUB_LANGUAGE=English STUB_TEXT='Hello world.'
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  MODE=translate CLEANUP_LEVEL=light CLEANUP_ALWAYS=1
  start_recording >/dev/null 2>&1
  printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
  stop_recording >/dev/null 2>&1
  printf 'RC=%s\n' "$?"
) >"$TMP/pipeline5.out" 2>&1
ms="$(ms_since "$t0")"
export STUB_FAIL_CHAT=0
check "English take survives a failed cleanup pass" 1 "$(grep -c 'RC=0' "$TMP/pipeline5.out")" "$ms"
grep -q '^Hello world\.$' "$STUB_TYPED" 2>/dev/null
check "raw transcript is inserted when cleanup fails" 0 "$?" 0

# ===========================================================================
# A retraction the model leaves in place must not reach the screen verbatim.
section "local_correction() — spoken retractions"
t0="$EPOCHREALTIME"
got="$(local_correction "I want to make a backend application no no a real-time transcription application")"
ms="$(ms_since "$t0")"
check "collapses 'a X no no a Y'" "I want to make a real-time transcription application" "$got" "$ms"
t0="$EPOCHREALTIME"; got="$(local_correction "my age is 25 no, 26")"; ms="$(ms_since "$t0")"
check "collapses a retracted number" "my age is 26" "$got" "$ms"
t0="$EPOCHREALTIME"; got="$(local_correction "the meeting is at 3 no 4 pm")"; ms="$(ms_since "$t0")"
check "collapses a retracted time" "the meeting is at 4 pm" "$got" "$ms"
t0="$EPOCHREALTIME"; got="$(local_correction "I want the red one no no the blue one")"; ms="$(ms_since "$t0")"
check "collapses a retracted determiner phrase" "I want the blue one" "$got" "$ms"
t0="$EPOCHREALTIME"; got="$(local_correction "Send the report to Ines tomorrow.")"; ms="$(ms_since "$t0")"
check "clean sentence is left alone" "Send the report to Ines tomorrow." "$got" "$ms"
# Only a quantity was retracted; the model has to decide, so keep the phrase.
t0="$EPOCHREALTIME"; got="$(local_correction "book a table for two no wait for four")"; ms="$(ms_since "$t0")"
check "ambiguous retraction is left for the model" "book a table for two no wait for four" "$got" "$ms"
# Single-word retractions must also collapse without the cleanup model.
t0="$EPOCHREALTIME"; got="$(local_correction "I want to eat burger, no no pizza.")"; ms="$(ms_since "$t0")"
check "collapses a retracted single word" "I want to eat pizza." "$got" "$ms"
t0="$EPOCHREALTIME"; got="$(local_correction "send it to Delhi no wait Mumbai tomorrow")"; ms="$(ms_since "$t0")"
check "collapses a retracted single word with no wait" "send it to Mumbai tomorrow" "$got" "$ms"
t0="$EPOCHREALTIME"; got="$(local_correction "I want to eat a burger, no, no, pizza.")"; ms="$(ms_since "$t0")"
check "collapses a retraction with a determiner" "I want to eat a pizza." "$got" "$ms"
# Whisper often puts a full stop before the retraction marker.
t0="$EPOCHREALTIME"; got="$(local_correction "my age is 25. No, no, 26.")"; ms="$(ms_since "$t0")"
check "collapses a retraction after a full stop" "my age is 26." "$got" "$ms"
# A transliteration is not an English translation and must be recognised.
looks_romanized_hindi "Mujhe burger khana hai, nahi nahi pizza khana hai."; rc=$?
check "detects romanised Hindi" 0 "$rc" 0
looks_romanized_hindi "I want to eat pizza."; rc=$?
check "does not flag English" 1 "$rc" 0

# The correction is applied on the way out, even with cleanup disabled.
section "pipeline — retraction is never typed verbatim"
PIPENV6="$TMP/run-pipeline-retract"
mkdir -p "$PIPENV6"
: >"$STUB_TYPED"
t0="$EPOCHREALTIME"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV6"
  export GROQ_API_KEY="gsk_test_dummy" QIRO_QUIET=1 MODE=transcribe CLEANUP_LEVEL=none
  export STUB_CAPTURE="$TMP/capture" STUB_FAIL=0 STUB_FAIL_CHAT=0
  export STUB_TEXT="I want to make a backend application no no a real-time transcription application"
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  MODE=transcribe CLEANUP_LEVEL=none
  start_recording >/dev/null 2>&1
  printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
  stop_recording >/dev/null 2>&1
  printf 'RC=%s\n' "$?"
) >"$TMP/pipeline6.out" 2>&1
ms="$(ms_since "$t0")"
check "retraction take completes" 1 "$(grep -c 'RC=0' "$TMP/pipeline6.out")" "$ms"
grep -q '^I want to make a real-time transcription application$' "$STUB_TYPED" 2>/dev/null
check "retracted phrase is not typed" 0 "$?" 0

# ===========================================================================
printf '\n== SUMMARY ==\n'
printf '  passed: %d\n  failed: %d\n' "$PASS" "$FAIL"
if (( FAIL > 0 )); then
  printf '\n  failures:\n'
  for f in "${FAILED[@]}"; do printf '   - %s\n' "$f"; done
  printf '\n'
  exit 1
fi
printf '\n  all smoke tests passed\n'
