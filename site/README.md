# qiro site

Static landing page for qiro. No build step, no dependencies, no external requests: JetBrains Mono is self-hosted in `assets/fonts`.

## Preview

Open `site/index.html` directly, or serve the folder:

```bash
python3 -m http.server 8000 -d site
```

Then visit <http://127.0.0.1:8000>.

## Files

- `index.html` — copy and section structure
- `assets/site.css` — design tokens, nav, hero, sections, widget mock
- `assets/site.js` — code-field hero, chart, transcript collapse, pipeline, log, install tabs, widget demo
- `assets/mascot.js` — Brij the mascot: cursor head tilt, boop reactions, drag-and-throw, particles, superstar mode, and listening/transcribing/output/cancel modes
- `assets/fonts/` — self-hosted JetBrains Mono
- `assets/mark.svg` — favicon / mark
- `assets/mascots/brij-{directions,reactions}.webp` — the two 3x3 mascot atlases built from the sticker cutout in `characters/brij/source.png`; also used by the nav tip helper and the floating widget demo

## Deploy

Publish the `site/` directory (GitHub Pages: point Pages at this folder, or copy it to the branch/folder Pages serves). All paths are relative.

The page honours `prefers-reduced-motion`: every effect renders its end state, and the hero's motion toggle still works.
