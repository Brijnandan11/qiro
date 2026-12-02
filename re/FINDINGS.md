# Reverse-engineering findings — Wispr Flow

Date: 2026-12-02
Target: `https://wisprflow.ai` and its client-side bundles
Method: REA static JavaScript application analysis (`analyze_javascript_application`),
evidence `ev_2d35ade363cebca65c4b025eec6a22a92b31e340d2b05e97428276a40569b161`.

## What the target actually is

`wisprflow.ai` is a **Webflow marketing site**, not the dictation product. It loads
Webflow + jQuery + GSAP and a custom marketing package published to npm as
`@tanay-wispr/webflow-package` (versions 6.8.3 → 6.8.27 seen in the page source).

`app.wisprflow.ai` **does not resolve** (NXDOMAIN). There is no web dictation client
to reverse engineer: the product ships as native Mac / Windows / iOS / Android apps,
and the vendor's own docs state *"There is no native Linux application."*

The REA analysis confirms this mechanically: across the analysed bundle,
**0 application routes** and **0 request endpoints** were recovered. The reactor
graph reports `parsed_javascript_files: 1`, `modules: 0`, `electron.browser_windows: 0` —
i.e. no application logic, only DOM/animation helpers.

## Client surface recovered by grep over the fetched bundles

| Artifact | Bytes | Role |
| --- | --- | --- |
| `wispr-global-6.8.27.js` | 21,157 | auth + analytics helper (`AriaAuthError`, cookie parsing) |
| `wispr-flow-stack.js` | 146,257 | scroll-scrubbed marketing animation (`data-corners`) |
| `wispr-languages.js` | 64,586 | marketing language list |

Network identifiers present in the marketing bundle:

```
https://api.wisprflow.ai                    # product API host (backend, not called from here)
https://dodjkfqhwrzqjwkfnthl.supabase.co    # Supabase auth/project backend
https://wisprflow.onelink.me                # AppsFlyer mobile attribution
https://www.posthog.com (via window.posthog) # product analytics
```

The `AriaAuthError` class with `status` / `code` / `passwordRejectionMessage` fields
shows signup/login is delegated to Supabase, fronted by `api.wisprflow.ai`.

## How the product behaves (vendor docs, verified)

- Dictation is **transcribed in the cloud**; an internet connection is required.
- Desktop inserts text **after you stop speaking**, not word-by-word.
- Cleans up filler words, adds punctuation, applies spoken self-corrections
  ("4 pm, actually 3 pm" → "3 pm"), formats numbered lists.
- 100+ languages; **one language detected per dictation**, not per word.
- "Auto Cleanup" has four levels: None / Light / Medium / High.
- Push-to-talk default: `Ctrl+Win` on Windows, `Fn` on Mac.

## What this means for a Linux build

The value of Flow is not exotic — it is: cloud STT → translate to English →
LLM cleanup → inject into the focused field. Every one of those steps is
reproducible with a free-tier API, which is what `~/wispeflow` implements.

Reimplementation choices, mapped to the observed behaviour:

| Flow behaviour | Local implementation |
| --- | --- |
| any language → English | Groq `/audio/translations` (Whisper translate task) |
| filler removal, self-corrections, punctuation | Groq chat model with a cleanup system prompt |
| Auto Cleanup levels | `CLEANUP_LEVEL=none\|light\|medium\|high` |
| insert into focused app | `wtype` (Wayland virtual keyboard), `ydotool` fallback |
| push-to-talk shortcut | Hyprland `bind` |

## Explicitly not done

No authentication bypass, token extraction, API-key reuse, or traffic replay against
`api.wisprflow.ai`. The local tool is an independent implementation against a
different provider; it does not call Wispr Flow's service.

## Reproduce

```bash
cd ~/wispeflow/re
# bundles/ already contains the three fetched scripts
# re-run the analysis with the rea skill:
#   tool: analyze_javascript_application, input_path=bundles/
```
