# qiro

Push-to-talk dictation for Linux/Wayland, in the spirit of Wispr Flow:
speak in any language, get clean English text typed into whatever window has focus.

Nothing runs locally except a recorder and `curl` — transcription and cleanup happen
on Groq's **free** tier.

## How it works

```
hotkey ──▶ floating widget (GTK4 layer shell)
        ──▶ pw-record (16 kHz mono WAV)
        ──▶ Groq /audio/translations      any language ──▶ English
        ──▶ Groq /chat/completions        remove fillers, self-corrections, punctuation
        ──▶ wtype/ydotool                 types into the focused window
```

The widget is a small always-on-top icon in the top-right corner. It appears
when you press the hotkey, takes no keyboard focus, and stays there. Left-click
it to start recording; left-click again to stop, transcribe, clean, and type —
the text lands in the window that was focused before the widget appeared. The
icon itself shows the state (microphone, stop, spinner, check, warning), with no
text on screen. Right-click the icon to cancel and hide it.

## Setup (two minutes)

1. **Get a free key** — <https://console.groq.com/keys>. No credit card needed.
   Free tier includes 28,800 audio-seconds/day of Whisper.

2. **Install the config**

   ```bash
   mkdir -p ~/.config/qiro
   cp ~/qiro/etc/config.example ~/.config/qiro/config
   chmod 600 ~/.config/qiro/config
   $EDITOR ~/.config/qiro/config      # paste GROQ_API_KEY
   ```

3. **Install the commands and add the hotkey**

   ```bash
   ln -sf ~/qiro/bin/qiro     ~/.local/bin/qiro
   ln -sf ~/qiro/bin/qiro-gui ~/.local/bin/qiro-gui
   ```

   Add to your Hyprland keybindings:

   ```
   hl.bind(mainMod .. " + ALT + W",
       hl.dsp.exec_cmd("~/.local/bin/qiro-gui"))
   ```

   Reload Hyprland (`hyprctl reload`) or log back in.
   `Super+Alt+W` was chosen because `Super+W` and `Super+Shift+W` are already
   taken by the Lua keybind system in this config.

## Use

- `Super+Alt+W` — show the floating icon. Left-click it and speak; left-click
  again to stop. The text appears where your cursor is.
- `Super+Alt+X` — cancel the current recording and hide the icon.
- Right-click the icon — cancel and hide.
- Press the shortcut again while the icon is visible to start or stop recording;
  the icon stays on screen between dictations.

The widget is a thin front end over the same commands, so the CLI still works
exactly as before:

```bash
qiro-gui        # show (default); starts the daemon if needed
qiro-gui hide   # hide / cancel
qiro-gui status # recording | idle

qiro            # toggle (default), records without the widget
qiro start      # begin recording
qiro stop       # finish, transcribe, insert
qiro cancel     # discard
qiro status     # recording | idle
```

## Configuration

`~/.config/qiro/config`:

| Key | Default | Notes |
| --- | --- | --- |
| `GROQ_API_KEY` | — | required, free |
| `MODE` | `translate` | `translate` = any language → English; `transcribe` keeps source language |
| `STT_MODEL` | `whisper-large-v3` | or `whisper-large-v3-turbo` for lower latency |
| `CLEANUP_MODEL` | `openai/gpt-oss-20b` | any Groq chat model |
| `CLEANUP_LEVEL` | `light` | `none` / `light` / `medium` / `high` |
| `MIC_SOURCE` | system default | see `pactl list short sources` |
| `OUTPUT` | `type` | `type` / `clipboard` / `both` |

## Transcript history

Every dictation is logged to `~/qiro/history/YYYY-MM.log` with both the raw
transcript and the cleaned result, so a bad cleanup never loses what you said.

## Differences from Wispr Flow

- **Not word-by-word.** Text is inserted when you stop speaking — the same as
  Flow's desktop behaviour.
- **English output by default.** Set `MODE="transcribe"` to keep the source language.
- **No personal dictionary yet.** Fix a name once and the cleanup model will usually
  keep it consistent within a dictation, but it does not learn across sessions.

## Requirements

`pw-record` (PipeWire), `curl`, `jq`, `wtype` (or `ydotool`), and for the
widget `python3-gi`, GTK4, and `gtk4-layer-shell`. The widget uses a layer-shell
surface with keyboard interactivity disabled, so it floats above windows without
taking focus from the app you are dictating into.

## Files

```
bin/qiro          the recorder/transcriber
bin/qiro-gui      the floating dictation widget
etc/config.example     config template
re/FINDINGS.md         reverse-engineering report on Wispr Flow's web presence
re/bundles/            the client bundles that were analysed
history/               transcripts
```
