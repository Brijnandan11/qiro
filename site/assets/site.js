// qiro site. Everything is drawn from code: the hero mark, the 0, the chart strips, the transcript.
// Effects start when they come on screen; reduced motion shows every end state at once.
(() => {
  // The code texture: qiro's own pipeline, flattened to one line.
  const SRC = "#!/usr/bin/env bash # qiro — cloud push-to-talk dictation for Linux/Wayland. " +
    "setsid pw-record --rate 16000 --channels 1 --format s16 \"$STATE/clip.wav\" >/dev/null 2>&1 & " +
    "pid=\"$(recorder_pid)\" || { rm -f \"$STATE/pid\"; say \"nothing recording\"; return 0; } " +
    "finalize_recorder \"$pid\"; kill_strays; rm -f \"$STATE/pid\" " +
    "[[ -s \"$clip\" ]] || { notify \"qiro\" \"No audio captured\"; return 1; } " +
    "if [[ \"$MODE\" == \"translate\" ]]; then endpoint=\"$API_BASE/audio/translations\"; " +
    "else endpoint=\"$API_BASE/audio/transcriptions\"; fi " +
    "curl -sS --connect-timeout 10 --max-time 60 -H \"Authorization: Bearer $GROQ_API_KEY\" -H \"Expect:\" " +
    "-F \"file=@$wav\" -F \"model=$model\" -F \"response_format=json\" -F \"temperature=0\" " +
    "raw=\"$(transcribe \"$wav\")\"; rm -f \"$wav\" " +
    "if [[ \"$CLEANUP_LEVEL\" == \"none\" ]] && ! needs_cleanup \"$raw\"; then text=\"$raw\"; " +
    "else text=\"$(clean_text \"$raw\")\"; fi " +
    "printf '[%s] RAW: %s\\n[%s] OUT: %s\\n\\n' \"$(date -Is)\" \"$raw\" \"$(date -Is)\" \"$text\" >> \"$HISTORY/$(date +%Y-%m).log\" " +
    "case \"$OUTPUT\" in clipboard) copy_text \"$text\";; both) copy_text \"$text\"; type_text \"$text\";; " +
    "*) if ! type_text \"$text\"; then copy_text \"$text\"; fi;; esac " +
    "wtype -- \"$text\" || ydotool type -d 1 -- \"$text\" " +
    "notify \"Listening…\" \"Press the hotkey again to insert text\" audio-input-microphone ";

  const HOLO = [[127, 227, 245], [180, 156, 255], [255, 159, 216]], GLYPHS = "01<>{}[]=+*#%$/\\|";
  const hash = (a, b, c = 0) => { let h = (a * 374761393 + b * 668265263 + c * 2147483647) | 0; h = (h ^ (h >>> 13)) * 1274126177; return ((h ^ (h >>> 16)) >>> 0) / 4294967295; };
  const clamp = (x, a = 0, b = 1) => Math.max(a, Math.min(b, x));
  const mix = (a, b, k) => a.map((v, i) => v + (b[i] - v) * k);
  const rgb = (c, a = 1) => `rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${a})`;
  const ease = k => 1 - Math.pow(1 - clamp(k), 3);
  const holoAt = u => (u = clamp(u)) < 0.5 ? mix(HOLO[0], HOLO[1], u * 2) : mix(HOLO[1], HOLO[2], (u - 0.5) * 2);
  const glyph = (a, b) => GLYPHS[(hash(a, b, 3) * GLYPHS.length) | 0];
  const mono = (w, s) => `${w} ${s}px "JetBrains Mono", ui-monospace, monospace`;
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const $ = s => document.querySelector(s), $$ = s => [...document.querySelectorAll(s)];
  const once = (el, fn, threshold = 0.3) => { const io = new IntersectionObserver(es => { if (es.some(e => e.isIntersecting)) { io.disconnect(); fn(); } }, { threshold }); io.observe(el); };
  const onResize = fn => { let rt; addEventListener("resize", () => { clearTimeout(rt); rt = setTimeout(fn, 150); }); document.fonts.ready.then(fn); };
  const textNodes = el => { const w = document.createTreeWalker(el, NodeFilter.SHOW_TEXT), out = []; while (w.nextNode()) out.push(w.currentNode); return out; };
  function hidpi(cv) {
    const dpr = Math.min(2, devicePixelRatio || 1), W = cv.clientWidth, H = cv.clientHeight;
    cv.width = W * dpr; cv.height = H * dpr; const g = cv.getContext("2d"); g.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { g, W, H, dpr };
  }
  function fadeEdges(g, W, H, e) {
    g.globalCompositeOperation = "destination-in";
    for (const [x, y] of [[W, 0], [0, H]]) {
      const gr = g.createLinearGradient(0, 0, x, y);
      gr.addColorStop(0, "rgba(0,0,0,0)"); gr.addColorStop(e, "#000"); gr.addColorStop(1 - e, "#000"); gr.addColorStop(1, "rgba(0,0,0,0)");
      g.fillStyle = gr; g.fillRect(0, 0, W, H);
    }
    g.globalCompositeOperation = "source-over";
  }

  // A field of dim code. Cells under a shape light up and hold; a looping sequence
  // lets the shape drift apart and gather again, like the launch film.
  function field(cv, { glyph: text, seq, place, loop, edges, btn, fs, stage }) {
    const IN = 0.3, OUT = 9.5, SPREAD = 1.6, FADE = 0.45, HOLD = IN + SPREAD + FADE + 0.6, SWITCH = 1.3;
    const CREAM = [243, 236, 223], bg = document.createElement("canvas");
    let ctx, W, H, CW, LH, FS, COLS, ROWS, lit = [], box, bgRow = -1;
    let frozen = reduce, onScreen = false, started = false, done = false, t0 = 0, tPause = HOLD, last = 0;
    const LOOP = seq ? seq.reduce((a, s) => a + s.dur, 0) : 0;
    function maskOf(g1, size) {
      const [gx, gy] = place(W, H), m = document.createElement("canvas");
      m.width = Math.round(COLS * CW); m.height = Math.round(ROWS * LH);
      const g = m.getContext("2d", { willReadFrequently: true });
      g.font = `900 ${size}px "Arial Black", Arial, sans-serif`; g.textAlign = "center"; g.textBaseline = "middle";
      g.fillText(g1, gx, gy);
      const s = document.createElement("canvas"); s.width = COLS; s.height = ROWS;
      const sg = s.getContext("2d", { willReadFrequently: true });
      sg.imageSmoothingEnabled = true; sg.imageSmoothingQuality = "high"; sg.drawImage(m, 0, 0, COLS, ROWS);
      const px = sg.getImageData(0, 0, COLS, ROWS).data, set = new Uint8Array(COLS * ROWS), cells = [];
      let b = [COLS, ROWS, 0, 0];
      for (let i = 0; i < set.length; i++) if (px[i * 4 + 3] / 255 > 0.28) {
        const x = i % COLS, y = (i / COLS) | 0;
        set[i] = 1; cells.push(i);
        b = [Math.min(b[0], x), Math.min(b[1], y), Math.max(b[2], x), Math.max(b[3], y)];
      }
      return { set, cells, box: b };
    }
    function layout() {
      const c = hidpi(cv); ctx = c.g; W = c.W; H = c.H;
      bg.width = cv.width; bg.height = cv.height; bg.getContext("2d").setTransform(c.dpr, 0, 0, c.dpr, 0, 0); bgRow = -1;
      FS = fs ? fs(W) : W < 700 ? 11 : 13; LH = Math.round(FS * 1.32);
      ctx.font = mono(400, FS); CW = ctx.measureText("M").width;
      COLS = Math.ceil(W / CW); ROWS = Math.ceil(H / LH);
      if (seq) {
        seq.forEach(s => s.mask = s.glyph ? maskOf(s.glyph, place(W, H)[2] * (s.scale ? s.scale(W) : 1)) : null);
        lit = [...new Set(seq.flatMap(s => s.mask ? s.mask.cells : []))];
        box = seq.find(s => s.mask).mask.box; return;
      }
      const mk = maskOf(text, place(W, H)[2]); lit = mk.cells; box = mk.box;
    }
    function drawStage(b) {
      if (!stage || !b) return;
      const cx = ((b[0] + b[2]) / 2) * CW, cy = ((b[1] + b[3]) / 2) * LH;
      const rad = Math.max((b[2] - b[0]) * CW, (b[3] - b[1]) * LH) * 0.8;
      const gr = ctx.createRadialGradient(cx, cy, 0, cx, cy, rad);
      gr.addColorStop(0, "rgba(7,6,6,.94)"); gr.addColorStop(0.62, "rgba(7,6,6,.8)"); gr.addColorStop(1, "rgba(7,6,6,0)");
      ctx.fillStyle = gr; ctx.fillRect(0, 0, W, H);
    }
    const holo = (x, y, t, b = box) => {
      const fx = (x - b[0]) / Math.max(1, b[2] - b[0]), fy = (y - b[1]) / Math.max(1, b[3] - b[1]);
      const c = holoAt(fx * 0.7 + fy * 0.3 + 0.06 * Math.sin(t * 0.35 + y * 0.05));
      const d = (fx - fy * 0.45) - (((t * 0.11) % 1.6) - 0.3);
      return mix(c, [255, 255, 255], 0.4 * Math.exp(-d * d / 0.004));
    };
    const charAt = (x, y, row) => { const ch = SRC[((y + row) * COLS + x) % SRC.length]; return ch === " " ? "·" : ch; };
    function drawBg(row) {
      const b = bg.getContext("2d"); b.clearRect(0, 0, W, H); b.font = mono(400, FS); b.fillStyle = "#211e1b";
      for (let y = 0; y < ROWS; y++) {
        let line = ""; for (let x = 0; x < COLS; x++) line += hash(x, y, row) < 0.18 ? " " : SRC[((y + row) * COLS + x) % SRC.length];
        b.fillText(line, 0, (y + 1) * LH);
      }
      if (edges) fadeEdges(b, W, H, edges);
      bgRow = row;
    }
    function cellAt(x, y, v, ch, fill, glow, blur) {
      ctx.globalAlpha = v * 0.1; ctx.fillStyle = rgb(fill); ctx.fillRect(x * CW, y * LH + 3, CW + 0.5, LH + 0.5);
      ctx.globalAlpha = v; ctx.fillStyle = rgb(mix(fill, [255, 255, 255], 0.08)); ctx.shadowColor = glow; ctx.shadowBlur = blur;
      ctx.fillText(ch, x * CW, (y + 1) * LH); ctx.shadowBlur = 0;
    }
    function drawSeq(t, row) {
      const starts = [], total = seq.reduce((a, s) => (starts.push(a), a + s.dur), 0);
      const lt = frozen ? HOLD : t % total;
      let k = 0; while (k + 1 < seq.length && lt >= starts[k + 1]) k++;
      const cur = seq[k], prev = seq[(k + seq.length - 1) % seq.length];
      for (const i of lit) {
        const a = prev.mask ? prev.mask.set[i] : 0, b = cur.mask ? cur.mask.set[i] : 0;
        if (!a && !b) continue;
        const sw = starts[k] + hash(i, k, 7) * SWITCH, p = clamp((lt - sw) / FADE), v = a + (b - a) * p;
        const switching = (a !== b) && lt > sw - 0.25 && lt < sw + FADE;
        if (v <= 0.01 && !switching) continue;
        const s = b && (p >= 0.5 || !a) ? cur : prev, x = i % COLS, y = (i / COLS) | 0;
        const ch = switching ? glyph(i, Math.floor(t * 18)) : charAt(x, y, row);
        const c = holo(x, y, t, s.mask.box);
        cellAt(x, y, Math.max(v, switching ? 0.5 : 0), ch, c, rgb(c, 0.85), 12);
      }
    }
    function frame(t) {
      const row = Math.floor(t * 1.1);
      if (row !== bgRow) drawBg(row);
      ctx.clearRect(0, 0, W, H); ctx.drawImage(bg, 0, 0, W, H);
      const lt = frozen ? HOLD : loop ? t % LOOP : Math.min(t, HOLD);
      ctx.font = mono(400, FS);
      if (!edges) for (let k = 0; k < 40; k++) {
        const tk = t * 0.7 + hash(k, 9), i = (hash(k, Math.floor(tk)) * COLS * ROWS) | 0, x = i % COLS, y = (i / COLS) | 0, a = Math.sin((tk % 1) * Math.PI);
        ctx.globalAlpha = 0.5 * a; ctx.fillStyle = "#efe9dd"; ctx.fillText(charAt(x, y, row), x * CW, (y + 1) * LH);
      }
      ctx.globalAlpha = 1; ctx.font = mono(800, FS);
      if (seq) { drawStage(seq.find(s => s.mask).mask.box); drawSeq(t, row); ctx.globalAlpha = 1; return; }
      drawStage(box);
      for (const i of lit) {
        const x = i % COLS, y = (i / COLS) | 0, on = IN + hash(i, 1) * SPREAD, off = OUT + hash(i, 2) * SPREAD * 1.1;
        const v = clamp((lt - on) / FADE) * (1 - clamp((lt - off) / FADE));
        const scrambling = (lt > on - 0.2 && lt < on + FADE) || (lt > off - 0.2 && lt < off + FADE);
        if (v <= 0.01) continue;
        const c = holo(x, y, t);
        cellAt(x, y, v, scrambling ? glyph(i, Math.floor(t * 18)) : charAt(x, y, row), c, rgb(c, 0.85), 12);
      }
      ctx.globalAlpha = 1;
    }
    const now = () => frozen ? tPause : done ? HOLD : (performance.now() - t0) / 1000;
    function tick(ms) {
      if (started && !frozen && !done && onScreen && !document.hidden && ms - last > 33) {
        last = ms; const t = (ms - t0) / 1000; frame(t);
        if (!loop && t > HOLD) done = true;
      }
      if (!done) requestAnimationFrame(tick);
    }
    function setFrozen(f) {
      if (f) tPause = now(); else t0 = performance.now() - tPause * 1000;
      frozen = f; if (f) frame(tPause);
      if (btn) {
        btn.setAttribute("aria-pressed", String(f));
        btn.querySelector("span").textContent = f ? "Play motion" : "Pause motion";
        btn.querySelector("i").textContent = f ? "▶" : "❚❚";
      }
    }
    function start() {
      new IntersectionObserver(([e]) => { onScreen = e.isIntersecting; if (onScreen && !started) { started = true; t0 = performance.now(); } }, { threshold: 0.25 }).observe(cv);
      onResize(() => { layout(); if (started || frozen) frame(now()); });
      layout(); if (btn) setFrozen(frozen); else if (frozen) frame(now());
      requestAnimationFrame(tick);
    }
    if (btn) btn.addEventListener("click", () => setFrozen(!frozen));
    start();
  }
  const at = (sel, fn) => { const el = $(sel); if (el) fn(el); };

  // hero: q, then the wordmark, then nothing; right of the headline on wide screens
  const band = cv => { const nav = $(".nav"), top = nav.offsetTop + nav.offsetHeight + 12; return [top, Math.max(top + 120, cv.parentElement.querySelector(".intro").offsetTop - 20)]; };
  at("#hero-canvas", cv => field(cv, { loop: true, btn: $("#motion"),
    stage: true, seq: [{ glyph: "q", dur: 9, scale: W => W > 900 ? 1.75 : 1.45 }, { glyph: "qiro", dur: 9 }, { dur: 4 }],
    place: (W, H) => {
      if (W > 900) return [W * 0.76, H * 0.52, Math.min(H * 0.5, W * 0.2)];
      const [top, bot] = band(cv); return [W * 0.5, (top + bot) / 2, Math.min((bot - top) * 0.78, W * 0.32)];
    } }));
  at("#zero-canvas", cv => field(cv, { glyph: "0", stage: true, edges: 0.1, fs: W => W < 500 ? 6 : W < 700 ? 7 : 10,
    place: (W, H) => [W / 2, H * 0.54, Math.min(H * 0.86, W / 2.3)] }));

  // 01: every bar is a strip of qiro source, typed out to its value
  at("#chart", chart => {
    const ms = [...chart.querySelectorAll(".m")];
    ms.forEach((m, r) => m.querySelectorAll(".bar s").forEach((s, b) => s.textContent = (SRC + SRC).substr(((r * 3 + b) * 131) % SRC.length, 900)));
    const set = t => ms.forEach((m, r) => {
      const v = m.dataset.v.split(",").map(Number), labels = (m.dataset.l || "").split(","), k = b => ease((t - r * 0.25 - b * 0.15) / 1.2);
      m.querySelectorAll(".bar").forEach((bar, b) => {
        const w = v[b] * k(b);
        bar.style.setProperty("--w", w + "%");
        const em = bar.querySelector("em");
        if (em && labels[b]) em.textContent = b === v.length - 1 ? labels[b] : labels[b];
      });
      const delta = m.querySelector(".ml b");
      if (delta) delta.textContent = Math.round((v[v.length - 1] - v[0]) * k(2)) + "%";
    });
    set(reduce ? 3 : 0);
    if (reduce) return;
    once(chart, () => { const t0 = performance.now(); (function step(ms) { const t = (ms - t0) / 1000; set(t); if (t < 2.3) requestAnimationFrame(step); })(t0); }, 0.25);
  });

  // headings resolve from code glyphs, left to right; screen readers get the plain text
  if (!reduce) $$(".decode").forEach(el => {
    const sr = document.createElement("span"), vis = document.createElement("span");
    sr.className = "sr"; sr.textContent = el.innerText.replace(/\s+/g, " ").trim(); vis.setAttribute("aria-hidden", "true");
    vis.append(...el.childNodes); el.append(sr, vis);
    const nodes = textNodes(vis).map(n => [n, n.data]), total = nodes.reduce((a, [, s]) => a + s.length, 0);
    const paint = k => { let i = 0; const q = Math.floor(performance.now() / 60);
      for (const [n, s] of nodes) n.data = [...s].map(c => (i++, /\s/.test(c) || k >= 0.25 + 0.75 * i / total ? c : glyph(i, q))).join(""); };
    paint(0);
    once(el, () => { const t0 = performance.now(), dur = 500 + total * 16;
      (function step(ms) { const k = (ms - t0) / dur; paint(k); if (k < 1) requestAnimationFrame(step); })(t0); }, 0.6);
  });

  // 03: the raw transcript crumbles; the clean sentence settles
  at("#collapse-canvas", cv => {
    const num = $("#cl-n"), label = $("#cl-l");
    const RAW = "users can user can user can just get an idea and tell them tell them how to improve it";
    const CLEAN = "Users can get an idea and tell them how to improve it.";
    const BASE = (RAW + " · ").repeat(3);
    const C0 = 1.1, FALL = 1.5, END = C0 + FALL + 0.6;
    let ctx, W, H, CW, LH, FS, COLS, ROWS, lines, keep, keepRows, c0, t0 = 0, tNow = reduce ? END : 0, running = false;
    function layout() {
      const c = hidpi(cv); ctx = c.g; W = c.W; H = c.H;
      FS = W < 600 ? 10 : 14; LH = Math.round(FS * 1.35); ctx.font = mono(400, FS); CW = ctx.measureText("M").width;
      COLS = Math.ceil(W / CW); ROWS = Math.floor(H / LH);
      lines = Array.from({ length: ROWS }, (_, y) => Array.from({ length: COLS }, (_, x) => BASE[(y * COLS + x) % BASE.length]).join(""));
      const fit = Math.floor(W / CW), width = CLEAN.length, r0 = Math.max(0, Math.floor((ROWS - 1) / 2));
      c0 = Math.max(0, Math.floor((fit - width) / 2));
      keep = new Map(); keepRows = new Set([r0]);
      [...CLEAN].forEach((ch, j) => ch !== " " && keep.set(r0 * COLS + c0 + j, ch));
    }
    function frame(t) {
      tNow = t; ctx.clearRect(0, 0, W, H);
      const after = t >= C0 + FALL;
      num.textContent = Math.round(19 - 7 * ease((t - C0) / FALL)); num.classList.toggle("holo", after);
      label.textContent = after ? "words typed" : "words said";
      ctx.font = mono(400, FS); ctx.fillStyle = "#5e574d";
      if (t < C0) lines.forEach((l, y) => ctx.fillText(l, 0, (y + 1) * LH));
      else for (let i = 0; i < ROWS * COLS; i++) {
        if (keep.has(i)) continue;
        const x = i % COLS, y = (i / COLS) | 0, d = t - C0 - hash(i, 7) * 0.9 - ((ROWS - 1 - y) / ROWS) * 0.4;
        if (d > 0.9) continue;
        ctx.globalAlpha = d <= 0 ? 1 : 1 - d / 0.9;
        ctx.fillText(lines[y][x], x * CW + (d > 0 ? (hash(i, 8) - 0.5) * 50 * d : 0), (y + 1) * LH + (d > 0 ? 600 * d * d : 0));
      }
      const ghost = 0.07 * ease((t - C0 - FALL + 0.4) / 0.8);
      if (ghost > 0) { ctx.globalAlpha = ghost; lines.forEach((l, y) => !keepRows.has(y) && ctx.fillText(l, 0, (y + 1) * LH)); }
      ctx.globalAlpha = 1; fadeEdges(ctx, W, H, 0.06);
      if (t >= C0) for (const [i, ch] of keep) {
        const x = i % COLS, y = (i / COLS) | 0, settling = t < C0 + 0.4 + hash(i, 9) * (FALL - 0.4);
        ctx.font = mono(settling ? 400 : 700, FS);
        if (settling) ctx.fillStyle = "#5e574d";
        else { const col = holoAt((x - c0) / CLEAN.length); ctx.fillStyle = rgb(mix(col, [255, 255, 255], 0.25)); ctx.shadowColor = rgb(col, 0.8); ctx.shadowBlur = 12; }
        ctx.fillText(settling ? glyph(i, Math.floor(t * 16)) : ch, x * CW, (y + 1) * LH); ctx.shadowBlur = 0;
      }
      ctx.globalAlpha = 1;
    }
    function tick(ms) { const t = Math.min(END, (ms - t0) / 1000); frame(t); if (t < END) requestAnimationFrame(tick); else running = false; }
    const play = () => { t0 = performance.now(); if (!running) { running = true; requestAnimationFrame(tick); } };
    onResize(() => { layout(); frame(tNow); });
    layout(); frame(tNow);
    if (!reduce) once(cv, play, 0.5);
    $("#cl-replay").addEventListener("click", play);
  });

  // 04: a take walks down the pipeline and stops at the first rung that holds
  at(".ladder", ladder => {
    const EX = {
      translate: [3, "the translations endpoint"],
      transcribe: [3, "the transcriptions endpoint"],
      cleanup: [4, "gpt-oss-20b, only when needed"],
      cancel: [7, "clip deleted, nothing sent"]
    };
    const lis = [...ladder.children], btns = $$(".ex button"), say = $("#ladder-say"), base = lis.map(li => li.lastElementChild.textContent);
    let timer;
    const show = (n, stop, ans) => lis.forEach((li, i) => {
      const hit = n === stop - 1;
      li.className = i < n ? "pass" : i === n ? (hit ? "hit" : "scan") : hit ? "skip" : "";
      li.lastElementChild.textContent = i < n ? "yes" : i === n ? (hit ? ans : "…") : hit ? "" : base[i];
    });
    function run(key) {
      const [stop, ans] = EX[key]; clearInterval(timer);
      btns.forEach(b => b.setAttribute("aria-selected", String(b.dataset.ex === key)));
      say.textContent = `Stops at rung ${stop}: ${ans}`;
      if (reduce) return show(stop - 1, stop, ans);
      let n = 0; show(0, stop, ans);
      timer = setInterval(() => { if (++n >= stop) return clearInterval(timer); show(n, stop, ans); }, 450);
    }
    btns.forEach(b => b.addEventListener("click", () => run(b.dataset.ex)));
    once(ladder, () => run("translate"), 0.4);
  });

  // 05: the log and the config, read like a tiny code review
  at("#rv", rv => {
    const LABEL = { what: "What happened", why: "Why", got: "Result", where: "On disk" };
    const DATA = {
      take: {
        cmd: "tail -n 4 ~/qiro/history/2026-12.log",
        file: "~/qiro/history/2026-12.log",
        lines: [
          "[09:41:07] RAW: users can user can user can just get an idea and tell them tell them how to improve it",
          "[09:41:08] OUT: Users can get an idea and tell them how to improve it.",
          "",
          "(clip.wav deleted after transcription)",
          "→ typed into the focused window"
        ],
        summary: "Nineteen words in, twelve out. The transcript repeated itself, so the cleanup pass ran before anything was typed.",
        end: "qiro 1.0 · MODE=translate",
        end2: "no audio kept · history is text only",
        items: [
          { tag: "REC", sev: "must", title: "Recorded 16 kHz mono", line: 0, d: {
            what: "pw-record wrote clip.wav to the runtime directory.",
            why: "Whisper wants a small, mono, 16 kHz file; the recorder already produces one.",
            got: "A clean take, ready to upload.",
            where: "Deleted after transcription." } },
          { tag: "STT", sev: "should", title: "English out", line: 1, d: {
            what: "The translations endpoint turned the take into English.",
            why: "MODE=translate always returns English, whatever language you spoke.",
            got: "A raw transcript, punctuation included.",
            where: "Kept in the log as RAW." } },
          { tag: "CLEAN", sev: "must", title: "Seven words cut", line: 1, d: {
            what: "Repeated phrases were detected and resolved.",
            why: "Light cleanup only runs when it finds filler, a stutter or a correction.",
            got: "\"Users can get an idea and tell them how to improve it.\"",
            where: "Kept in the log as OUT." } },
          { tag: "TYPE", sev: "should", title: "Typed at the cursor", line: 4, d: {
            what: "wtype sent the text to the focused window.",
            why: "No clipboard dance, no app to switch to.",
            got: "The sentence appeared where you were already writing.",
            where: "Your window, not qiro's." } },
          { tag: "RM", sev: "must", title: "clip.wav deleted", line: 3, d: {
            what: "The audio file was removed right after transcription.",
            why: "The cloud returns text; qiro has no reason to keep the recording.",
            got: "No WAV, no cache, no archive.",
            where: "Gone before cleanup even runs." } },
          { tag: "LOG", sev: "should", title: "Raw + cleaned saved", line: 0, d: {
            what: "Both versions were appended to the monthly log.",
            why: "So you can see exactly what was heard and what was typed.",
            got: "Two lines per take, text only.",
            where: "~/qiro/history/YYYY-MM.log." } }
        ]
      },
      config: {
        cmd: "cat ~/.config/qiro/config",
        file: "~/.config/qiro/config",
        lines: [
          "GROQ_API_KEY=gsk_••••••••••••",
          "MODE=\"translate\"",
          "STT_MODEL=\"whisper-large-v3\"",
          "CLEANUP_MODEL=\"openai/gpt-oss-20b\"",
          "CLEANUP_LEVEL=\"light\"",
          "MIC_SOURCE=\"\"",
          "OUTPUT=\"type\""
        ],
        summary: "Seven keys. One is required, the rest have sane defaults. Values are read in order, so the user config wins over the repo's .env.",
        end: "~/.config/qiro/config",
        end2: "chmod 600 when written by qiro setup",
        items: [
          { tag: "KEY", sev: "must", title: "GROQ_API_KEY", line: 0, d: {
            what: "Your Groq API key.", why: "Transcription and cleanup both call Groq.", got: "Required, free tier is enough.", where: "Stored with mode 600." } },
          { tag: "MODE", sev: "must", title: "translate", line: 1, d: {
            what: "translate returns English from any language; transcribe keeps the source.", why: "Translation is the default because the text is meant to be pasted anywhere.", got: "whisper-large-v3 for translate.", where: "Audio translations endpoint." } },
          { tag: "STT", sev: "should", title: "whisper-large-v3", line: 2, d: {
            what: "The speech-to-text model.", why: "large-v3 supports translation; the turbo model is faster but transcribe-only.", got: "The accurate default.", where: "Groq's API." } },
          { tag: "CLEAN", sev: "should", title: "gpt-oss-20b", line: 3, d: {
            what: "The chat model that fixes fillers and punctuation.", why: "A small fast model is enough for rewriting one sentence.", got: "Any Groq chat model works.", where: "Second API call, only when needed." } },
          { tag: "LEVEL", sev: "must", title: "light", line: 4, d: {
            what: "How much rewriting to do: none, light, medium or high.", why: "light removes fillers and accidental repeats without summarizing.", got: "Clean speech skips cleanup entirely.", where: "quirks handled in bin/qiro." } },
          { tag: "MIC", sev: "should", title: "system default", line: 5, d: {
            what: "The PipeWire source to record.", why: "Empty means use the default microphone.", got: "Set it if you have several inputs.", where: "pactl list short sources." } },
          { tag: "OUT", sev: "should", title: "type", line: 6, d: {
            what: "type, clipboard or both.", why: "Typing is the point; the clipboard is a fallback.", got: "wtype, then ydotool, then clipboard.", where: "Injected into the focused window." } }
        ]
      }
    };
    const sc = rv.querySelector(".sc"), cmdEl = rv.querySelector(".rv-cmd .c"), sum = rv.querySelector(".rv-sum"),
      list = rv.querySelector(".rv-list"), det = rv.querySelector(".rv-det"), end = rv.querySelector(".rv-end");
    const tabs = $$(".rvt button");
    const esc = t => String(t).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
    let run = 0, active = -1, visible = false;

    const detail = f => `<dl><dt>${LABEL.what}</dt><dd>${esc(f.d.what)}</dd><dt>${LABEL.why}</dt><dd>${esc(f.d.why)}</dd>` +
      `<dt>${LABEL.got}</dt><dd>${esc(f.d.got)}</dd><dt>${LABEL.where}</dt><dd>${esc(f.d.where)}</dd></dl>`;
    function show(i) {
      const f = cur.items[active = i];
      [...list.children].forEach((li, j) => li.classList.toggle("on", j === i));
      det.classList.add("swap");
      setTimeout(() => { det.innerHTML = detail(f); det.classList.remove("swap"); }, reduce ? 0 : 200);
      sc.querySelectorAll(".l").forEach(l => l.classList.toggle("on", Number(l.dataset.k) === f.line));
    }
    let cur;
    function render(key) {
      const r = ++run; cur = DATA[key]; active = -1;
      tabs.forEach(b => b.setAttribute("aria-selected", String(b.dataset.k === key)));
      sc.innerHTML = `<div class="f">${esc(cur.file)}</div>` + cur.lines.map((l, i) =>
        l ? `<div class="l" data-k="${cur.items.find(x => x.line === i)?.line ?? i}"><b>${String(i + 1).padStart(2, "0")}</b><span>${esc(l) || " "}</span></div>` : `<div class="gap">⋮</div>`).join("");
      sc.scrollTop = 0; sc.scrollLeft = 0;
      sum.innerHTML = esc(cur.summary);
      list.innerHTML = cur.items.map((f, i) =>
        `<li><button type="button"><span class="n">${i + 1}</span><span class="s ${f.sev}">${f.tag}</span><span class="t">${esc(f.title)}</span></button></li>`).join("");
      [...list.children].forEach((li, i) => li.firstChild.addEventListener("click", () => show(i)));
      end.innerHTML = `${esc(cur.end)}<br><span>${esc(cur.end2)}</span>`;
      det.innerHTML = ""; cmdEl.textContent = "";
      const parts = [sum, ...list.children, end];
      const reveal = () => { parts.forEach((el, i) => setTimeout(() => r === run && el.classList.add("in"), i * 90)); setTimeout(() => r === run && show(0), parts.length * 90 + 100); };
      if (reduce) { cmdEl.textContent = cur.cmd; parts.forEach(el => el.classList.add("in")); return show(0); }
      parts.forEach(el => el.classList.remove("in"));
      let c = 0;
      (function type() {
        if (r !== run) return;
        cmdEl.textContent = cur.cmd.slice(0, ++c);
        if (c < cur.cmd.length) return setTimeout(type, 32);
        reveal();
      })();
    }
    tabs.forEach(b => b.addEventListener("click", () => render(b.dataset.k)));
    new IntersectionObserver(([e]) => { visible = e.isIntersecting; }, { threshold: 0.3 }).observe(rv);
    once(rv, () => render("take"), 0.35);
  });

  // install: commands type themselves; copy always takes the full command
  const prep = el => el._nodes ??= textNodes(el).map(n => [n, n.data, !!n.parentElement.closest(".p")]);
  function typeIn(pre) {
    if (reduce) return;
    prep(pre);
    const run = pre._run = (pre._run || 0) + 1, cur = document.createElement("span"); cur.className = "cur";
    pre.querySelectorAll(".cur").forEach(c => c.remove());
    pre._nodes.forEach(([n]) => n.data = "");
    let j = 0, c = 0;
    (function step() {
      if (run !== pre._run) return;
      if (j >= pre._nodes.length) return setTimeout(() => cur.remove(), 1600);
      const [n, s, prompt] = pre._nodes[j];
      if (prompt) { n.data = s; j++; return step(); }
      n.data = s.slice(0, ++c); n.after(cur);
      const pause = s[c - 1] === "\n" ? 180 : 22;
      if (c >= s.length) { j++; c = 0; }
      setTimeout(step, pause);
    })();
  }
  const cmds = $$(".cmd"), tabs = $$(".tabs button"), pres = cmds.map(c => c.querySelector("pre"));
  pres.forEach(pre => pre._full = prep(pre).filter(n => !n[2]).map(n => n[1]).join("").trim());
  tabs.forEach(b => b.addEventListener("click", () => {
    tabs.forEach(x => x.setAttribute("aria-selected", String(x === b)));
    cmds.forEach(c => { c.hidden = c.dataset.p !== b.dataset.t; if (!c.hidden) typeIn(c.querySelector("pre")); });
  }));
  $$(".copy").forEach(c => c.addEventListener("click", async () => {
    try { await navigator.clipboard.writeText(c.previousElementSibling._full); c.textContent = "copied"; } catch { c.textContent = "select and copy"; }
    setTimeout(() => c.textContent = "copy", 1600);
  }));
  if (!reduce && pres.length) { pres[0]._nodes.forEach(([n]) => n.data = ""); once($("#install"), () => typeIn(pres[0]), 0.3); }

  // 06: the widget, staged above a fake editor
  at("#wf", wf => {
    const state = $("#wf-state"), sub = $("#wf-sub"), text = $("#wd-text"), wave = $("#wf-wave");
    const dirEl = $("#wf-dir"), reactEl = $("#wf-react"), faceEl = wf.querySelector(".wf-face");
    const SENTENCE = "Users can get an idea and tell them how to improve it.";
    const STATE_REACT = { recording: 0, working: 7, done: 8, cancelled: 6 };
    const REACT = { blink: 0, heart: 1, sparkle: 2, surprised: 7, starstruck: 4, bashful: 5, dizzy: 6, delighted: 8 };
    const SQUASH = [
      { transform: "scale(1, 1)", easing: "ease-in" },
      { transform: "scale(1.10, 0.86)", offset: 0.18, easing: "ease-out" },
      { transform: "scale(0.95, 1.08)", offset: 0.45, easing: "ease-in-out" },
      { transform: "scale(1.03, 0.97)", offset: 0.72, easing: "ease-in-out" },
      { transform: "scale(1, 1)" }
    ];
    const DIR_CELLS = [5, 8, 7, 6, 3, 0, 1, 2];
    const SECTOR = (Math.PI * 2) / DIR_CELLS.length, HYSTERESIS = 0.12, DEAD_ZONE = 64;
    for (let i = 0; i < 22; i++) {
      const b = document.createElement("i");
      b.style.animationDelay = (i * 0.07).toFixed(2) + "s";
      b.style.animationDuration = (0.75 + (i % 5) * 0.09).toFixed(2) + "s";
      wave.append(b);
    }
    let gen = 0, visible = false, typing = null, typeTimer = null;
    let override = null, overrideTimer = null, blinkTimer = null, sector = -1, pointer = null;
    let boopCount = 0, boopAt = 0;
    const timers = new Set();
    const later = (fn, ms) => { const g = gen, id = setTimeout(() => { timers.delete(id); if (g === gen && visible) fn(); }, ms); timers.add(id); return id; };
    function clearTimers() { timers.forEach(clearTimeout); timers.clear(); }
    function clearTyping() { if (typeTimer) { clearInterval(typeTimer); typeTimer = null; } if (typing) { typing.classList.remove("typed"); typing = null; } }
    function pos(i) { return `${(i % 3) * 50}% ${Math.floor(i / 3) * 50}%`; }
    function paint() {
      const s = wf.dataset.state;
      const cell = override !== null ? override : (STATE_REACT[s] ?? null);
      if (cell === null) {
        dirEl.style.opacity = "1"; reactEl.style.opacity = "0";
        aim();
      } else {
        reactEl.style.backgroundPosition = pos(cell);
        reactEl.style.opacity = "1"; dirEl.style.opacity = "0";
      }
    }
    function clearOverride() { if (overrideTimer) { clearTimeout(overrideTimer); overrideTimer = null; } override = null; }
    function flash(cell, ms, then) {
      clearOverride();
      override = cell; paint();
      overrideTimer = setTimeout(() => {
        overrideTimer = null;
        if (then) then(); else { override = null; paint(); }
      }, ms);
    }
    function aim() {
      if (!pointer || wf.dataset.state !== "idle" || override !== null) return;
      const box = faceEl.getBoundingClientRect();
      const dx = pointer.x - (box.left + box.width / 2);
      const dy = pointer.y - (box.top + box.height / 2);
      if (Math.hypot(dx, dy) < DEAD_ZONE) {
        if (sector !== -1) { sector = -1; dirEl.style.backgroundPosition = pos(4); }
        return;
      }
      const angle = Math.atan2(dy, dx);
      if (sector !== -1 && Math.abs(Math.atan2(Math.sin(angle - sector * SECTOR), Math.cos(angle - sector * SECTOR))) < SECTOR / 2 + HYSTERESIS) return;
      sector = (Math.round(angle / SECTOR) + DIR_CELLS.length) % DIR_CELLS.length;
      dirEl.style.backgroundPosition = pos(DIR_CELLS[sector]);
    }
    function squash() {
      if (reduce || !faceEl.animate) return;
      faceEl.animate(SQUASH, { duration: 420, easing: "linear" });
    }
    function set(s, a, b) {
      clearOverride();
      wf.dataset.state = s; state.textContent = a; sub.textContent = b;
      wf.setAttribute("aria-label", s === "recording" ? "Listening. Click to stop and type." :
        s === "working" ? "Transcribing." : s === "done" ? "Text typed. Click to start again." :
        s === "cancelled" ? "Take cancelled. Click to start again." : "Dictation widget. Click to start listening.");
      paint();
    }
    function ghost(line) { text.innerHTML = ""; const sp = document.createElement("span"); sp.className = "ghost"; sp.textContent = line; text.append(sp); }
    function typeSentence() {
      clearTyping();
      text.innerHTML = "<span class=\"typed\"></span>";
      const span = text.firstChild; typing = span;
      let i = 0;
      typeTimer = setInterval(() => {
        span.textContent = SENTENCE.slice(0, ++i);
        if (i >= SENTENCE.length) { clearInterval(typeTimer); typeTimer = null; typing = null; span.classList.remove("typed"); }
      }, 34);
    }
    function boop() {
      squash();
      const now = Date.now();
      boopCount = now - boopAt < 1600 ? boopCount + 1 : 1; boopAt = now;
      if (boopCount >= 4) {
        boopCount = 0;
        flash(REACT.dizzy, 1100);
      } else {
        const payoff = [REACT.heart, REACT.sparkle, REACT.delighted][(boopCount - 1) % 3];
        flash(REACT.blink, 120, () => flash(payoff, 460));
      }
    }
    function blinkLoop() {
      clearTimeout(blinkTimer);
      if (!visible || reduce) return;
      blinkTimer = setTimeout(() => {
        if (wf.dataset.state === "idle" && override === null) {
          override = REACT.blink; paint();
          overrideTimer = setTimeout(() => {
            overrideTimer = null;
            if (override === REACT.blink) { override = null; paint(); }
          }, 160);
        }
        blinkLoop();
      }, 2600 + Math.random() * 2400);
    }
    function cycle() {
      clearTimers(); gen++; clearTyping();
      ghost("Click the mic and speak.");
      set("idle", "idle", "Super + Alt + W");
      later(() => set("recording", "listening…", "click to stop"), 1800);
      later(() => set("working", "transcribing…", "Groq · whisper-large-v3"), 4800);
      later(() => { set("done", "typed", "cleanup: light"); typeSentence(); }, 7300);
      later(cycle, 13300);
    }
    function startListening() {
      clearTimers(); gen++; clearTyping();
      ghost("Listening… speak normally.");
      set("recording", "listening…", "click to stop");
    }
    function stopListening() {
      clearTimers(); gen++; clearTyping();
      set("working", "transcribing…", "Groq · whisper-large-v3");
      later(() => { set("done", "typed", "cleanup: light"); typeSentence(); }, 1500);
    }
    function cancelTake() {
      clearTimers(); gen++; clearTyping();
      squash();
      ghost("Take thrown away. Nothing was saved.");
      set("cancelled", "cancelled", "right-click threw it away");
      later(() => { ghost("Click the mic and speak."); set("idle", "idle", "Super + Alt + W"); }, 1700);
    }
    wf.addEventListener("click", () => {
      const s = wf.dataset.state;
      if (s === "recording") { squash(); stopListening(); }
      else if (s === "working") boop();
      else { squash(); startListening(); }
    });
    wf.addEventListener("contextmenu", e => { e.preventDefault(); cancelTake(); });
    wf.addEventListener("keydown", e => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); wf.click(); }
      else if (e.key === "Escape") { e.preventDefault(); cancelTake(); }
    });
    addEventListener("pointermove", e => { pointer = { x: e.clientX, y: e.clientY }; aim(); }, { passive: true });
    addEventListener("scroll", aim, { passive: true });
    new IntersectionObserver(([e]) => {
      visible = e.isIntersecting;
      if (visible && !reduce) { cycle(); blinkLoop(); }
      else if (!visible) { clearTimers(); gen++; clearTyping(); clearTimeout(blinkTimer); clearOverride(); }
    }, { threshold: 0.3 }).observe(wf);
    if (reduce) { set("done", "typed", "cleanup: light"); text.textContent = SENTENCE; }
  });

  // the helper in the nav: a bubble with the one thing people forget
  const TIPS = [
    "Press Super+Alt+W. Click the mic. Speak. Click again.",
    "Super+Alt+X throws the take away. Nothing is uploaded.",
    "Right-click the icon cancels. One hand, no keyboard.",
    "The mic stays on screen between takes. It doesn't steal focus.",
    "qiro keeps the words, not the audio. The WAV is deleted.",
    "Speak any language. MODE=translate returns English."
  ];
  at(".nav", nav => {
    const b = document.createElement("button");
    b.className = "help"; b.type = "button"; b.setAttribute("aria-label", "qiro help");
    b.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><rect x="9" y="2.5" width="6" height="12" rx="3"/><path d="M5.5 11.5a6.5 6.5 0 0 0 13 0M12 18v3.5M8.5 21.5h7"/></svg>';
    nav.append(b);
    let cameo, say, n = 0, timer, bubble;
    const hide = () => cameo && cameo.classList.remove("show");
    b.addEventListener("click", () => {
      if (!cameo) {
        cameo = document.createElement("div"); cameo.className = "cameo";
        cameo.innerHTML = '<p class="say" role="status" aria-live="polite"></p><svg class="face" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" aria-hidden="true"><rect x="8.2" y="1.6" width="7.6" height="14" rx="3.8"/><path d="M4.4 11.5a7.6 7.6 0 0 0 15.2 0M12 19.1v3.3M8.2 22.4h7.6"/></svg>';
        document.body.append(cameo); say = cameo.firstChild;
        cameo.addEventListener("click", hide); addEventListener("keydown", e => e.key === "Escape" && hide());
        cameo.getBoundingClientRect();
      }
      const line = TIPS[n++ % TIPS.length]; say.textContent = ""; bubble = line;
      if (reduce) say.textContent = line;
      else {
        let i = 0;
        (function step() { if (say.textContent !== line.slice(0, i)) return; say.textContent = line.slice(0, ++i); if (i < line.length) setTimeout(step, 26); })();
      }
      cameo.classList.add("show"); clearTimeout(timer); timer = setTimeout(hide, 3000 + line.length * 45);
    });
  });
})();
