// Films the dashboard's demo mode (simulated traffic) for scene.html, one frame at a time.
//
//   npm --prefix frontend install --no-save puppeteer-core@26.3.0      once; also needs Chrome
//   npm --prefix frontend run dev                        the dashboard with simulated traffic, on port 5173
//   node docs/demo/motion/record.mjs data/film           writes data/film/f00000.jpg ... and data/film/film.json
//
// The page runs on a clock that this script moves by 1/30 of a second per frame. So the film is sharp and even on any
// computer, and still plays at true speed: one second on the dashboard is one second in the film.
//   --only 3     stop after so many seconds, to try something out
//   --every 20   keep only every 20th frame, for a quick look
import { existsSync } from "node:fs";
import { mkdir, rm, writeFile } from "node:fs/promises";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url)), repo = path.resolve(here, "../../..");
const arg = (name, fallback) => (process.argv.includes(`--${name}`) ? process.argv[process.argv.indexOf(`--${name}`) + 1] : fallback);
const out = path.resolve(process.argv[2] ?? "data/film"), url = arg("url", "http://localhost:5173/live?demo=1");
const puppeteer = createRequire(path.join(process.env.MOTION_MODULES ?? path.join(repo, "frontend"), "package.json"))("puppeteer-core");
const CHROME = [process.env.CHROME, "C:/Program Files/Google/Chrome/Application/chrome.exe", "/usr/bin/google-chrome",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"].find((p) => p && existsSync(p));

const FPS = 30, WIDTH = 1440, HEIGHT = 810, SHARP = 2, EVERY = Number(arg("every", 1));
const START = 6.4, END = 6.4 + Number(arg("only", 21.4));      // seconds after Shift+A, which starts the scripted attack
const ATTACK = "6 addresses";                                  // its row in the list, so that the scene can outline it
// The pointer: be at `to` at second `at`, having left `lead` seconds earlier. Real mouse events, so the page reacts to them.
const POINTER = [
  { at: 18.9, lead: 1.0, from: [1010, 520], to: '[data-tour="fixes"] button', click: true },
  { at: 22.6, lead: 1.1, to: ['[aria-label="At the gateway"]', "Block"], click: true },
  { at: 24.2, lead: 1.0, to: [735, 735] },
  { at: 26.5, lead: 0.9, to: ['[aria-label="At the gateway"]', "Undo all"] },
];

// ---------------------------------------------------------------- the clock, put in place before the page starts
function clock(epoch) {
  const RealDate = Date, later = window.setTimeout.bind(window), timers = new Map(), started = new WeakMap();
  let now = 0, id = 1, frames = new Map();
  window.Date = class extends RealDate { constructor(...a) { if (a.length) super(...a); else super(epoch + now); } static now() { return epoch + now; } };
  performance.now = () => now;
  window.setTimeout = (fn, ms = 0, ...args) => (timers.set(id, { at: now + Math.max(0, Number(ms) || 0), fn, args }), id++);
  window.setInterval = (fn, ms = 0, ...args) => { const every = Math.max(1, Number(ms) || 0); timers.set(id, { at: now + every, every, fn, args }); return id++; };
  window.clearTimeout = window.clearInterval = (i) => void timers.delete(i);
  window.requestAnimationFrame = (fn) => (frames.set(id, fn), id++);
  window.cancelAnimationFrame = (i) => void frames.delete(i);
  const breathe = () => new Promise((ok) => later(ok, 0));     // lets React, which does not use timers, do its work
  window.__step = async (ms) => {
    const end = now + ms;
    for (;;) {
      let key = null, next = null;
      for (const [k, t] of timers) if (t.at <= end && (!next || t.at < next.at)) { next = t; key = k; }
      if (!next) break;
      now = Math.max(now, next.at);
      if (next.every) next.at += next.every; else timers.delete(key);
      try { next.fn(...next.args); } catch (e) { console.error(e); }
    }
    now = end;
    const run = frames; frames = new Map();
    for (const fn of run.values()) { try { fn(now); } catch (e) { console.error(e); } }
    await breathe();
    for (const a of document.getAnimations()) {                  // transitions and keyframes follow the same clock
      if (!started.has(a)) { if (a.playState !== "running") continue; started.set(a, now); a.pause(); }
      const t = now - started.get(a), endTime = Number(a.effect?.getComputedTiming().endTime);
      if (Number.isFinite(endTime) && t >= endTime) a.finish(); else a.currentTime = t;
    }
    await breathe();
  };
}

await rm(out, { recursive: true, force: true }); await mkdir(out, { recursive: true });
const browser = await puppeteer.launch({ executablePath: CHROME, headless: "new", args: ["--hide-scrollbars", "--use-gl=angle", "--use-angle=d3d11", "--ignore-gpu-blocklist", `--force-device-scale-factor=${SHARP}`] });
const problems = new Set();
try {
  const page = await browser.newPage(); await page.setViewport({ width: WIDTH, height: HEIGHT, deviceScaleFactor: SHARP });
  page.on("pageerror", (e) => problems.add(String(e.message ?? e)));
  await page.evaluateOnNewDocument(() => { sessionStorage.setItem("netra.booted", "1"); localStorage.setItem("netra.toured", "1"); });   // no intro, no tour
  await page.evaluateOnNewDocument(clock, new Date("2026-12-29T10:29:30").getTime());
  await page.goto(url, { waitUntil: "load" });
  const step = (ms) => page.evaluate((x) => window.__step(x), ms);
  for (let i = 0; i < 200 && !(await page.$("[data-row]")); i++) { await step(50); await new Promise((r) => setTimeout(r, 30)); }
  if (!(await page.$("[data-row]"))) throw new Error("no incidents on the page: " + [...problems].join(" | "));
  await page.evaluate(() => document.fonts.ready);
  for (let i = 0; i < 90; i++) await step(1000 / FPS);           // the opening animations come to rest
  await page.keyboard.down("Shift"); await page.keyboard.press("A"); await page.keyboard.up("Shift");
  for (let i = 0; i < Math.round(START * FPS); i++) await step(1000 / FPS);

  const middle = (to) => page.evaluate((x) => {
    const el = Array.isArray(x) ? [...document.querySelectorAll(`${x[0]} button`)].find((b) => b.innerText.trim() === x[1]) : document.querySelector(x);
    if (!el) return null; const r = el.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2];
  }, to);
  const cdp = await page.createCDPSession(), frames = [], clicks = [], total = Math.round((END - START) * FPS);
  let at = null; const began = Date.now();
  for (let i = 0; i < total; i++) {
    const t = START + i / FPS;
    for (const p of POINTER) {
      if (t < p.at - p.lead - 1e-6 || p.done) continue;
      if (!p.a) { p.a = p.from ?? at; p.b = typeof p.to[0] === "number" ? p.to : await middle(p.to); if (!p.b) throw new Error(`nothing to point at: ${p.to}`); }
      const k = Math.min(1, (t - (p.at - p.lead)) / p.lead), e = k < 0.5 ? 4 * k ** 3 : 1 - (-2 * k + 2) ** 3 / 2;
      at = [p.a[0] + (p.b[0] - p.a[0]) * e, p.a[1] + (p.b[1] - p.a[1]) * e];
      await page.mouse.move(...at);
      if (k === 1) { p.done = true; if (p.click) { await page.mouse.down(); await page.mouse.up(); clicks.push({ t: Number(t.toFixed(3)), at: at.map(Math.round) }); } }
    }
    await step(1000 / FPS);
    if (i % EVERY) continue;
    const { data } = await cdp.send("Page.captureScreenshot", { format: "jpeg", quality: 94 });
    const file = `f${String(i).padStart(5, "0")}.jpg`; await writeFile(path.join(out, file), Buffer.from(data, "base64"));
    const row = await page.evaluate((text) => {
      const r = [...document.querySelectorAll("[data-row]")].find((x) => x.innerText.includes(text))?.getBoundingClientRect(); return r ? [r.x, r.y, r.width, r.height] : null;
    }, ATTACK);
    const short = (a) => a && a.map((v) => Number(v.toFixed(1)));
    frames.push({ t: Number(t.toFixed(3)), file, mouse: short(at), row: short(row) });
  }
  await writeFile(path.join(out, "film.json"), JSON.stringify({ kind: "demo", width: WIDTH, height: HEIGHT, frames, clicks }));
  console.log(`${total} frames in ${((Date.now() - began) / 1000).toFixed(0)} s; clicks: ${JSON.stringify(clicks)}`);
  console.log("at the gateway:", await page.evaluate(() => document.querySelector('[aria-label="At the gateway"]')?.innerText.replace(/\s+/g, " ") ?? "(nothing)"));
} finally { await browser.close(); }
console.log(problems.size ? "errors on the page: " + [...problems].join(" | ") : "no errors on the page");
