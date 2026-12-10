#!/usr/bin/env python3
"""Compare cold curl requests with repeated HTTP/1.1 requests on one TLS connection.

Response bodies are discarded; output contains timings/status only.
"""
import argparse
import json
import os
import ssl
import statistics
import subprocess
import tempfile
import time
import urllib.parse
from pathlib import Path
from http.client import HTTPSConnection

HOST = "api.groq.com"
PATH = "/openai/v1/audio/transcriptions"
MODEL = "whisper-large-v3"


def read_key():
    if os.environ.get("GROQ_API_KEY"):
        return os.environ["GROQ_API_KEY"]
    paths = [Path(__file__).resolve().parents[2] / ".env",
             Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "qiro/config"]
    for path in paths:
        if not path.is_file():
            continue
        for line in path.read_text(errors="replace").splitlines():
            line = line.strip()
            if line.startswith("GROQ_API_KEY="):
                return line.split("=", 1)[1].strip().strip("\"'")
    raise SystemExit("GROQ_API_KEY not found in environment or Qiro config")


def make_body(audio):
    boundary = "qirophase5boundary7e8c4f"
    chunks = []
    def field(name, value):
        chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode())
    chunks.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"take.flac\"\r\n"
                   "Content-Type: audio/flac\r\n\r\n").encode())
    chunks.extend((audio, b"\r\n"))
    field("model", MODEL)
    field("response_format", "verbose_json")
    field("temperature", "0")
    chunks.append(f"--{boundary}--\r\n".encode())
    return boundary, b"".join(chunks)


def valid_transcription_response(payload):
    try:
        value = json.loads(payload)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return False
    return (isinstance(value, dict) and isinstance(value.get("text"), str)
            and (value.get("language") is None or isinstance(value.get("language"), str))
            and (value.get("segments") is None or isinstance(value.get("segments"), list))
            and (value.get("duration") is None or isinstance(value.get("duration"), (int, float))))


def curl_once(body_file, boundary, key, response_file):
    fmt = "%{http_code} %{time_namelookup} %{time_connect} %{time_appconnect} %{time_pretransfer} %{time_posttransfer} %{time_starttransfer} %{time_total} %{size_upload}"
    cmd = ["curl", "--http1.1", "-sS", "--connect-timeout", "10", "--max-time", "60",
           "-o", str(response_file), "-w", fmt, f"https://{HOST}{PATH}",
           "-H", f"Authorization: Bearer {key}", "-H", f"Content-Type: multipart/form-data; boundary={boundary}",
           "-H", "Expect:", "--data-binary", f"@{body_file}"]
    start = time.perf_counter_ns()
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    elapsed = (time.perf_counter_ns() - start) / 1e6
    if result.returncode != 0:
        # Do not retain or print curl stderr because it may contain response details.
        return {"status": "curl_error", "elapsed_ms": round(elapsed, 1), "curl_exit": result.returncode}
    parts = result.stdout.strip().split()
    if len(parts) != 9:
        return {"status": "bad_timing_output", "elapsed_ms": round(elapsed, 1)}
    code, dns, connect, tls, pre, post, ttfb, total, uploaded = parts
    def ms(v): return round(float(v) * 1000, 1)
    dns_ms, connect_ms, tls_ms = ms(dns), max(0, ms(connect) - ms(dns)), max(0, ms(tls) - ms(connect))
    parsed = valid_transcription_response(response_file.read_bytes()) if code.startswith("2") else True
    return {"http_status": int(code), "elapsed_ms": round(elapsed, 1), "curl_total_ms": ms(total),
            "dns_ms": dns_ms, "tcp_ms": connect_ms, "tls_ms": tls_ms,
            "setup_ms": round(dns_ms + connect_ms + tls_ms, 1),
            "upload_ms": max(0, ms(post) - ms(pre)), "server_ms": max(0, ms(ttfb) - ms(post)),
            "upload_bytes": int(uploaded), "new_connection": True,
            "response_valid": parsed if code.startswith("2") else None}


def persistent_request(conn, body, boundary, key):
    before = conn.sock
    start = time.perf_counter_ns()
    conn.request("POST", PATH, body=body,
                 headers={"Authorization": f"Bearer {key}",
                          "Content-Type": f"multipart/form-data; boundary={boundary}",
                          "Expect": "", "Content-Length": str(len(body))})
    response = conn.getresponse()
    status = response.status
    # Drain without parsing or writing the transcript anywhere.
    chunks = []
    while True:
        chunk = response.read(65536)
        if not chunk:
            break
        chunks.append(chunk)
    elapsed = (time.perf_counter_ns() - start) / 1e6
    return {"http_status": status, "elapsed_ms": round(elapsed, 1),
            "connection_reused": before is not None and conn.sock is before,
            "request_bytes": len(body),
            "response_valid": valid_transcription_response(b"".join(chunks)) if 200 <= status < 300 else None}


def stats(rows, field):
    values = sorted(float(row[field]) for row in rows if isinstance(row.get(field), (int, float)))
    if not values:
        return None
    def nearest(p): return values[max(0, min(len(values) - 1, round(p * (len(values) - 1))))]
    return {"n": len(values), "min_ms": values[0], "mean_ms": round(statistics.mean(values), 1),
            "p50_ms": nearest(.50), "p95_ms": nearest(.95), "max_ms": values[-1]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audio", required=True, type=Path, help="same WAV/FLAC sample for all requests")
    parser.add_argument("--repeat", type=int, default=5)
    parser.add_argument("--output", type=Path, help="optional JSON timing output")
    args = parser.parse_args()
    if args.repeat < 3 or args.repeat > 10:
        parser.error("--repeat must be between 3 and 10")
    audio_path = args.audio.resolve()
    if not audio_path.is_file():
        parser.error("audio file does not exist")
    key = read_key()
    audio = audio_path.read_bytes()
    boundary, body = make_body(audio)
    results = {"method": "cold_curl", "rows": []}
    persistent = {"method": "persistent_http11", "rows": []}
    with tempfile.TemporaryDirectory(prefix="qiro-connection-test-") as temp:
        body_path = Path(temp) / "multipart.body"
        body_path.write_bytes(body)
        context = ssl.create_default_context()
        conn = HTTPSConnection(HOST, timeout=60, context=context)
        setup_start = time.perf_counter_ns()
        conn.connect()
        setup_ms = round((time.perf_counter_ns() - setup_start) / 1e6, 1)
        try:
            warm = persistent_request(conn, body, boundary, key)
        except (OSError, TimeoutError) as exc:
            raise SystemExit(f"persistent warm-up failed ({type(exc).__name__})") from None
        if not 200 <= warm["http_status"] < 300:
            conn.close()
            raise SystemExit(f"persistent warm-up failed with HTTP {warm['http_status']}")
        if warm.get("response_valid") is False:
            conn.close()
            raise SystemExit("persistent warm-up returned malformed transcription JSON")
        persistent["warmup_ms"] = warm["elapsed_ms"]
        persistent["setup_ms"] = setup_ms
        try:
            for i in range(args.repeat):
                order = ("curl", "persistent") if i % 2 == 0 else ("persistent", "curl")
                for method in order:
                    if method == "curl":
                        row = curl_once(body_path, boundary, key, Path(temp) / "response.json")
                        results["rows"].append(row)
                        if row.get("http_status", 0) == 429 or row.get("http_status", 0) >= 500:
                            raise SystemExit(f"curl arm returned HTTP {row.get('http_status')}")
                    else:
                        try:
                            row = persistent_request(conn, body, boundary, key)
                        except (OSError, TimeoutError) as exc:
                            raise SystemExit(f"persistent request failed ({type(exc).__name__})") from None
                        persistent["rows"].append(row)
                        if not 200 <= row["http_status"] < 300:
                            raise SystemExit(f"persistent arm returned HTTP {row['http_status']}")
                    if row.get("response_valid") is False:
                        raise SystemExit(f"{method} arm returned malformed transcription JSON")
        finally:
            conn.close()
    report = {"label": "real_api_connection_experiment", "sample": audio_path.name,
              "audio_bytes": len(audio), "repeat": args.repeat,
              "note": "Response bodies discarded. Each curl call is a new process; persistent rows verify socket identity reuse.",
              "curl": results, "persistent": persistent,
              "summary": {"curl_total": stats(results["rows"], "curl_total_ms"),
                          "curl_setup": stats(results["rows"], "setup_ms"),
                          "persistent_total": stats(persistent["rows"], "elapsed_ms"),
                          "persistent_all_reused": all(r["connection_reused"] for r in persistent["rows"])}}
    rendered = json.dumps(report, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(rendered + "\n")
    print(rendered)


if __name__ == "__main__":
    main()
