// 00: Brij the mascot. Head follows the cursor in 3D, every boop reacts,
// dragging throws him, eight fast boops unlock superstar mode, and the dictation
// modes (listening, transcribing, output, cancel) each get their own face and glow.
// The two atlases come from page-mascot; reduced motion keeps reactions and drops particles.
(() => {
  const stage = document.getElementById("mstage");
  if (!stage) return;

  const $ = id => document.getElementById(id);
  const btn = $("mascot-btn"), tilt = $("mtilt"), squash = $("msquash"), dirEl = $("mdir"), reactEl = $("mreact");
  const inner = $("mstage-inner"), bubble = $("mbubble"), statusEl = $("mstatus"), fill = $("mcombo-fill"), boopsEl = $("mboops");
  const canvas = $("mfx"), spot = $("mspot"), soundBtn = $("msound");
  if (!btn || !tilt || !squash || !inner || !canvas || !bubble || !statusEl) return;

  const toolBtns = [...document.querySelectorAll(".mtools .mtool")].filter(b => b !== soundBtn);
  const modeBtns = [...document.querySelectorAll(".mmodes .mmode")];
  const feed = $("mfeed"), feedK = $("mfeed-k"), feedV = $("mfeed-v"), feedWave = $("mfeed-wave");
  if (feedWave) for (let i = 0; i < 18; i++) {
    const bar = document.createElement("i");
    bar.style.animationDelay = (i * 0.07).toFixed(2) + "s";
    bar.style.animationDuration = (0.7 + (i % 5) * 0.1).toFixed(2) + "s";
    feedWave.append(bar);
  }
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
  const pick = a => a[(Math.random() * a.length) | 0];

  // Reaction cells, in atlas order: blink, heart, sparkle, surprised, starstruck, bashful, sleepy, dizzy, delighted.
  const REACTIONS = { blink: 0, heart: 1, sparkle: 2, surprised: 3, starstruck: 4, bashful: 5, sleepy: 6, dizzy: 7, delighted: 8 };
  // Clockwise from the right, matching atan2 with y pointing down.
  const CLOCKWISE = [5, 8, 7, 6, 3, 0, 1, 2];
  const SECTOR = (Math.PI * 2) / 8;
  const PAYOFFS = ["heart", "sparkle", "starstruck", "bashful", "delighted"];
  const COLORS = ["#7fe3f5", "#b49cff", "#ff9fd8", "#ffe37f", "#ff7a90", "#efe9dd"];
  const STREAK_GOAL = 8, STREAK_MS = 2400, SUPER_MS = 9000;
  const OUTPUT_TEXT = "Users can get an idea and tell them how to improve it.";
  const MODES = {
    idle: { reaction: null, label: "READY", feed: "Super + Alt + W", status: "online · watching your cursor", line: "Ready when you are." },
    listening: { reaction: "blink", label: "YOU · LIVE", feed: "Listening… speak normally", status: "listening · speak normally", line: "I'm listening. Speak normally." },
    thinking: { reaction: "surprised", label: "QIRO · WORKING", feed: "Transcribing and removing fillers…", status: "transcribing · whisper-large-v3", line: "Turning your voice into words…" },
    output: { reaction: "delighted", label: "QIRO · OUTPUT", feed: OUTPUT_TEXT, status: "output · typing where the cursor is", line: `“${OUTPUT_TEXT}”` },
    done: { reaction: "sparkle", label: "DONE", feed: "Typed · cleanup: light · audio deleted", status: "done · typed and logged", line: "Done. Cleaned, typed, and logged." },
    cancelled: { reaction: "dizzy", label: "CANCELLED", feed: "Take dropped · 0 bytes kept", status: "cancelled · take thrown away", line: "Take thrown away. Nothing is kept." }
  };

  const LINES = {
    boop: [
      "Boop! That tickles.",
      "Again? Okay, one more.",
      "I saw that. Do it again.",
      "Certified boop. Ten out of ten.",
      "You have excellent boop technique.",
      "My hair is not a button. But go on.",
      "Boop streak! Keep going."
    ],
    heart: ["Hearts received. Sending them right back.", "Okay, that made my beard blush.", "Love is stored in the boop."],
    sparkle: ["Sparkle mode. Very shiny.", "Three stars? I deserve nine.", "Certified main-character moment."],
    dizzy: ["The room is spinning…", "Two of you? Great. Double boops.", "I'm fine. The floor is just wobbly."],
    random: ["Rolling the mood dice…", "Surprise! I picked this one."],
    sleepy: ["Zzz… still here.", "Five more minutes.", "I'm not sleeping. I'm recharging."],
    wake: ["Oh! I was just resting my eyes.", "I'm up. I'm up.", "You're back. Where were we?"]
  };

  const PICK = {
    heart: ["heart", 1400, "heart", "Hearts received. Sending them right back.", "sending hearts · right back at you"],
    sparkle: ["sparkle", 1400, "sparkle", "Sparkle mode. Very shiny.", "sparkling · main character energy"],
    starstruck: ["starstruck", 1500, "sparkle", "Starstruck. Literally.", "starstruck · five stars"],
    bashful: ["bashful", 1500, "heart", "Oh. Stop it, you.", "bashful · cheeks warm"],
    sleepy: ["sleepy", 1800, "mix", "Five more minutes…", "sleepy · recharging"],
    delighted: ["delighted", 1400, "confetti", "Now THAT is a good mood.", "delighted · big grin"]
  };
  const RANDOM_MOODS = ["heart", "sparkle", "starstruck", "bashful", "delighted", "dizzy"];

  let reaction = null, dirIndex = 4, dirSector = -1, asleep = false, superstar = false, soundOn = true, suppressClick = false;
  let totalBoops = 0, streak = [], reactTimer = 0, reactEndTimer = 0, boopTimer = 0, superTimer = 0, blinkTimer = 0;
  let lastAct = performance.now(), lastSpark = 0, lastLoop = performance.now(), lastTrail = 0;
  let mode = "idle", takeId = 0, typeTimer = 0, talkFxTimer = 0, listenFxTimer = 0;

  const pos = { x: 0, y: 0, vx: 0, vy: 0, rot: 0, mode: null, frames: 0 };
  const drag = { active: false, id: null, sx: 0, sy: 0, px: 0, py: 0, t: 0, offX: 0, offY: 0, moved: false, vx: 0, vy: 0 };
  const tar = { rx: 0, ry: 0, tx: 0, ty: 0 }, cur = { rx: 0, ry: 0, tx: 0, ty: 0 };
  const pointer = { x: innerWidth * 0.5, y: innerHeight * 0.5 };

  const cell = (el, i) => { el.style.backgroundPosition = `${(i % 3) * 50}% ${Math.floor(i / 3) * 50}%`; };
  cell(dirEl, 4); cell(reactEl, 0);

  function say(text) {
    bubble.textContent = text;
    if (!calm) { bubble.classList.remove("pop"); void bubble.offsetWidth; bubble.classList.add("pop"); }
  }
  const setStatus = text => { statusEl.textContent = text; };

  // ---------- sound: tiny synth blips, no audio files ----------
  let audio = null;
  function tone(freq, dur = 0.12, type = "sine", gain = 0.05, slide = 0, delay = 0) {
    if (!soundOn) return;
    try {
      audio = audio || new (window.AudioContext || window.webkitAudioContext)();
      if (audio.state === "suspended") audio.resume();
      const t = audio.currentTime + delay, o = audio.createOscillator(), g = audio.createGain();
      o.type = type; o.frequency.setValueAtTime(freq, t);
      if (slide) o.frequency.exponentialRampToValueAtTime(Math.max(40, freq + slide), t + dur);
      g.gain.setValueAtTime(0.0001, t);
      g.gain.exponentialRampToValueAtTime(gain, t + 0.012);
      g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
      o.connect(g); g.connect(audio.destination); o.start(t); o.stop(t + dur + 0.03);
    } catch (_) { /* audio is optional */ }
  }
  function sound(kind, mul = 1) {
    if (!soundOn) return;
    if (kind === "boop") { tone(240 * mul, 0.14, "sine", 0.06, 120 * mul); tone(480 * mul, 0.08, "triangle", 0.025, 80, 0.02); }
    else if (kind === "heart") { tone(520, 0.16, "sine", 0.04, 180); tone(780, 0.18, "sine", 0.035, 120, 0.08); }
    else if (kind === "sparkle") { [880, 1175, 1568].forEach((f, i) => tone(f, 0.16, "triangle", 0.03, 200, i * 0.06)); }
    else if (kind === "whoosh") { tone(180, 0.28, "sawtooth", 0.025, -90); }
    else if (kind === "star") { [523, 659, 784, 1046, 1318].forEach((f, i) => tone(f, 0.22, "triangle", 0.035, 80, i * 0.07)); }
    else if (kind === "listen") { tone(392, 0.12, "sine", 0.035, 80); tone(523, 0.14, "sine", 0.03, 60, 0.1); }
    else if (kind === "think") { [330, 392, 494].forEach((f, i) => tone(f, 0.12, "triangle", 0.022, 30, i * 0.09)); }
    else if (kind === "output") { [660, 880, 990].forEach((f, i) => tone(f, 0.1, "square", 0.018, 60, i * 0.06)); }
  }

  // ---------- transforms ----------
  function applyTilt() {
    if (calm) { tilt.style.transform = "none"; return; }
    tilt.style.transform = `rotateX(${cur.rx.toFixed(2)}deg) rotateY(${cur.ry.toFixed(2)}deg) translate3d(${cur.tx.toFixed(2)}px,${cur.ty.toFixed(2)}px,0)`;
  }
  function applyInner() {
    inner.style.transform = `translate(-50%,-50%) translate(${pos.x.toFixed(2)}px,${pos.y.toFixed(2)}px) rotate(${pos.rot.toFixed(2)}deg)`;
  }

  // ---------- reactions and status ----------
  function setReaction(name, ms = 0) {
    clearTimeout(reactTimer); clearTimeout(reactEndTimer);
    if (!name) {
      const base = mode !== "idle" && MODES[mode] ? MODES[mode].reaction : null;
      if (base && !asleep) {
        reaction = base; cell(reactEl, REACTIONS[base]);
        reactEl.style.opacity = "1"; dirEl.style.opacity = "0"; stage.dataset.mood = base;
      } else {
        reaction = null; reactEl.style.opacity = "0"; dirEl.style.opacity = "1";
        stage.dataset.mood = superstar ? "superstar" : mode;
      }
      if (!asleep) setStatus(modeStatus());
      return;
    }
    reaction = name; cell(reactEl, REACTIONS[name]);
    reactEl.style.opacity = "1"; dirEl.style.opacity = "0"; stage.dataset.mood = name;
    if (ms > 0) reactEndTimer = setTimeout(() => {
      if (reaction !== name) return;
      setReaction(null);
      if (superstar && mode === "idle" && name !== "delighted" && name !== "blink") setReaction("delighted", 700);
    }, ms);
  }

  function wake() {
    lastAct = performance.now();
    if (!asleep) return;
    asleep = false;
    setReaction(null);
    setStatus(modeStatus());
    say(pick(LINES.wake));
  }

  // ---------- boops and superstar mode ----------
  function registerCombo() {
    const now = Date.now();
    streak = streak.filter(t => now - t < STREAK_MS);
    streak.push(now);
    totalBoops++; boopsEl.textContent = totalBoops;
    if (superstar) { fill.style.width = "100%"; return false; }
    fill.style.width = `${Math.min(100, (streak.length / STREAK_GOAL) * 100)}%`;
    if (streak.length >= STREAK_GOAL) { unlockSuperstar(); return true; }
    return false;
  }
  function unlockSuperstar() {
    superstar = true; streak = []; fill.style.width = "100%";
    stage.classList.add("superstar");
    setStatus("SUPERSTAR MODE · unstoppable");
    say("SUPERSTAR MODE UNLOCKED ✦");
    setReaction("starstruck", 950);
    burst(btnCenter(), 78, "confetti");
    ring(btnCenter(), "#ff9fd8");
    sound("star");
    clearTimeout(superTimer);
    superTimer = setTimeout(endSuperstar, SUPER_MS);
  }
  function endSuperstar() {
    superstar = false; stage.classList.remove("superstar"); streak = []; fill.style.width = "0%";
    setReaction(null);
    if (!asleep) setStatus(modeStatus());
    say("That was fun. Do it again?");
  }

  function bounce() {
    if (calm || !squash.animate) return;
    squash.animate([
      { transform: "scale(1,1)", easing: "ease-in" },
      { transform: "scale(1.10,.86)", offset: 0.18, easing: "ease-out" },
      { transform: "scale(.95,1.08)", offset: 0.45, easing: "ease-in-out" },
      { transform: "scale(1.03,.97)", offset: 0.72, easing: "ease-in-out" },
      { transform: "scale(1,1)" }
    ], { duration: 420, easing: "linear" });
  }
  function spin() {
    if (calm || !squash.animate) return;
    squash.animate([
      { transform: "rotate(0deg) scale(1)" },
      { transform: "rotate(200deg) scale(1.08)", offset: 0.55 },
      { transform: "rotate(360deg) scale(1)" }
    ], { duration: 720, easing: "cubic-bezier(.3,.7,.3,1)" });
  }

  function boop() {
    lastAct = performance.now();
    if (asleep) wake();
    setReaction("blink", 110);
    const unlocked = registerCombo();
    clearTimeout(boopTimer);
    boopTimer = setTimeout(() => {
      if (drag.active || unlocked) return;
      if (!reaction || reaction === "blink") {
        const payoff = superstar ? (Math.random() < 0.5 ? "starstruck" : "delighted") : PAYOFFS[(totalBoops - 1) % PAYOFFS.length];
        setReaction(payoff, 760);
      }
    }, 120);
    bounce();
    burst(btnCenter(), superstar ? 26 : 14, "mix");
    ring(btnCenter(), pick(["#b49cff", "#7fe3f5", "#ff9fd8"]));
    sound("boop", 1 + Math.min(streak.length, STREAK_GOAL) * 0.06);
    if (!unlocked) say(LINES.boop[(totalBoops - 1) % LINES.boop.length]);
  }

  function doAction(act) {
    wake(); lastAct = performance.now();
    if (act === "boop") return boop();
    if (act === "take") return runTake();
    if (act === "random") {
      const mood = pick(RANDOM_MOODS);
      say(pick(LINES.random));
      return doAction(mood);
    }
    if (act === "dizzy") {
      setReaction("dizzy", 1500); spin(); say(pick(LINES.dizzy));
      burst(btnCenter(), 20, "mix"); ring(btnCenter(), "#b49cff"); sound("whoosh");
      setStatus("dizzy · someone stop the room");
      return;
    }
    const spec = PICK[act];
    if (!spec) return;
    const [name, ms, fx, line, stat] = spec;
    setReaction(name, ms); say(line);
    burst(btnCenter(), fx === "confetti" ? 38 : 24, fx);
    ring(btnCenter(), name === "heart" || name === "bashful" ? "#ff9fd8" : "#7fe3f5");
    sound(name === "heart" || name === "bashful" ? "heart" : name === "sparkle" || name === "starstruck" ? "sparkle" : "boop");
    setStatus(stat);
  }

  // ---------- dictation modes: listening, transcribing, output, cancel ----------
  const modeStatus = () => mode !== "idle" && MODES[mode] ? MODES[mode].status : (superstar ? "SUPERSTAR MODE · unstoppable" : "online · watching your cursor");

  function stopModeFx() {
    clearInterval(talkFxTimer); talkFxTimer = 0;
    clearInterval(listenFxTimer); listenFxTimer = 0;
  }
  function clearFeedType() {
    clearInterval(typeTimer); typeTimer = 0;
    if (feedV) feedV.classList.remove("typing");
  }
  function startFeed(next) {
    clearFeedType();
    if (!feed) return;
    const info = MODES[next] || MODES.idle;
    feed.dataset.mode = next;
    if (feedK) feedK.textContent = info.label;
    if (!feedV) return;
    if (next === "output") {
      feedV.textContent = ""; feedV.classList.add("typing");
      let i = 0;
      typeTimer = setInterval(() => {
        if (mode !== "output") { clearFeedType(); return; }
        feedV.textContent = OUTPUT_TEXT.slice(0, ++i);
        if (i >= OUTPUT_TEXT.length) clearFeedType();
      }, 34);
    } else feedV.textContent = info.feed;
  }
  function startModeFx(next) {
    stopModeFx();
    if (calm || !ctx) return;
    if (next === "listening") {
      listenFxTimer = setInterval(() => {
        if (mode !== "listening" || !ctx) return;
        const c = btnCenter(), side = Math.random() < 0.5 ? -1 : 1;
        spawn(c.x + side * (W * 0.24), c.y + (Math.random() - 0.5) * 90, {
          vx: -side * (35 + Math.random() * 50), vy: (Math.random() - 0.5) * 24,
          life: 0.65 + Math.random() * 0.3, size: 2 + Math.random() * 3,
          color: pick(["#ff7a90", "#ff9fd8", "#ffd0a8"]), kind: Math.random() < 0.35 ? "heart" : "dot", grav: 8
        });
      }, 140);
    } else if (next === "output") {
      talkFxTimer = setInterval(() => {
        if (mode !== "output") return;
        if (!calm && squash.animate) squash.animate([
          { transform: "scale(1,1)" }, { transform: "scale(1.02,.98)", offset: 0.35 },
          { transform: "scale(.99,1.02)", offset: 0.7 }, { transform: "scale(1,1)" }
        ], { duration: 360, easing: "ease-in-out" });
        if (ctx && Math.random() < 0.7) {
          const c = btnCenter();
          spawn(c.x + (Math.random() - 0.5) * 46, c.y + 44, {
            vx: (Math.random() - 0.5) * 100, vy: -25 - Math.random() * 45,
            life: 0.5 + Math.random() * 0.25, size: 2 + Math.random() * 3,
            color: pick(["#7fe3f5", "#b49cff", "#efe9dd"]), kind: Math.random() < 0.3 ? "star" : "dot", grav: 45
          });
        }
      }, 360);
    }
  }
  function setMode(next, opts = {}) {
    if (!MODES[next]) next = "idle";
    if (!opts.fromSequence) takeId++;
    mode = next;
    stage.dataset.mode = mode;
    if (asleep && mode !== "idle") asleep = false;
    stopModeFx();
    clearFeedType();
    startFeed(mode);
    startModeFx(mode);
    modeBtns.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.mode === mode && mode !== "idle")));
    lastAct = performance.now();
    if (mode === "idle") {
      setReaction(null);
      setStatus(modeStatus());
      if (!opts.quiet) say("Ready when you are. Press Space, or run a take.");
      return;
    }
    const info = MODES[mode];
    setReaction(info.reaction, 0);
    setStatus(info.status);
    if (!opts.quiet) say(info.line);
    const c = btnCenter();
    if (mode === "listening") { sound("listen"); ring(c, "#ff7a90"); }
    else if (mode === "thinking") { sound("think"); ring(c, "#b49cff"); burst(c, 16, "sparkle"); }
    else if (mode === "output") { sound("output"); ring(c, "#7fe3f5"); burst(c, 22, "sparkle"); }
    else if (mode === "done") { sound("star"); ring(c, "#8ff0b8"); burst(c, 34, "confetti"); }
    else if (mode === "cancelled") {
      sound("whoosh"); ring(c, "#ff9fd8"); burst(c, 12, "mix");
      const id = takeId;
      setTimeout(() => { if (id === takeId && mode === "cancelled") setMode("idle", { fromSequence: true, quiet: true }); }, 1900);
    }
  }
  function runTake() {
    if (asleep) wake();
    const id = ++takeId;
    setMode("listening", { fromSequence: true });
    setTimeout(() => { if (id === takeId) setMode("thinking", { fromSequence: true }); }, 2600);
    setTimeout(() => { if (id === takeId) setMode("output", { fromSequence: true }); }, 4500);
    const doneAt = 4500 + OUTPUT_TEXT.length * 34 + 950;
    setTimeout(() => {
      if (id !== takeId) return;
      setMode("done", { fromSequence: true });
      setTimeout(() => { if (id === takeId) setMode("idle", { fromSequence: true, quiet: true }); }, 2800);
    }, doneAt);
  }
  function pagePulse(name, line, stat) {
    if (drag.active || asleep) return;
    if (mode !== "idle") { bounce(); return; }
    lastAct = performance.now();
    setReaction(name, 1100); say(line); setStatus(stat);
    const c = btnCenter(); burst(c, 12, "mix"); ring(c, pick(["#b49cff", "#7fe3f5", "#ff9fd8"])); sound("boop", 0.9);
  }

  // ---------- particle canvas ----------
  let ctx = null, W = 0, H = 0, fxRunning = false, fxLast = 0;
  const parts = [];
  function resizeFx() {
    const r = stage.getBoundingClientRect();
    W = Math.max(1, r.width); H = Math.max(1, r.height);
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(H * dpr);
    ctx = canvas.getContext("2d");
    if (ctx) ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }
  function btnCenter() {
    const b = btn.getBoundingClientRect(), s = stage.getBoundingClientRect();
    return { x: clamp(b.left - s.left + b.width * 0.5, 20, Math.max(20, W - 20)), y: clamp(b.top - s.top + b.height * 0.42, 20, Math.max(20, H - 20)) };
  }
  function starPath(g, r) {
    g.beginPath();
    for (let i = 0; i < 8; i++) { const a = (i * Math.PI) / 4, rr = i % 2 ? r * 0.36 : r; g.lineTo(Math.cos(a) * rr, Math.sin(a) * rr); }
    g.closePath(); g.fill();
  }
  function heartPath(g, r) {
    g.beginPath(); g.moveTo(0, r * 0.95);
    g.bezierCurveTo(-r * 1.45, -r * 0.05, -r * 0.72, -r * 1.08, 0, -r * 0.36);
    g.bezierCurveTo(r * 0.72, -r * 1.08, r * 1.45, -r * 0.05, 0, r * 0.95);
    g.closePath();
  }
  function spawn(x, y, o) {
    if (calm || !ctx) return;
    parts.push({ x, y, vx: o.vx || 0, vy: o.vy || 0, life: o.life, max: o.life, size: o.size, color: o.color, kind: o.kind || "dot", rot: o.rot || 0, vr: o.vr || 0, grav: o.grav || 0 });
    if (!fxRunning) { fxRunning = true; fxLast = performance.now(); requestAnimationFrame(fxTick); }
  }
  function burst(c, count, kind) {
    if (calm || !ctx) return;
    for (let i = 0; i < count; i++) {
      const a = Math.random() * Math.PI * 2, sp = 70 + Math.random() * (kind === "confetti" ? 430 : 300);
      let k;
      if (kind === "heart") k = Math.random() < 0.78 ? "heart" : "dot";
      else if (kind === "sparkle") k = Math.random() < 0.74 ? "star" : "dot";
      else if (kind === "confetti") k = pick(["star", "heart", "dot", "dot", "ring"]);
      else k = pick(["star", "dot", "dot", "heart"]);
      const up = kind === "confetti" ? 200 : (k === "heart" ? 130 : 70);
      spawn(c.x, c.y, {
        vx: Math.cos(a) * sp, vy: Math.sin(a) * sp - up,
        life: 0.65 + Math.random() * (kind === "confetti" ? 1.15 : 0.75),
        size: k === "ring" ? 8 + Math.random() * 10 : (k === "dot" ? 2 + Math.random() * 4.5 : 5 + Math.random() * 6),
        color: pick(k === "heart" ? ["#ff7a90", "#ff9fd8", "#ffb3c1"] : kind === "sparkle" ? ["#ffe37f", "#7fe3f5", "#efe9dd", "#b49cff"] : COLORS),
        kind: k, rot: Math.random() * Math.PI * 2, vr: (Math.random() - 0.5) * 9,
        grav: k === "heart" ? 120 : k === "star" ? 170 : 230
      });
    }
  }
  function ring(c, color) {
    if (calm || !ctx) return;
    spawn(c.x, c.y, { life: 0.55, size: Math.min(W, H) * 0.13, color: color || "#b49cff", kind: "ring" });
  }
  function trailAt(c) {
    if (calm || !ctx) return;
    spawn(c.x, c.y, {
      vx: (Math.random() - 0.5) * 40, vy: -15 - Math.random() * 30,
      life: 0.45 + Math.random() * 0.3, size: 2 + Math.random() * 2.5,
      color: pick(COLORS), kind: Math.random() < 0.25 ? "star" : "dot",
      rot: Math.random() * 6.3, vr: (Math.random() - 0.5) * 5, grav: 20
    });
  }
  function ambient(now) {
    if (calm || !ctx || !superstar || now - lastSpark < 130) return;
    lastSpark = now;
    const c = btnCenter(), a = Math.random() * Math.PI * 2, r = 60 + Math.random() * 80;
    spawn(clamp(c.x + Math.cos(a) * r, 10, W - 10), clamp(c.y + Math.sin(a) * r, 10, H - 10), {
      vx: (Math.random() - 0.5) * 60, vy: -35 - Math.random() * 60,
      life: 0.8 + Math.random() * 0.6, size: 4 + Math.random() * 5,
      color: pick(["#ffe37f", "#ff9fd8", "#7fe3f5", "#b49cff"]),
      kind: Math.random() < 0.7 ? "star" : "dot", rot: Math.random() * 6.3, vr: (Math.random() - 0.5) * 6, grav: 35
    });
  }
  function fxTick(ms) {
    if (!ctx) { fxRunning = false; return; }
    const dt = Math.min(0.034, Math.max(0.001, (ms - fxLast) / 1000 || 0.016)); fxLast = ms;
    ctx.clearRect(0, 0, W, H);
    for (let i = parts.length - 1; i >= 0; i--) {
      const p = parts[i]; p.life -= dt;
      if (p.life <= 0) { parts.splice(i, 1); continue; }
      p.vy += p.grav * dt; p.x += p.vx * dt; p.y += p.vy * dt; p.rot += p.vr * dt;
      const a = clamp(p.life / p.max);
      ctx.save(); ctx.globalAlpha = a; ctx.translate(p.x, p.y); ctx.rotate(p.rot);
      if (p.kind === "ring") {
        ctx.strokeStyle = p.color; ctx.globalAlpha = a * 0.65; ctx.lineWidth = Math.max(1, 3 * a);
        ctx.beginPath(); ctx.arc(0, 0, p.size * (1 + (1 - a) * 4.2), 0, Math.PI * 2); ctx.stroke();
      } else {
        ctx.fillStyle = p.color; ctx.shadowColor = p.color; ctx.shadowBlur = p.kind === "dot" ? 8 : 14;
        if (p.kind === "star") starPath(ctx, p.size);
        else if (p.kind === "heart") { heartPath(ctx, p.size); ctx.fill(); }
        else { ctx.beginPath(); ctx.arc(0, 0, p.size, 0, Math.PI * 2); ctx.fill(); }
      }
      ctx.restore();
    }
    if (parts.length) requestAnimationFrame(fxTick);
    else { fxRunning = false; ctx.clearRect(0, 0, W, H); }
  }

  // ---------- gaze and 3D head tilt ----------
  const wrap = a => Math.atan2(Math.sin(a), Math.cos(a));
  function setDirection(i) {
    if (i === dirIndex) return;
    dirIndex = i; cell(dirEl, i);
  }
  function aim(x, y) {
    const r = btn.getBoundingClientRect(); if (!r.width) return;
    const dx = x - (r.left + r.width / 2), dy = y - (r.top + r.height / 2), dist = Math.hypot(dx, dy);
    const nx = clamp(dx / 360, -1, 1), ny = clamp(dy / 300, -1, 1);
    tar.rx = -ny * 19; tar.ry = nx * 27; tar.tx = nx * 6; tar.ty = ny * 4;
    if (dist < 66) { dirSector = -1; setDirection(4); return; }
    const a = Math.atan2(dy, dx);
    if (dirSector !== -1 && Math.abs(wrap(a - dirSector * SECTOR)) < SECTOR / 2 + 0.12) return;
    dirSector = (Math.round(a / SECTOR) + 8) % 8;
    setDirection(CLOCKWISE[dirSector]);
  }
  function hoverSpot(e) {
    const r = stage.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) return;
    spot.style.setProperty("--mx", `${(((e.clientX - r.left) / r.width) * 100).toFixed(1)}%`);
    spot.style.setProperty("--my", `${(((e.clientY - r.top) / r.height) * 100).toFixed(1)}%`);
  }

  window.addEventListener("pointermove", e => {
    pointer.x = e.clientX; pointer.y = e.clientY;
    if (drag.active && e.pointerId === drag.id) { onDragMove(e); return; }
    aim(e.clientX, e.clientY); hoverSpot(e);
    const r = stage.getBoundingClientRect();
    if (e.clientX >= r.left && e.clientX <= r.right && e.clientY >= r.top && e.clientY <= r.bottom) {
      lastAct = performance.now();
      if (asleep) wake();
      const now = performance.now();
      if (now - lastTrail > 75) { lastTrail = now; trailAt({ x: e.clientX - r.left, y: e.clientY - r.top }); }
    }
  }, { passive: true });
  document.addEventListener("mouseleave", () => { tar.rx = tar.ry = tar.tx = tar.ty = 0; });

  // ---------- drag, throw, spring home ----------
  function onDragMove(e) {
    const dx = e.clientX - drag.sx, dy = e.clientY - drag.sy, now = performance.now();
    if (!drag.moved && Math.hypot(dx, dy) > 5) {
      drag.moved = true;
      setStatus("dragging · gentle now");
      setReaction("surprised", 0);
      say("Whoa—where are we going?");
    }
    if (!drag.moved) return;
    const dt = Math.max(8, now - drag.t) / 1000;
    drag.vx = clamp((e.clientX - drag.px) / dt, -1600, 1600);
    drag.vy = clamp((e.clientY - drag.py) / dt, -1600, 1600);
    drag.px = e.clientX; drag.py = e.clientY; drag.t = now;
    pos.x = drag.offX + dx; pos.y = drag.offY + dy; pos.vx = drag.vx; pos.vy = drag.vy;
    pos.rot = clamp(pos.x * 0.035 + drag.vx * 0.012, -22, 22);
    applyInner(); lastAct = now;
  }
  btn.addEventListener("pointerdown", e => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    wake();
    drag.active = true; drag.id = e.pointerId; drag.sx = e.clientX; drag.sy = e.clientY;
    drag.px = e.clientX; drag.py = e.clientY; drag.t = performance.now(); drag.vx = drag.vy = 0;
    drag.offX = pos.x; drag.offY = pos.y; drag.moved = false;
    pos.mode = null; pos.vx = pos.vy = 0;
    try { btn.setPointerCapture(e.pointerId); } catch (_) { /* optional */ }
    stage.classList.add("dragging");
    clearTimeout(reactTimer); clearTimeout(reactEndTimer);
  });
  function endDrag(e) {
    if (!drag.active || e.pointerId !== drag.id) return;
    const moved = drag.moved;
    drag.active = false; drag.id = null;
    stage.classList.remove("dragging");
    try { btn.releasePointerCapture(e.pointerId); } catch (_) { /* optional */ }
    if (moved) {
      suppressClick = true; setTimeout(() => { suppressClick = false; }, 420);
      pos.vx = clamp(pos.vx, -1200, 1200); pos.vy = clamp(pos.vy, -1200, 1200);
      pos.mode = "fly"; pos.frames = 0;
      setReaction("dizzy", 1100); say("Wheee!"); setStatus("flying · hold on"); sound("whoosh");
      lastAct = performance.now();
    }
  }
  window.addEventListener("pointerup", endDrag);
  window.addEventListener("pointercancel", endDrag);
  window.addEventListener("blur", () => { if (drag.active) endDrag({ pointerId: drag.id }); });

  btn.addEventListener("click", e => {
    if (suppressClick) { suppressClick = false; e.preventDefault(); return; }
    boop();
  });
  btn.addEventListener("dblclick", () => {
    if (suppressClick) return;
    setReaction("heart", 1400); say(pick(LINES.heart));
    burst(btnCenter(), 34, "heart"); ring(btnCenter(), "#ff9fd8"); sound("heart");
    setStatus("double boop · double hearts");
  });

  toolBtns.forEach(b => b.addEventListener("click", () => doAction(b.dataset.act)));
  modeBtns.forEach(b => b.addEventListener("click", () => {
    const next = b.dataset.mode;
    if (next === mode && next !== "cancelled") setMode("idle");
    else setMode(next);
  }));

  // Brij also reacts to things elsewhere on the page.
  document.addEventListener("click", e => {
    if (!(e.target instanceof Element)) return;
    const t = e.target.closest("button, a, [role=tab]");
    if (!t || t.closest("#mstage,.mfeed,.mtools,.mmodes,.wf,.help,.cameo,.nav .menu,#motion")) return;
    if (t.matches(".copy")) return pagePulse("delighted", "Copied. Clean output, ready to paste.", "copied · clean output");
    if (t.matches(".switch button")) return pagePulse("sparkle", "Good pick. I'm on it.", "switched · watching");
    if (t.matches(".replay")) return pagePulse("surprised", "Replaying the cleanup…", "replaying · fillers removed");
    if (t.matches(".rv-list button")) return pagePulse("heart", "Nice catch. That detail matters.", "history · detail open");
    if (t.matches(".pill")) return pagePulse("starstruck", "Let's get you set up.", "install · one line");
    if (t.matches(".nav a, .textlink")) return pagePulse("sparkle", "On our way.", "jumping · hold on");
    bounce();
  });

  window.addEventListener("brij:mode", e => {
    const d = e.detail || {};
    if (d.source !== "widget" || !d.manual || !MODES[d.mode]) return;
    const r = stage.getBoundingClientRect();
    if (r.bottom < 0 || r.top > innerHeight) return;
    setMode(d.mode);
  });
  window.Brij = { setMode, take: runTake, react: doAction, boop, get mode() { return mode; } };

  soundBtn.addEventListener("click", () => {
    soundOn = !soundOn;
    soundBtn.setAttribute("aria-pressed", String(soundOn));
    soundBtn.textContent = soundOn ? "Sound on" : "Sound off";
    if (soundOn) tone(520, 0.12, "sine", 0.04, 180);
  });

  function physics(dt) {
    if (pos.mode === "fly") {
      pos.x += pos.vx * dt; pos.y += pos.vy * dt;
      const cx = stage.clientWidth / 2, cy = stage.clientHeight * 0.52, r = btn.offsetWidth * 0.32;
      const minX = -(cx - r - 12), maxX = cx - r - 12, minY = -(cy - r - 12), maxY = stage.clientHeight - cy - r - 26;
      let hit = false;
      if (pos.x < minX) { pos.x = minX; pos.vx = Math.abs(pos.vx) * 0.5; hit = true; }
      else if (pos.x > maxX) { pos.x = maxX; pos.vx = -Math.abs(pos.vx) * 0.5; hit = true; }
      if (pos.y < minY) { pos.y = minY; pos.vy = Math.abs(pos.vy) * 0.5; hit = true; }
      else if (pos.y > maxY) { pos.y = maxY; pos.vy = -Math.abs(pos.vy) * 0.5; hit = true; }
      const f = Math.pow(0.15, dt); pos.vx *= f; pos.vy *= f;
      pos.rot = clamp(pos.rot + pos.vx * dt * 0.025, -26, 26);
      if (hit) { sound("boop", 0.7); burst(btnCenter(), 6, "sparkle"); }
      pos.frames++;
      if (Math.hypot(pos.vx, pos.vy) < 130 || pos.frames > 95) { pos.mode = "home"; pos.vx = pos.vy = 0; }
      applyInner();
    } else if (pos.mode === "home") {
      const k = 95, damp = 12;
      pos.vx += (-pos.x * k - pos.vx * damp) * dt; pos.vy += (-pos.y * k - pos.vy * damp) * dt;
      pos.x += pos.vx * dt; pos.y += pos.vy * dt;
      pos.rot *= Math.pow(0.001, dt);
      if (Math.abs(pos.x) < 0.35 && Math.abs(pos.y) < 0.35 && Math.hypot(pos.vx, pos.vy) < 7) {
        pos.x = pos.y = pos.vx = pos.vy = pos.rot = 0; pos.mode = null; pos.frames = 0;
        applyInner();
        if (reaction === "dizzy") setReaction(null);
        if (!asleep) setStatus(modeStatus());
      } else applyInner();
    }
  }

  function scheduleBlink() {
    clearTimeout(blinkTimer);
    blinkTimer = setTimeout(() => {
      if (!asleep && mode === "idle" && !superstar && !drag.active && !reaction && !pos.mode && !document.hidden) setReaction("blink", 130);
      scheduleBlink();
    }, 2600 + Math.random() * 3600);
  }

  function loop(now) {
    const dt = Math.min(0.04, Math.max(0.001, (now - lastLoop) / 1000 || 0.016)); lastLoop = now;
    if (!calm) {
      const k = 1 - Math.exp(-dt * 9);
      cur.rx += (tar.rx - cur.rx) * k; cur.ry += (tar.ry - cur.ry) * k;
      cur.tx += (tar.tx - cur.tx) * k; cur.ty += (tar.ty - cur.ty) * k;
      applyTilt();
    }
    if (!drag.active && pos.mode) physics(dt);
    ambient(now);
    if (!asleep && mode === "idle" && !drag.active && !reaction && !superstar && !pos.mode && now - lastAct > 9000) {
      asleep = true; setReaction("sleepy", 0); setStatus("napping · boop to wake"); say(pick(LINES.sleepy));
    }
    requestAnimationFrame(loop);
  }

  if (window.ResizeObserver) new ResizeObserver(resizeFx).observe(stage);
  addEventListener("resize", resizeFx);
  resizeFx();
  if (calm) tilt.style.transform = "none";
  aim(pointer.x, pointer.y);
  scheduleBlink();
  requestAnimationFrame(loop);
})();
