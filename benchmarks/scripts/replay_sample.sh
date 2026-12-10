#!/usr/bin/env bash
# Replay one real, user-recorded WAV through Qiro without deleting the source.
# Usage: replay_sample.sh FILE.wav SAMPLE_ID LANGUAGE CATEGORY REASONING
set -euo pipefail

if (( $# != 5 )); then
  echo "Usage: $0 FILE.wav SAMPLE_ID LANGUAGE CATEGORY REASONING" >&2
  exit 2
fi
source_wav="$(realpath "$1")"
sample_id="$2"
language="$3"
category="$4"
reasoning="$5"
[[ -r "$source_wav" ]] || { echo "audio file is not readable" >&2; exit 2; }
[[ "$sample_id" =~ ^[A-Za-z0-9._-]+$ && "$language" =~ ^[A-Za-z0-9._-]+$ && "$category" =~ ^[A-Za-z0-9._+-]+$ ]] || {
  echo "sample tags may contain only letters, digits, dot, underscore, plus, and hyphen" >&2; exit 2;
}
[[ "$reasoning" == low || "$reasoning" == medium ]] || {
  echo "reasoning must be low or medium" >&2; exit 2;
}

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
state="${XDG_RUNTIME_DIR:-/tmp}/qiro"
mkdir -p "$state"
copy="$state/benchmark-${sample_id}-$$.wav"
trap 'rm -f "$copy"' EXIT HUP INT TERM
cp -- "$source_wav" "$copy"

# Sourcing with --version loads the normal .env/config and defines the same
# processing pipeline used after Stop. Override only benchmark cell settings.
# shellcheck disable=SC1091
source "$root/bin/qiro" --version >/dev/null
set +u
MODE=translate
OUTPUT=type
CLEANUP_LEVEL=light
CLEANUP_ALWAYS=1
CLEANUP_REASONING="$reasoning"
QIRO_TRACE=1
QIRO_AUDIT=1
QIRO_TIMING=1
QIRO_BENCHMARK_SAMPLE_ID="$sample_id"
QIRO_BENCHMARK_LANGUAGE="$language"
QIRO_BENCHMARK_CATEGORY="$category"
export QIRO_TRACE QIRO_AUDIT QIRO_TIMING QIRO_BENCHMARK_SAMPLE_ID QIRO_BENCHMARK_LANGUAGE QIRO_BENCHMARK_CATEGORY
transcribe_and_insert "$copy"
