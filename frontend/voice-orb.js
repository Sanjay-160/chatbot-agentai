"use strict";
/*
 * Animated "energy sphere" and light waves for the voice sheets.
 *
 *   <canvas data-orb="rec">   swirling neon ribbons inside a glass sphere
 *   <canvas data-wave="rec">  flowing light lines along the bottom
 *
 *   VoiceOrb.set(name, state)  state: "recording" | "transcribing" | "speaking" | "idle" (idle stops drawing)
 *   VoiceOrb.level(name, 0..1) live microphone level; without updates the sphere breathes on its own
 */
window.VoiceOrb = (function () {
  const TAU = Math.PI * 2;
  // ribbon colour pairs, in the app's magenta / violet theme with warm and cool accents
  const RIBBONS = [
    { a: "#ff9a3d", b: "#ff4fb8", r: .78, tilt: .9, speed: .55, wob: 3, width: .2 },
    { a: "#e879f9", b: "#c026d3", r: .66, tilt: -.5, speed: -.7, wob: 2, width: .16 },
    { a: "#8b5cf6", b: "#38bdf8", r: .86, tilt: 1.4, speed: .4, wob: 4, width: .14 },
    { a: "#ff5fa2", b: "#a855f7", r: .58, tilt: -1.2, speed: .9, wob: 3, width: .18 },
    { a: "#60a5fa", b: "#e879f9", r: .72, tilt: .3, speed: -.45, wob: 5, width: .12 },
  ];
  const STRANDS = 9, STEPS = 90;
  const sheets = {};   // name -> { state, level, lastLevelAt, raf, t0, orb, wave }

  function fit(canvas) {
    const dpr = Math.min(window.devicePixelRatio || 1, 2);
    const w = canvas.clientWidth, h = canvas.clientHeight;
    if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)) {
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    return { ctx, w, h };
  }

  function energy(s, t) {
    // live mic level when we have one, otherwise a calm synthetic pulse per state
    const live = performance.now() - s.lastLevelAt < 300 ? s.level : null;
    if (live !== null) return .15 + live * .85;
    if (s.state === "speaking") return .35 + .3 * Math.abs(Math.sin(t * 5.2)) * (.6 + .4 * Math.sin(t * 1.7));
    if (s.state === "transcribing") return .25 + .1 * Math.sin(t * 3);
    return .2 + .08 * Math.sin(t * 1.6);
  }

  function drawOrb(canvas, s, t, e) {
    const { ctx, w, h } = fit(canvas);
    const cx = w / 2, cy = h / 2, R = Math.min(w, h) * .36;
    const spin = s.state === "transcribing" ? 2.2 : s.state === "speaking" ? 1.4 : 1;
    ctx.clearRect(0, 0, w, h);

    // outer halo
    let g = ctx.createRadialGradient(cx, cy, R * .6, cx, cy, R * 1.45);
    g.addColorStop(0, `rgba(192, 38, 211, ${.28 + e * .25})`);
    g.addColorStop(1, "rgba(192, 38, 211, 0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, w, h);

    // glass sphere body
    ctx.save();
    ctx.beginPath();
    ctx.arc(cx, cy, R, 0, TAU);
    g = ctx.createRadialGradient(cx, cy, 0, cx, cy, R);
    g.addColorStop(0, `rgba(255, 140, 220, ${.10 + e * .2})`);
    g.addColorStop(.6, "rgba(40, 10, 70, .55)");
    g.addColorStop(1, "rgba(120, 60, 220, .35)");
    ctx.fillStyle = g;
    ctx.fill();
    ctx.clip();

    // ribbons: bundles of thin strands on wobbling, tilted rings, added together for a neon glow
    ctx.globalCompositeOperation = "lighter";
    ctx.lineWidth = 1.15;
    for (let k = 0; k < RIBBONS.length; k++) {
      const rb = RIBBONS[k];
      const rot = t * rb.speed * spin + k * 1.3;
      const tilt = rb.tilt + Math.sin(t * .35 + k) * .35;
      const cosT = Math.cos(tilt), sinT = Math.sin(tilt), cosR = Math.cos(rot), sinR = Math.sin(rot);
      const amp = R * (.08 + e * .22);
      const lg = ctx.createLinearGradient(cx - R, cy - R, cx + R, cy + R);
      lg.addColorStop(0, rb.a);
      lg.addColorStop(1, rb.b);
      ctx.strokeStyle = lg;
      for (let j = 0; j < STRANDS; j++) {
        const off = (j / (STRANDS - 1) - .5) * R * rb.width * (1 + e);
        ctx.globalAlpha = (.10 + .55 * (1 - Math.abs(j / (STRANDS - 1) - .5) * 2)) * (.55 + e * .6);
        ctx.beginPath();
        for (let i = 0; i <= STEPS; i++) {
          const a = (i / STEPS) * TAU;
          const r = R * rb.r + Math.sin(a * rb.wob + t * 1.8 * spin + k) * amp * .35;
          let x = Math.cos(a) * r;
          let y = Math.sin(a) * r * .35 + off + Math.sin(a * 2 + t * 1.3 + k) * amp;
          let z = Math.sin(a) * r;
          // tilt around X, then spin around Y
          const y2 = y * cosT - z * sinT, z2 = y * sinT + z * cosT;
          const x3 = x * cosR + z2 * sinR, z3 = -x * sinR + z2 * cosR;
          const p = 1 / (1 - z3 / (R * 5));            // light perspective
          const px = cx + x3 * p, py = cy + y2 * p;
          i ? ctx.lineTo(px, py) : ctx.moveTo(px, py);
        }
        ctx.stroke();
      }
    }
    ctx.globalAlpha = 1;

    // hot core
    g = ctx.createRadialGradient(cx, cy, 0, cx, cy, R * .55);
    g.addColorStop(0, `rgba(255, 200, 240, ${.18 + e * .35})`);
    g.addColorStop(1, "rgba(255, 200, 240, 0)");
    ctx.fillStyle = g;
    ctx.fillRect(cx - R, cy - R, R * 2, R * 2);
    ctx.globalCompositeOperation = "source-over";
    ctx.restore();

    // rim light and glossy highlight
    ctx.beginPath();
    ctx.arc(cx, cy, R, 0, TAU);
    ctx.strokeStyle = `rgba(230, 180, 255, ${.35 + e * .3})`;
    ctx.lineWidth = 1.5;
    ctx.shadowColor = "rgba(232, 121, 249, .9)";
    ctx.shadowBlur = 18 + e * 22;
    ctx.stroke();
    ctx.shadowBlur = 0;
    ctx.beginPath();
    ctx.arc(cx, cy, R * .9, Math.PI * 1.08, Math.PI * 1.42);
    ctx.strokeStyle = "rgba(255, 255, 255, .35)";
    ctx.lineWidth = 2.5;
    ctx.lineCap = "round";
    ctx.stroke();
  }

  function drawWave(canvas, s, t, e) {
    const { ctx, w, h } = fit(canvas);
    ctx.clearRect(0, 0, w, h);
    ctx.globalCompositeOperation = "lighter";
    const lines = [
      { c: "rgba(232, 121, 249, .9)", f: 1.6, sp: 1.2, a: 1 },
      { c: "rgba(139, 92, 246, .8)", f: 2.3, sp: -0.9, a: .7 },
      { c: "rgba(255, 140, 90, .6)", f: 1.1, sp: .7, a: .55 },
      { c: "rgba(96, 165, 250, .55)", f: 2.9, sp: 1.6, a: .45 },
    ];
    for (const l of lines) {
      ctx.beginPath();
      for (let x = 0; x <= w; x += 4) {
        const u = x / w;
        const env = Math.sin(u * Math.PI);                       // calm at the edges
        const y = h * .55 + Math.sin(u * TAU * l.f + t * l.sp * 2) * h * .32 * env * l.a * (.35 + e);
        x ? ctx.lineTo(x, y) : ctx.moveTo(x, y);
      }
      ctx.strokeStyle = l.c;
      ctx.lineWidth = 1.6;
      ctx.shadowColor = l.c;
      ctx.shadowBlur = 10;
      ctx.stroke();
    }
    ctx.shadowBlur = 0;
    ctx.globalCompositeOperation = "source-over";
  }

  function frame(name) {
    const s = sheets[name];
    if (!s || s.state === "idle") return;
    const t = (performance.now() - s.t0) / 1000;
    const e = energy(s, t);
    if (s.orb) drawOrb(s.orb, s, t, e);
    if (s.wave) drawWave(s.wave, s, t, e);
    s.raf = requestAnimationFrame(() => frame(name));
  }

  function sheet(name) {
    return sheets[name] || (sheets[name] = {
      state: "idle", level: 0, lastLevelAt: 0, raf: 0, t0: performance.now(),
      orb: document.querySelector(`canvas[data-orb="${name}"]`),
      wave: document.querySelector(`canvas[data-wave="${name}"]`),
    });
  }

  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;

  return {
    set(name, state) {
      const s = sheet(name);
      const wasIdle = s.state === "idle";
      s.state = state;
      cancelAnimationFrame(s.raf);
      if (state === "idle") return;
      if (wasIdle) s.t0 = performance.now();
      if (reduced) {   // one still frame
        requestAnimationFrame(() => {
          const e = .3;
          if (s.orb) drawOrb(s.orb, s, 0, e);
          if (s.wave) drawWave(s.wave, s, 0, e);
        });
        return;
      }
      s.raf = requestAnimationFrame(() => frame(name));
    },
    level(name, v) {
      const s = sheet(name);
      s.level = s.level * .6 + Math.max(0, Math.min(1, v)) * .4;   // smooth the meter
      s.lastLevelAt = performance.now();
    },
  };
})();
