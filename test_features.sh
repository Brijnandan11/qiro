#!/usr/bin/env bash
# qiro smoke tests: exercises the real functions from bin/qiro with stubbed
# Gemini Live transcription, stubbed Groq cleanup, and stubbed insertion
# (no audio, no network, no real API key).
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

REAL_PYTHON="$(command -v python3)"
export REAL_PYTHON

# ---- stubs -----------------------------------------------------------------
mkdir -p "$TMP/bin"

# python3 wrapper: intercepts qiro_preview.py --transcribe and returns a canned
# transcript; every other call goes to the real interpreter.
cat >"$TMP/bin/python3" <<'PYSTUB'
#!/usr/bin/env bash
if [[ "${1:-}" == *qiro_preview.py ]]; then
  args=" $* "
  if [[ "$args" == *" --transcribe "* ]]; then
    {
      printf 'ARGS=%s\n' "$*"
      printf 'MODEL=%s\n' "${QIRO_GEMINI_MODEL:-}"
      printf 'KEY=%s\n' "${GEMINI_API_KEY:-}"
    } >>"${STUB_TRANSCRIBE_CAPTURE:-/dev/null}"
    if [[ "${STUB_TRANSCRIBE_FAIL:-0}" == "1" ]]; then
      printf '%s\n' "${STUB_TRANSCRIBE_ERROR:-Gemini Live transcription failed: stub}" >&2
      exit "${STUB_TRANSCRIBE_RC:-1}"
    fi
    printf '%s' "${STUB_TRANSCRIBE_TEXT:-hola mundo}"
    exit 0
  fi
fi
exec "$REAL_PYTHON" "$@"
PYSTUB
chmod +x "$TMP/bin/python3"

# curl stub for optional Groq cleanup.
cat >"$TMP/bin/curl" <<'STUB'
#!/usr/bin/env bash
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
REST="0.001 0.010 0.030 0.035 0.050 0.900 0.920 12345"
case "$url" in
  */chat/completions)
    if [[ "${STUB_FAIL_CHAT:-0}" == "1" ]]; then
      echo "curl: (7) Failed to connect" >&2
      exit 7
    fi
    status="${STUB_CHAT_STATUS:-200}"
    if [[ "$status" != "200" ]]; then
      printf '{"error":{"message":"stub chat failure"}}\n%s %s\n' "$status" "$REST"
    else
      printf '{"choices":[{"message":{"content":"%s"}}]}\n200 %s\n' "${STUB_CHAT_TEXT:-Hello world.}" "$REST"
    fi ;;
  *)
    printf '{}\n200 %s\n' "$REST" ;;
esac
STUB
chmod +x "$TMP/bin/curl"

# Text-injection stubs: the pipeline must really reach the focused window.
cat >"$TMP/bin/wtype" <<'WSTUB'
#!/usr/bin/env bash
[[ "${STUB_TYPE_FAIL:-0}" == "1" ]] && exit 1
[[ "${1:-}" == -- ]] && shift
printf '%s\n' "$*" >>"$STUB_TYPED"
WSTUB
chmod +x "$TMP/bin/wtype"
cat >"$TMP/bin/wl-copy" <<'CSTUB'
#!/usr/bin/env bash
if [[ "${STUB_WL_COPY_OK:-0}" == "1" ]]; then
  cat >"${STUB_CLIPBOARD_OUT:-/dev/null}"
  exit 0
fi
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
export STUB_FAIL=0 STUB_FAIL_CHAT=0

# ---- load the real implementation -----------------------------------------
export QIRO_ENV="$TMP/no-env"
export QIRO_CONFIG="$TMP/no-config"
export XDG_RUNTIME_DIR="$TMP/run"
mkdir -p "$XDG_RUNTIME_DIR"
export GROQ_API_KEY="gsk_test_dummy"
export GEMINI_API_KEY="AIza_test_dummy"

# Sourcing runs the CLI dispatcher; "--version" exits without recording.
# shellcheck disable=SC1091
source "./bin/qiro" --version >/dev/null
set +u

now_ms() { printf '%s' "${EPOCHREALTIME/./}"; }
ms_since() {
  local a="${1/./}" b; b="$(now_ms)"
  printf '%d' $(( (10#$b - 10#$a) / 1000 ))
}

check() {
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
section "static checks — Gemini Live only, no turbo, no translation"
for f in bin/qiro bin/qiro_preview.py bin/qiro-gui.py etc/config.example; do
  grep -Eiq 'whisper|turbo|audio/translations|MODE=translate|translate_audio' "$f"
  check "no old Whisper/turbo/translation in $f" 1 "$?" 0
done
grep -q 'models/gemini-3.5-transcribe-live' bin/qiro
check "default transcription model is Gemini Live" 0 "$?" 0
grep -q '"responseModalities": \["TEXT"\]' bin/qiro_preview.py
check "Gemini setup requests TEXT only (no speech out)" 0 "$?" 0
grep -q 'audioStreamEnd' bin/qiro_preview.py
check "live worker ends the audio stream on stop" 0 "$?" 0
grep -q 'preview-final-' bin/qiro_preview.py && grep -q 'preview-final-' bin/qiro
check "final pipeline reuses live preview transcript" 0 "$?" 0
grep -q '^unset LD_PRELOAD' bin/qiro && grep -q 'LD_PRELOAD' bin/qiro-gui.py
check "gtk layer-shell preload never leaks into qiro children" 0 "$?" 0

# ===========================================================================
section "needs_cleanup() — English"
t0="$EPOCHREALTIME"; needs_cleanup "Hello, how are you today?"; rc=$?; check "clean sentence" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "I will send the revised draft this afternoon."; rc=$?; check "clean English sentence" 1 "$rc" "$(ms_since "$t0")"
for filler in um uh erm hmm ah; do
  t0="$EPOCHREALTIME"; needs_cleanup "I was $filler thinking about it"; rc=$?
  check "filler: $filler" 0 "$rc" "$(ms_since "$t0")"
done
t0="$EPOCHREALTIME"; needs_cleanup "It was, you know, fine"; rc=$?; check "filler: you know" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "the the cat sat"; rc=$?; check "stuttered word" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "a rough idea. This is a rough idea"; rc=$?; check "repeated phrase" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "I am not a human being. Actually, I am a ghost."; rc=$?; check "spoken correction" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "She do not like to play football."; rc=$?; check "subject/verb agreement" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "We need 10 persons. No no no, we need 12 persons."; rc=$?; check "no-no-no correction" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "I need 10 copies, no, 12 copies."; rc=$?; check "number self-correction" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "the, the cat sat"; rc=$?; check "stutter split by a comma" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "wait... let me think"; rc=$?; check "hesitation ellipsis" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "so i think we should go"; rc=$?; check "bare lowercase i (unpunctuated)" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "Basically it works fine"; rc=$?; check "filler: basically" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "okay so the plan is simple"; rc=$?; check "filler: okay so" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup ""; rc=$?; check "empty transcript is not sent to cleanup" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "mujhe kal meeting mein jaana hai"; rc=$?; check "clean Hinglish skips cleanup for speed" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "mujhe kal meeting mein jaana hai matlab parso"; rc=$?; check "Hinglish filler triggers cleanup" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "mujhe kal jaana hai nahi nahi parso"; rc=$?; check "Hinglish self-correction triggers cleanup" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "उम मुझे कुछ काम नहीं आता"; rc=$?; check "Hindi filler triggers cleanup" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "मुझे कुछ नहीं आता नहीं नहीं मुझे सब आता है"; rc=$?; check "Hindi self-correction triggers cleanup" 0 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "Send the report to Ines tomorrow."; rc=$?; check "name with capital I still skips" 1 "$rc" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; needs_cleanup "Let me send it to you now."; rc=$?; check "'let me' is not a filler" 1 "$rc" "$(ms_since "$t0")"

section "needs_cleanup() — other languages (English-only detector)"
for pair in "Spanish|Hola, ¿cómo estás hoy? Todo bien." "German|Guten Tag, wie geht es dir heute?" "French|Bonjour, comment allez-vous aujourd'hui ?" "Japanese|こんにちは、今日は元気ですか。" "Hindi|नमस्ते, आज आप कैसे हैं?" "Arabic|مرحبا كيف حالك اليوم؟"; do
  name="${pair%%|*}"; text="${pair#*|}"
  t0="$EPOCHREALTIME"; needs_cleanup "$text"; rc=$?
  check "$name clean (no false trigger)" 1 "$rc" "$(ms_since "$t0")"
done

# ===========================================================================
section "clean_text() — passthrough and API success"
CLEANUP_LEVEL="none"
: >"$STUB_CAPTURE"
out="$(clean_text "Um, the the raw text")"; rc=$?
check "CLEANUP_LEVEL=none returns raw text" "Um, the the raw text" "$out" 0
check "CLEANUP_LEVEL=none makes no API call" "" "$(cat "$STUB_CAPTURE")" 0

CLEANUP_LEVEL="light"; CLEANUP_MODEL="openai/gpt-oss-20b"
: >"$STUB_CAPTURE"
out="$(clean_text "um hello world")"
check "parses model output" "Hello world." "$out" 0
grep -q "$API_BASE/chat/completions" "$STUB_CAPTURE"; check "posts to chat/completions" 0 "$?" 0
grep -q 'Never translate' "$STUB_CAPTURE"; check "cleanup prompt keeps spoken language" 0 "$?" 0
grep -q 'Roman Hinglish as Roman Hinglish' "$STUB_CAPTURE"; check "cleanup prompt protects Hinglish/Hindi" 0 "$?" 0
grep -q '"reasoning_effort": *"low"' "$STUB_CAPTURE"; check "default cleanup reasoning effort is low" 0 "$?" 0
CLEANUP_REASONING="medium"
: >"$STUB_CAPTURE"
out="$(clean_text "um hello world")"
grep -q '"reasoning_effort": *"medium"' "$STUB_CAPTURE"; check "CLEANUP_REASONING=medium is honoured" 0 "$?" 0
CLEANUP_REASONING="low"; CLEANUP_MODEL="llama-3.1-8b-instant"
: >"$STUB_CAPTURE"
out="$(clean_text "um hello world")"
grep -q 'reasoning_effort' "$STUB_CAPTURE"; check "reasoning effort omitted for other models" 1 "$?" 0
CLEANUP_MODEL="openai/gpt-oss-20b"

section "clean_text() — no cleanup key skips API"
: >"$STUB_CAPTURE"
out="$(unset GROQ_API_KEY; clean_text "um raw words here")"
check "missing Groq key returns raw text" "um raw words here" "$out" 0
check "missing Groq key makes no API call" "" "$(cat "$STUB_CAPTURE")" 0

section "clean_text() — permanent client errors do not retry"
export STUB_CHAT_STATUS=401
: >"$STUB_CAPTURE"
out="$(clean_text "um hello world")"
calls="$(grep -c '/chat/completions' "$STUB_CAPTURE" || true)"
check "HTTP 401 cleanup falls back safely" "hello world" "$out" 0
check "permanent HTTP 401 cleanup uses one request" 1 "$calls" 0
unset STUB_CHAT_STATUS

section "clean_text() — API failure falls back to local sed"
STUB_FAIL=1
out="$(clean_text "Um, I went to the store to buy milk")"
check "removes leading filler" "I went to the store to buy milk" "$out" 0
out="$(clean_text "She do not like it")"
check "fixes subject/verb locally" "She does not like it" "$out" 0
out="$(clean_text "No no no, we need 12")"
check "drops no-no-no locally" "we need 12" "$out" 0
out="$(clean_text "Actually, we need 12")"
check "drops leading Actually, locally" "we need 12" "$out" 0
STUB_FAIL=0

section "clean_text() — model answers, refuses, or translates are rejected"
export STUB_CHAT_TEXT="I'm sorry, but I can't help with that."
out="$(clean_text "Write a Python script to reverse a string.")"
check "refusal is rejected and the transcript kept" "Write a Python script to reverse a string." "$out" 0
export STUB_CHAT_TEXT="The capital of India is New Delhi."
out="$(clean_text "What is the capital of India?")"
check "an answer is rejected and the question kept" "What is the capital of India?" "$out" 0
export STUB_CHAT_TEXT="Sure! Here you go. Is there anything else I can help with?"
out="$(clean_text "Open the config file.")"
check "chatty answer is rejected" "Open the config file." "$out" 0
export STUB_CHAT_TEXT="Here is a Python function that reverses a string and prints it."
out="$(clean_text "reverse the string")"
check "an invented answer to a command is rejected" "reverse the string" "$out" 0
# A non-English transcript must never be replaced by an English translation.
export STUB_CHAT_TEXT="Hello world."
out="$(clean_text "नमस्ते दुनिया")"
check "English translation of Hindi is rejected" "नमस्ते दुनिया" "$out" 0
export STUB_CHAT_TEXT="I have to go to a meeting tomorrow."
out="$(clean_text "mujhe kal meeting mein jaana hai")"
check "English translation of Hinglish is rejected" "mujhe kal meeting mein jaana hai" "$out" 0
export STUB_CHAT_TEXT="Hello world."
for pair in "Spanish|Hola, ¿cómo estás hoy? Todo bien." "German|Guten Tag, wie geht es dir heute?" "French|Bonjour, comment allez-vous aujourd'hui ?" "Japanese|こんにちは、今日は元気ですか。" "Arabic|مرحبا كيف حالك اليوم؟"; do
  name="${pair%%|*}"; text="${pair#*|}"
  export STUB_CHAT_TEXT="Hello world."
  out="$(clean_text "$text")"
  check "$name translation is rejected" "$text" "$out" 0
done
export STUB_CHAT_TEXT="Hello world."

# ===========================================================================
section "transcribe() — Gemini Live model and errors (stubbed python3)"
STUB_TRANSCRIBE_FAIL=0
STUB_TRANSCRIBE_TEXT="hola mundo"
export STUB_TRANSCRIBE_CAPTURE="$TMP/transcribe-capture"
: >"$STUB_TRANSCRIBE_CAPTURE"
out="$(transcribe "$TMP/clip.wav")"; rc=$?
check "transcribe returns spoken-language text" "hola mundo" "$out" 0
check "transcribe succeeds" 0 "$rc" 0
grep -q -- '--transcribe' "$STUB_TRANSCRIBE_CAPTURE"; check "calls Gemini Live one-shot" 0 "$?" 0
grep -q "MODEL=models/gemini-3.5-transcribe-live" "$STUB_TRANSCRIBE_CAPTURE"; check "uses Gemini Live model" 0 "$?" 0
grep -q "AIza_test_dummy" "$STUB_TRANSCRIBE_CAPTURE"; check "passes Gemini API key" 0 "$?" 0

export STUB_TRANSCRIBE_FAIL=1 STUB_TRANSCRIBE_ERROR="Gemini Live transcription failed: model unavailable"
if ( transcribe "$TMP/clip.wav" >/dev/null 2>&1 ); then trc=0; else trc=$?; fi
check "transcription failure returns non-zero" 1 "$trc" 0
grep -q 'model unavailable' "$STATE/last_error" 2>/dev/null
check "transcription failure reports real reason" 0 "$?" 0
export STUB_TRANSCRIBE_FAIL=0 STUB_TRANSCRIBE_ERROR=""
export STUB_TRANSCRIBE_TEXT="  trimmed text  "
out="$(transcribe "$TMP/clip.wav")"
check "transcribe trims surrounding whitespace" "trimmed text" "$out" 0
export STUB_TRANSCRIBE_TEXT="hola mundo"

if ( unset GEMINI_API_KEY; transcribe "$TMP/clip.wav" >/dev/null 2>&1 ); then nokey_rc=0; else nokey_rc=$?; fi
check "missing Gemini key fails" 1 "$nokey_rc" 0
grep -q 'no Gemini API key' "$STATE/last_error" 2>/dev/null
check "missing Gemini key names setup-gemini" 0 "$?" 0

# ===========================================================================
section "config loading (load_file) and model override"
cat >"$TMP/cfg" <<'CFG'
# comment line
CLEANUP_LEVEL='medium'
MIC_SOURCE=
OUTPUT=clipboard
CFG
CLEANUP_LEVEL=""; MIC_SOURCE="default"; OUTPUT=""
load_file "$TMP/cfg"
check "reads quoted CLEANUP_LEVEL" "medium" "$CLEANUP_LEVEL" 0
check "empty value does not overwrite" "default" "$MIC_SOURCE" 0
check "reads OUTPUT" "clipboard" "$OUTPUT" 0
CLEANUP_LEVEL="light"; OUTPUT="type"
got="$(unset QIRO_GEMINI_MODEL QIRO_PREVIEW_MODEL; source ./bin/qiro --version >/dev/null; printf '%s' "$GEMINI_LIVE_MODEL")"
check "default Gemini model" "models/gemini-3.5-transcribe-live" "$got" 0
got="$(export QIRO_GEMINI_MODEL=models/custom-test; source ./bin/qiro --version >/dev/null; printf '%s' "$GEMINI_LIVE_MODEL")"
check "QIRO_GEMINI_MODEL overrides the model" "models/custom-test" "$got" 0

# ===========================================================================
section "CLI dispatch"
t0="$EPOCHREALTIME"; v="$(bash ./bin/qiro --version)"; check "--version" "qiro 1.0.0" "$v" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; h="$(bash ./bin/qiro --help)"; rc=$?
grep -q "Gemini AI Studio key for live transcription" <<<"$h"; check "--help mentions Gemini transcription" 0 "$?" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; s="$(bash ./bin/qiro status)"; check "status reports idle" "idle" "$s" "$(ms_since "$t0")"
XDG_CONFIG_HOME="$TMP/xdg" bash ./bin/qiro setup-gemini AIza_saved_test >/dev/null 2>&1
grep -q '^GEMINI_API_KEY=AIza_saved_test$' "$TMP/xdg/qiro/config"
check "setup-gemini saves the key" 0 "$?" 0
[[ "$(stat -c %a "$TMP/xdg/qiro/config")" == "600" ]]
check "setup-gemini restricts config permissions" 0 "$?" 0

# ===========================================================================
section "static checks — syntax and assets"
bash -n ./bin/qiro; check "bash syntax: bin/qiro" 0 "$?" 0
bash -n ./install.sh; check "bash syntax: install.sh" 0 "$?" 0
bash -n ./test_qiro.sh; check "bash syntax: test_qiro.sh" 0 "$?" 0
python3 -m py_compile ./bin/qiro_preview.py; check "python syntax: bin/qiro_preview.py" 0 "$?" 0
python3 -m py_compile ./bin/qiro-gui.py; check "python syntax: bin/qiro-gui.py" 0 "$?" 0
python3 -m py_compile ./qiro-gui-universal.py; check "python syntax: qiro-gui-universal.py" 0 "$?" 0
for f in assets/widget/brij-idle.png assets/widget/brij-idle-base.png assets/widget/brij-react-0.png assets/widget/brij-react-7.png assets/widget/brij-react-8.png assets/widget/brij-react-6.png; do
  [[ -f "$f" ]]; check "asset exists: $f" 0 "$?" 0
done

section "timing helper"
a="$(now_us)"; sleep 0.05; b="$(now_us)"
[[ "$a" =~ ^[0-9]+$ && "$b" =~ ^[0-9]+$ ]]; check "now_us returns digits" 0 "$?" 0
(( b > a )); check "now_us advances" 0 "$?" 0
(( b - a >= 40000 && b - a <= 300000 )); check "now_us is microseconds" 0 "$?" "$(( (b - a) / 1000 ))"

# ===========================================================================
section "type_text() — low key-hold setting and failure"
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
grep -A1 '^-d$' "$STUB_YDOTOOL_CAPTURE" | grep -qx '0'
check "ydotool inter-key delay is zero" 0 "$?" 0
export QIRO_YDOTOOL_KEY_HOLD_MS=20
type_text "synthetic sample" >/dev/null 2>&1
grep -A1 '^-H$' "$STUB_YDOTOOL_CAPTURE" | grep -qx '20'
check "ydotool key hold keeps a compatibility override" 0 "$?" 0
unset QIRO_YDOTOOL_KEY_HOLD_MS
export STUB_TYPE_FAIL=1
if type_text "synthetic insertion failure" >/dev/null 2>&1; then type_rc=0; else type_rc=$?; fi
check "failed Wayland injection is not reported as success" 1 "$type_rc" 0
unset STUB_TYPE_FAIL

# ===========================================================================
section "type_text() — Unicode (Hindi/Hinglish) never drops text"
export STUB_WL_COPY_OK=1 STUB_CLIPBOARD_OUT="$TMP/clipboard-out" STUB_COPY="$TMP/clipboard-out"
: >"$STUB_CLIPBOARD_OUT"; : >"$STUB_YDOTOOL_CAPTURE"; : >"$STUB_TYPED"
if type_text "नमस्ते, मेरा नाम बृजनंदन है।" >/dev/null 2>&1; then uni_rc=0; else uni_rc=$?; fi
check "Devanagari uses clipboard paste" 0 "$uni_rc" 0
grep -qx 'नमस्ते, मेरा नाम बृजनंदन है।' "$STUB_CLIPBOARD_OUT"
check "Unicode text reaches the clipboard exactly" 0 "$?" 0
grep -q '^key$' "$STUB_YDOTOOL_CAPTURE" && grep -q '^29:1$' "$STUB_YDOTOOL_CAPTURE"
check "Ctrl+V paste is sent through ydotool" 0 "$?" 0
grep -q '^type$' "$STUB_YDOTOOL_CAPTURE"
check "ydotool type is not used for Devanagari" 1 "$?" 0
[ ! -s "$STUB_TYPED" ]
check "wtype is not used when clipboard paste succeeds" 0 "$?" 0
unset STUB_WL_COPY_OK
: >"$STUB_TYPED"
if type_text "Hinglish cleanup ठीक है" >/dev/null 2>&1; then uni2_rc=0; else uni2_rc=$?; fi
check "mixed Hinglish/Hindi falls back to wtype" 0 "$uni2_rc" 0
grep -qx 'Hinglish cleanup ठीक है' "$STUB_TYPED"
check "mixed Hinglish/Hindi text is passed exactly" 0 "$?" 0
export STUB_TYPE_FAIL=1
if type_text "नमस्ते" >/dev/null 2>&1; then uni_fail_rc=0; else uni_fail_rc=$?; fi
check "failed Unicode injection reports failure" 1 "$uni_fail_rc" 0
unset STUB_TYPE_FAIL

# ===========================================================================
section "pipeline — Hindi becomes Hinglish, other languages are unchanged"
for pair in "English|Hello, this is a test.|Hello, this is a test." "Hindi|नमस्ते, आज आप कैसे हैं?|namaste, aaj aap kaise hain?" "Hinglish|mujhe kal meeting mein jaana hai|mujhe kal meeting mein jaana hai" "Spanish|Hola, ¿cómo estás hoy?|Hola, ¿cómo estás hoy?" "German|Guten Tag, wie geht es dir heute?|Guten Tag, wie geht es dir heute?" "French|Bonjour, comment allez-vous aujourd'hui ?|Bonjour, comment allez-vous aujourd'hui ?" "Japanese|こんにちは、今日は元気ですか。|こんにちは、今日は元気ですか。" "Arabic|مرحبا كيف حالك اليوم؟|مرحبا كيف حالك اليوم؟"; do
  name="${pair%%|*}"; rest="${pair#*|}"; text="${rest%%|*}"; want="${rest#*|}"
  LANGENV="$TMP/run-lang-$name"
  LANGAPP="$TMP/app-$name"
  mkdir -p "$LANGENV" "$LANGAPP/bin"
  cp ./bin/qiro "$LANGAPP/bin/qiro"
  cp ./bin/qiro_preview.py "$LANGAPP/bin/qiro_preview.py"
  chmod +x "$LANGAPP/bin/qiro"
  : >"$STUB_TYPED"
  (
    export PATH="$TMP/bin:$PATH"
    export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
    export XDG_RUNTIME_DIR="$LANGENV"
    export GROQ_API_KEY="gsk_test_dummy" GEMINI_API_KEY="AIza_test_dummy" QIRO_QUIET=1
    export QIRO_LIVE_PREVIEW=0 CLEANUP_LEVEL=none
    export STUB_TRANSCRIBE_CAPTURE="$TMP/transcribe-lang" STUB_TRANSCRIBE_TEXT="$text" STUB_TYPED="$STUB_TYPED"
    # shellcheck disable=SC1091
    source "$LANGAPP/bin/qiro" --version >/dev/null
    set +u
    printf 'RIFF....WAVE' >"$TMP/lang-$name.wav"
    transcribe_and_insert "$TMP/lang-$name.wav" >/dev/null 2>&1
    printf 'RC=%s\n' "$?"
  ) >"$TMP/lang-$name.out" 2>&1
  check "$name take completes" 1 "$(grep -c 'RC=0' "$TMP/lang-$name.out")" 0
  grep -qx "$want" "$STUB_TYPED" 2>/dev/null
  check "$name reaches insertion as expected" 0 "$?" 0
  grep -q "OUT: $want" "$LANGAPP/history/$(date +%Y-%m).log" 2>/dev/null
  check "$name saved in history as expected" 0 "$?" 0
done

# Hinglish cleanup keeps the cleaned Hinglish and removes fillers.
PIPENV_HL="$TMP/run-pipeline-hinglish-clean"
HLAPP="$TMP/app-hinglish-clean"
mkdir -p "$PIPENV_HL" "$HLAPP/bin"
cp ./bin/qiro "$HLAPP/bin/qiro"
cp ./bin/qiro_preview.py "$HLAPP/bin/qiro_preview.py"
chmod +x "$HLAPP/bin/qiro"
: >"$TMP/capture"; : >"$STUB_TYPED"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV_HL"
  export GROQ_API_KEY="gsk_test_dummy" GEMINI_API_KEY="AIza_test_dummy" QIRO_QUIET=1
  export QIRO_LIVE_PREVIEW=0 CLEANUP_LEVEL=light CLEANUP_ALWAYS=1
  export STUB_CAPTURE="$TMP/capture" STUB_CHAT_TEXT="mujhe kal meeting mein jaana hai"
  export STUB_TRANSCRIBE_CAPTURE="$TMP/transcribe-capture" STUB_TRANSCRIBE_TEXT="um mujhe kal meeting mein jaana hai"
  export STUB_FAIL=0 STUB_FAIL_CHAT=0 STUB_TYPED="$STUB_TYPED"
  # shellcheck disable=SC1091
  source "$HLAPP/bin/qiro" --version >/dev/null
  set +u
  printf 'RIFF....WAVE' >"$TMP/hinglish-clean.wav"
  transcribe_and_insert "$TMP/hinglish-clean.wav" >/dev/null 2>&1
  printf 'RC=%s\n' "$?"
) >"$TMP/pipeline-hinglish.out" 2>&1
check "Hinglish cleanup take completes" 1 "$(grep -c 'RC=0' "$TMP/pipeline-hinglish.out")" 0
grep -qx 'mujhe kal meeting mein jaana hai' "$STUB_TYPED" 2>/dev/null
check "Hinglish cleaned text is typed" 0 "$?" 0

# ===========================================================================
section "pipeline — stubbed recorder + Gemini stub (no audio, no network)"
APPDIR="$TMP/app"
mkdir -p "$APPDIR/bin"
cp ./bin/qiro "$APPDIR/bin/qiro"
cp ./bin/qiro_preview.py "$APPDIR/bin/qiro_preview.py"
chmod +x "$APPDIR/bin/qiro"
cat >"$TMP/bin/pw-record" <<'REC'
#!/usr/bin/env bash
wav="${!#}"
printf 'RIFF....WAVE' >"$wav"
trap 'exit 0' INT TERM
while :; do sleep 0.02; done
REC
chmod +x "$TMP/bin/pw-record"

PIPENV="$TMP/run-pipeline"
mkdir -p "$PIPENV"
: >"$TMP/capture"; : >"$TMP/transcribe-capture"; : >"$STUB_TYPED"
t0="$EPOCHREALTIME"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV"
  export GROQ_API_KEY="gsk_test_dummy" GEMINI_API_KEY="AIza_test_dummy" QIRO_QUIET=1 QIRO_TIMING=1
  export QIRO_LIVE_PREVIEW=0 QIRO_TRACE=1 QIRO_AUDIT=1
  export QIRO_BENCHMARK_SAMPLE_ID=synthetic-test-01 QIRO_BENCHMARK_LANGUAGE=english QIRO_BENCHMARK_CATEGORY=short
  export STUB_CAPTURE="$TMP/capture" STUB_TRANSCRIBE_CAPTURE="$TMP/transcribe-capture" STUB_TRANSCRIBE_TEXT="hola mundo"
  export STUB_FAIL=0 STUB_FAIL_CHAT=0
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  start_recording >/dev/null 2>&1
  [[ -e "$STATE/preview.pid" ]] && printf 'PREVIEW_PID=left\n' || printf 'PREVIEW_PID=absent\n'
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
grep -qx 'hola mundo' "$STUB_TYPED" 2>/dev/null
check "transcript typed into the focused window" 0 "$?" 0
check "clean transcript skips the cleanup call" 0 "$(grep -c '/chat/completions' "$TMP/capture")" 0
grep -q -- '--transcribe' "$TMP/transcribe-capture"
check "pipeline calls Gemini Live one-shot" 0 "$?" 0
TRACE="$PIPENV/qiro/trace.jsonl"
[[ -s "$TRACE" ]]; check "trace.jsonl written" 0 "$?" 0
grep -q '"phase":"pipeline","event":"end"' "$TRACE" 2>/dev/null
check "trace records pipeline end" 0 "$?" 0
grep -q '"stt_model":"models/gemini-3.5-transcribe-live"' "$TRACE" 2>/dev/null
check "trace records Gemini Live model" 0 "$?" 0
grep -q 'gsk_test_dummy\|AIza_test_dummy' "$TRACE" 2>/dev/null
check "trace never logs an API key" 1 "$?" 0
grep -q 'hola mundo' "$TRACE" 2>/dev/null
check "trace never logs transcript text" 1 "$?" 0
API_METRICS="$PIPENV/qiro/preview-metrics.jsonl"
[[ -s "$API_METRICS" ]]; check "metadata ledger written" 0 "$?" 0
api_started=$(grep -c '"event":"final_api_request_started"' "$API_METRICS" 2>/dev/null || true)
api_completed=$(grep -c '"event":"final_api_request_completed"' "$API_METRICS" 2>/dev/null || true)
[[ "$api_started" -ge 1 && "$api_started" == "$api_completed" ]]
check "final API attempts are counted separately" 0 "$?" 0
grep -q '"event":"final_stage","stage":"insertion_action"' "$API_METRICS" 2>/dev/null
check "metadata includes insertion action stage" 0 "$?" 0
grep -q 'gsk_test_dummy\|AIza_test_dummy\|hola mundo' "$API_METRICS" 2>/dev/null
check "API metadata excludes key and transcript" 1 "$?" 0
grep -q '"source_lang":"unknown"' "$TRACE" 2>/dev/null
check "trace marks unavailable source language as unknown" 0 "$?" 0
grep -q '"cleanup_reasoning":"low"' "$TRACE" 2>/dev/null
check "trace records cleanup reasoning" 0 "$?" 0

# CLEANUP_ALWAYS=1 forces the cleanup pass.
PIPENV2="$TMP/run-pipeline-always"
mkdir -p "$PIPENV2"
: >"$TMP/capture"; : >"$TMP/transcribe-capture"; : >"$STUB_TYPED"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV2"
  export GROQ_API_KEY="gsk_test_dummy" GEMINI_API_KEY="AIza_test_dummy" QIRO_QUIET=1
  export QIRO_LIVE_PREVIEW=0 CLEANUP_ALWAYS=1 STUB_CHAT_TEXT="Hello cleaned."
  export STUB_CAPTURE="$TMP/capture" STUB_TRANSCRIBE_CAPTURE="$TMP/transcribe-capture" STUB_TRANSCRIBE_TEXT="Hello world."
  export STUB_FAIL=0 STUB_FAIL_CHAT=0
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  start_recording >/dev/null 2>&1
  printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
  stop_recording >/dev/null 2>&1
) >"$TMP/pipeline2.out" 2>&1
check "CLEANUP_ALWAYS forces the cleanup call" 1 "$(grep -c '/chat/completions' "$TMP/capture")" 0
grep -q 'OUT: Hello cleaned.' "$HLOG" 2>/dev/null
check "CLEANUP_ALWAYS output is the cleaned text" 0 "$?" 0
grep -qx 'Hello cleaned.' "$STUB_TYPED" 2>/dev/null
check "cleaned text is typed" 0 "$?" 0

# Hindi text with a failed cleanup keeps the spoken language and still inserts.
PIPENV3="$TMP/run-pipeline-hindi"
mkdir -p "$PIPENV3"
: >"$TMP/capture"; : >"$TMP/transcribe-capture"; : >"$STUB_TYPED"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV3"
  export GROQ_API_KEY="gsk_test_dummy" GEMINI_API_KEY="AIza_test_dummy" QIRO_QUIET=1
  export QIRO_LIVE_PREVIEW=0 CLEANUP_LEVEL=light CLEANUP_ALWAYS=1
  export STUB_CAPTURE="$TMP/capture" STUB_TRANSCRIBE_CAPTURE="$TMP/transcribe-capture" STUB_TRANSCRIBE_TEXT='नमस्ते दुनिया'
  export STUB_FAIL=0 STUB_FAIL_CHAT=1
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  start_recording >/dev/null 2>&1
  printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
  stop_recording >/dev/null 2>&1
  printf 'RC=%s\n' "$?"
) >"$TMP/pipeline3.out" 2>&1
check "Hindi take completes when cleanup fails" 1 "$(grep -c 'RC=0' "$TMP/pipeline3.out")" 0
grep -qx 'namaste duniya' "$STUB_TYPED" 2>/dev/null
check "Hindi transcript is converted to Hinglish before insertion" 0 "$?" 0
check "no translation endpoint is called" 0 "$(grep -c '/audio/translations' "$TMP/capture")" 0
grep -q '/chat/completions' "$TMP/capture"
check "cleanup was attempted through chat only" 0 "$?" 0
export STUB_FAIL_CHAT=0

# Fast path: a finalized live preview transcript is reused without a new API call.
PIPENV4="$TMP/run-pipeline-reuse"
mkdir -p "$PIPENV4"
: >"$TMP/transcribe-capture"; : >"$STUB_TYPED"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV4"
  export GROQ_API_KEY="gsk_test_dummy" GEMINI_API_KEY="AIza_test_dummy" QIRO_QUIET=1
  export QIRO_LIVE_PREVIEW=0 CLEANUP_LEVEL=light
  export QIRO_SESSION_ID="123-456" STUB_TRANSCRIBE_CAPTURE="$TMP/transcribe-capture" STUB_TYPED="$STUB_TYPED"
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  mkdir -p "$STATE"
  printf '%s\n' "Clean preview sentence." >"$STATE/preview-final-123-456.txt"
  printf 'RIFF....WAVE' >"$TMP/reuse.wav"
  transcribe_and_insert "$TMP/reuse.wav" >/dev/null 2>&1
  printf 'RC=%s\n' "$?"
) >"$TMP/pipeline4.out" 2>&1
check "preview final fast path completes" 1 "$(grep -c 'RC=0' "$TMP/pipeline4.out")" 0
check "preview final fast path skips new transcription" 0 "$(wc -l <"$TMP/transcribe-capture")" 0
grep -qx 'Clean preview sentence.' "$STUB_TYPED" 2>/dev/null
check "preview final text is typed" 0 "$?" 0
[[ -e "$PIPENV4/qiro/preview-final-123-456.txt" ]] && kept=left || kept=removed
check "preview final file is consumed" "removed" "$kept" 0

# English speech: failed cleanup inserts raw recognized text.
PIPENV5="$TMP/run-pipeline-cleanupfail"
mkdir -p "$PIPENV5"
: >"$TMP/capture"; : >"$TMP/transcribe-capture"; : >"$STUB_TYPED"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV5"
  export GROQ_API_KEY="gsk_test_dummy" GEMINI_API_KEY="AIza_test_dummy" QIRO_QUIET=1
  export QIRO_LIVE_PREVIEW=0 CLEANUP_LEVEL=light CLEANUP_ALWAYS=1
  export STUB_CAPTURE="$TMP/capture" STUB_TRANSCRIBE_CAPTURE="$TMP/transcribe-capture" STUB_TRANSCRIBE_TEXT='Hello world.'
  export STUB_FAIL=0 STUB_FAIL_CHAT=1
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  start_recording >/dev/null 2>&1
  printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
  stop_recording >/dev/null 2>&1
  printf 'RC=%s\n' "$?"
) >"$TMP/pipeline5.out" 2>&1
export STUB_FAIL_CHAT=0
check "English take survives a failed cleanup pass" 1 "$(grep -c 'RC=0' "$TMP/pipeline5.out")" 0
grep -qx 'Hello world\.' "$STUB_TYPED" 2>/dev/null
check "raw transcript is inserted when cleanup fails" 0 "$?" 0

# ===========================================================================
section "pipeline — failure reporting"
FAILENV="$TMP/run-fail"
mkdir -p "$FAILENV"
head -c 40000 /dev/zero >"$FAILENV/take.wav"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$FAILENV"
  export GROQ_API_KEY="gsk_test_dummy" GEMINI_API_KEY="AIza_test_dummy" QIRO_QUIET=1
  export QIRO_LIVE_PREVIEW=0 CLEANUP_LEVEL=none
  export STUB_TRANSCRIBE_FAIL=1 STUB_TRANSCRIBE_ERROR="Gemini Live transcription failed: network down"
  export STUB_TRANSCRIBE_CAPTURE="$TMP/transcribe-fail-capture"
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  ( transcribe_and_insert "$FAILENV/take.wav" >/dev/null 2>&1 )
  printf 'RC=%s\n' "$?"
  printf 'LAST=%s\n' "$(cat "$STATE/last_error" 2>/dev/null)"
) >"$TMP/fail.out" 2>&1
check "failed transcription exits non-zero" 1 "$(grep -c 'RC=1' "$TMP/fail.out")" 0
grep -q 'LAST=Gemini Live transcription failed: network down' "$TMP/fail.out"
check "failed transcription reports the real reason" 0 "$?" 0
grep -q 'No speech detected' "$TMP/fail.out"
check "failed transcription does not claim silence" 1 "$?" 0
[[ -e "$FAILENV/take.wav" ]] && kept=left || kept=gone
check "failed take is not kept on disk" "gone" "$kept" 0

# ===========================================================================
section "local_correction() — spoken retractions"
t0="$EPOCHREALTIME"
got="$(local_correction "I want to make a backend application no no a real-time transcription application")"
check "collapses 'a X no no a Y'" "I want to make a real-time transcription application" "$got" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; got="$(local_correction "my age is 25 no, 26")"
check "collapses a retracted number" "my age is 26" "$got" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; got="$(local_correction "the meeting is at 3 no 4 pm")"
check "collapses a retracted time" "the meeting is at 4 pm" "$got" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; got="$(local_correction "I want the red one no no the blue one")"
check "collapses a retracted determiner phrase" "I want the blue one" "$got" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; got="$(local_correction "Send the report to Ines tomorrow.")"
check "clean sentence is left alone" "Send the report to Ines tomorrow." "$got" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; got="$(local_correction "book a table for two no wait for four")"
check "ambiguous retraction is left for the model" "book a table for two no wait for four" "$got" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; got="$(local_correction "I want to eat burger, no no pizza.")"
check "collapses a retracted single word" "I want to eat pizza." "$got" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; got="$(local_correction "send it to Delhi no wait Mumbai tomorrow")"
check "collapses a retracted single word with no wait" "send it to Mumbai tomorrow" "$got" "$(ms_since "$t0")"
t0="$EPOCHREALTIME"; got="$(local_correction "my age is 25. No, no, 26.")"
check "collapses a retraction after a full stop" "my age is 26." "$got" "$(ms_since "$t0")"

# The correction is applied on the way out, even with cleanup disabled.
section "pipeline — retraction is never typed verbatim"
PIPENV6="$TMP/run-pipeline-retract"
mkdir -p "$PIPENV6"
: >"$TMP/transcribe-capture"; : >"$STUB_TYPED"
(
  export PATH="$TMP/bin:$PATH"
  export QIRO_ENV="$TMP/no-env" QIRO_CONFIG="$TMP/no-config"
  export XDG_RUNTIME_DIR="$PIPENV6"
  export GROQ_API_KEY="gsk_test_dummy" GEMINI_API_KEY="AIza_test_dummy" QIRO_QUIET=1
  export QIRO_LIVE_PREVIEW=0 CLEANUP_LEVEL=none
  export STUB_TRANSCRIBE_CAPTURE="$TMP/transcribe-capture"
  export STUB_TRANSCRIBE_TEXT="I want to make a backend application no no a real-time transcription application"
  # shellcheck disable=SC1091
  source "$APPDIR/bin/qiro" --version >/dev/null
  set +u
  CLEANUP_LEVEL=none; export CLEANUP_LEVEL
  start_recording >/dev/null 2>&1
  printf '%s' $(( $(date +%s) - 5 )) >"$STATE/started"
  stop_recording >/dev/null 2>&1
  printf 'RC=%s\n' "$?"
) >"$TMP/pipeline6.out" 2>&1
check "retraction take completes" 1 "$(grep -c 'RC=0' "$TMP/pipeline6.out")" 0
grep -qx 'I want to make a real-time transcription application' "$STUB_TYPED" 2>/dev/null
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
