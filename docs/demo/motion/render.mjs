// Renders scene.html frame by frame in headless Chrome and joins the frames with ffmpeg.
//
//   npm --prefix frontend install --no-save three@0.169.0 puppeteer-core@26.3.0      once; also needs Chrome and ffmpeg
//   node docs/demo/motion/render.mjs out.mp4              the whole video
//   node docs/demo/motion/render.mjs out.mp4 --at 3,9.5   only these seconds, as pictures next to out.mp4
//
//   --film DIR      what record.mjs filmed. Default: data/film. Without it the dashboard scene stays empty.
//   --workers 3     how many browsers draw at the same time
//   --from 10 --to 20   only a part
//   --crf 26        ffmpeg's quality: lower is better and bigger
//   --keep          leave the single pictures there, to try other ffmpeg settings
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url)), repo = path.resolve(here, "../../..");
const arg = (name, fallback) => (process.argv.includes(`--${name}`) ? process.argv[process.argv.indexOf(`--${name}`) + 1] : fallback);
const out = path.resolve(process.argv[2] ?? "netra_demo.mp4"), at = arg("at"), workers = Number(arg("workers", 3)), film = path.resolve(arg("film", "data/film"));
// packages come from frontend/node_modules, or from the folder in MOTION_MODULES
const need = createRequire(path.join(process.env.MOTION_MODULES ?? path.join(repo, "frontend"), "package.json"));
const puppeteer = need("puppeteer-core"), three = path.dirname(need.resolve("three"));
const CHROME = [process.env.CHROME, "C:/Program Files/Google/Chrome/Application/chrome.exe", "/usr/bin/google-chrome",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"].find((p) => p && existsSync(p));

const fonts = path.join(repo, "frontend/node_modules");
const FILES = {
  "/fonts/geist.woff2": `${fonts}/@fontsource-variable/geist/files/geist-latin-wght-normal.woff2`,
  "/fonts/geist-mono.woff2": `${fonts}/@fontsource-variable/geist-mono/files/geist-mono-latin-wght-normal.woff2`,
  "/fonts/michroma.woff2": `${fonts}/@fontsource/michroma/files/michroma-latin-400-normal.woff2`,
  "/brand/netra-mark.png": `${repo}/frontend/public/brand/netra-mark.png`,
  "/": `${here}/scene.html`,
};
const FOLDERS = { "/three/": three, "/film/": film };
const TYPES = { ".html": "text/html", ".js": "text/javascript", ".json": "application/json", ".woff2": "font/woff2", ".png": "image/png", ".jpg": "image/jpeg" };
const server = createServer(async (req, res) => {
  const url = decodeURIComponent(new URL(req.url, "http://x").pathname), folder = Object.keys(FOLDERS).find((p) => url.startsWith(p));
  const file = FILES[url] ?? (folder && path.join(FOLDERS[folder], path.normalize(url.slice(folder.length)).replace(/^(\.\.[/\\])+/, "")));
  const body = file ? await readFile(file).catch(() => null) : null;
  if (!body) return res.writeHead(404).end();
  res.writeHead(200, { "content-type": TYPES[path.extname(file)] ?? "application/octet-stream" }).end(body);
});
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));

const errors = new Set();
async function open() {
  const browser = await puppeteer.launch({ executablePath: CHROME, headless: "new", args: ["--hide-scrollbars", "--use-gl=angle", "--use-angle=d3d11", "--ignore-gpu-blocklist"] });
  const page = await browser.newPage(); await page.setViewport({ width: 1920, height: 1080 });
  page.on("pageerror", (e) => errors.add(String(e.message ?? e)));
  page.on("console", (m) => m.type() === "error" && !/404/.test(m.text()) && errors.add(m.text()));
  await page.goto(`http://127.0.0.1:${server.address().port}/`);
  await page.waitForFunction("window.ready === true", { timeout: 60000 }).catch(() => { throw new Error("the page did not get ready: " + [...errors].join(" | ")); });
  const cdp = await page.createCDPSession();
  const shot = async (t, file) => { await page.evaluate((s) => window.renderAt(s), t); const { data } = await cdp.send("Page.captureScreenshot", { format: "png", optimizeForSpeed: true }); await writeFile(file, Buffer.from(data, "base64")); };
  return { browser, page, shot };
}

await mkdir(path.dirname(out), { recursive: true });
const began = Date.now();
try {
  if (at) {
    const { browser, page, shot } = await open();
    for (const t of at.split(",").map(Number)) await shot(t, out.replace(/\.mp4$/, `_${String(t.toFixed(2)).padStart(6, "0")}.png`));
    console.log("length", await page.evaluate(() => window.DURATION.toFixed(2)), "s; scenes", await page.evaluate(() => JSON.stringify(window.T))); await browser.close();
  } else {
    const first = await open(), { DURATION, FPS } = await first.page.evaluate(() => ({ DURATION: window.DURATION, FPS: window.FPS }));
    const a = Math.round(Number(arg("from", 0)) * FPS), b = Math.round(Number(arg("to", DURATION)) * FPS), dir = out.replace(/\.mp4$/, "_frames");
    await rm(dir, { recursive: true, force: true }); await mkdir(dir, { recursive: true });
    let next = a;
    await Promise.all(Array.from({ length: workers }, async (_, i) => {
      const { browser, shot } = i ? await open() : first;
      while (next < b) { const f = next++; await shot(f / FPS, path.join(dir, `f${String(f - a).padStart(5, "0")}.png`)); }
      await browser.close();
    }));
    console.log(`${b - a} frames in ${((Date.now() - began) / 1000).toFixed(0)} s`);
    const r = spawnSync("ffmpeg", ["-y", "-loglevel", "error", "-framerate", String(FPS), "-i", path.join(dir, "f%05d.png"), 
      // the colours of HD video, and saying so in the file: without this, players show NETRA's rust too bright
      "-vf", "scale=in_range=full:out_range=tv:out_color_matrix=bt709:flags=accurate_rnd+full_chroma_int,setparams=range=tv:colorspace=bt709:color_primaries=bt709:color_trc=bt709",
      "-c:v", "libx264", "-crf", String(arg("crf", 26)), "-preset", "slow", "-tune", "animation", "-x264-params", "aq-mode=3", "-pix_fmt", "yuv420p", "-movflags", "+faststart", out], { stdio: "inherit" });
    if (r.status !== 0) throw new Error("ffmpeg failed");
    if (!process.argv.includes("--keep")) await rm(dir, { recursive: true, force: true });
    console.log("wrote", out);
  }
} finally { server.close(); }
if (errors.size) { console.error("errors on the page:", [...errors].join(" | ")); process.exitCode = 1; } else console.log("no errors on the page");
