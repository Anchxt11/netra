// Real Chrome browsers in the lab's shop, and what the web model and the rules make of them.
//
//   make up && make lab
//   npm install --no-save puppeteer-core
//   node ml/web/chrome_check.mjs          (12 minutes; needs Chrome and Docker)
//
// The model learned from visitors we scripted request by request (lab/visitors). Here a script only clicks and types, at
// a person's pace, and Chrome decides what to ask the shop for. Each browser gets an address of its own through a small
// door container, because Docker Desktop gives everyone from outside the same one.
//
//   --visits 20   how many in all        --together 5   how many at the same time
//   --pace 1      1 is a person's pace, 0.2 five times as fast (to try the script itself)
import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import puppeteer from "puppeteer-core";

const arg = (name, fallback) => (process.argv.includes(`--${name}`) ? Number(process.argv[process.argv.indexOf(`--${name}`) + 1]) : fallback);
const VISITS = arg("visits", 20), TOGETHER = arg("together", 5), PACE = arg("pace", 1);
const CHROME = [process.env.CHROME, "C:/Program Files/Google/Chrome/Application/chrome.exe", "/usr/bin/google-chrome",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"].find((p) => p && existsSync(p));
const DOOR = "netra-chrome-door", FIRST = arg("first", 60), PORT = 9001; // the browsers' addresses: 172.30.0.60 and up
const PHONE = "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Mobile Safari/537.36";
const LAPTOP = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36";

const docker = (...args) => execFileSync("docker", args, { encoding: "utf8" });
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const any = (list) => list[Math.floor(Math.random() * list.length)];
/** Mostly a few seconds, sometimes a long pause. */
const think = (median = 5) => wait(1000 * PACE * Math.min(40, median * Math.exp(0.8 * (Math.random() + Math.random() + Math.random() - 1.5) * 2)));

const DOOR_CODE = `
import asyncio, subprocess, sys
first, port, n = map(int, sys.argv[1:])
dev = subprocess.run("ip -o -4 addr show | grep -F '172.30.0.' | awk '{print $2}' | head -1", shell=True, capture_output=True, text=True).stdout.strip()
async def copy(a, b):
    try:
        while data := await a.read(65536):
            b.write(data); await b.drain()
    except OSError: pass
    finally: b.close()
def door(ip):
    async def visitor(r, w):
        try: r2, w2 = await asyncio.open_connection("gateway", 80, local_addr=(ip, 0))
        except OSError: return w.close()
        await asyncio.gather(copy(r, w2), copy(r2, w))
    return visitor
async def main():
    for i in range(n):
        ip = f"172.30.0.{first + i}"
        subprocess.run(["ip", "addr", "add", ip + "/24", "dev", dev], capture_output=True)
        await asyncio.start_server(door(ip), "0.0.0.0", port + i)
    print("open", flush=True)
    await asyncio.Event().wait()
asyncio.run(main())
`;

function openDoor() {
  closeDoor();
  docker("network", "create", DOOR);
  docker("run", "-d", "--name", DOOR, "--network", DOOR, "--cap-add", "NET_ADMIN", "-p", `127.0.0.1:${PORT}-${PORT + VISITS - 1}:${PORT}-${PORT + VISITS - 1}`,
    "--entrypoint", "sh", "netra-benign-user", "-c", `until ip -o -4 addr show | grep -qF 172.30.0.; do sleep 0.2; done; exec python -u -c '${DOOR_CODE.replaceAll("'", "'\\''")}' ${FIRST} ${PORT} ${VISITS}`);
  docker("network", "connect", "--ip", `172.30.0.${FIRST - 1}`, "netra_lab-net", DOOR);
}
function closeDoor() {
  for (const what of [["rm", "-f", DOOR], ["network", "rm", DOOR]]) try { execFileSync("docker", what, { stdio: "ignore" }); } catch { /* there was none */ }
}

/** A person at a browser: what they can do on a page. */
function hands(page, missed) {
  const click = async (name, pick) => {
    const found = await page.evaluate(pick);
    if (!found) missed.push(name);
    await wait(400);
    return found;
  };
  return {
    go: (hash) => page.evaluate((h) => { location.hash = h; }, hash),
    /** Click a button by its words or label, once it's there: a person waits for the page too. */
    press: async (words, nth = 0) => {
      const press = () => page.evaluate((w, n) => {
        const all = [...document.querySelectorAll("button, mat-expansion-panel-header, [role=button], [aria-label]")]
          .filter((e) => e.offsetParent && !e.disabled && new RegExp(w, "i").test(`${e.getAttribute("aria-label") ?? ""} ${e.innerText}`));
        const e = all[n < 0 ? Math.floor(Math.random() * all.length) : n];
        e?.scrollIntoView({ block: "center" });
        e?.click();
        return Boolean(e);
      }, words, nth);
      let ok = await press();
      for (let tries = 0; !ok && tries < 12; tries++) { await wait(500); ok = await press(); }
      if (!ok) missed.push(words);
      await wait(400);
    },
    choose: async () => {
      await page.waitForSelector("mat-radio-button input, input[type=radio]", { timeout: 6000 }).catch(() => null);
      return click("a choice", () => { const e = document.querySelector("mat-radio-button input, input[type=radio]"); e?.click(); return Boolean(e); });
    },
    type: async (selector, text) => {
      const field = await page.waitForSelector(selector, { visible: true, timeout: 6000 }).catch(() => null);
      if (!field) return missed.push(selector);
      await field.click();
      await field.evaluate((e) => e.select()); // so the text replaces what was there
      await field.type(text, { delay: 60 * PACE });
    },
    /** Fill in every visible field of a form by its label. */
    fill: async (answers) => {
      for (const field of await page.$$("input, textarea")) {
        const label = await field.evaluate((e) => (e.offsetParent ? `${e.closest("mat-form-field")?.innerText ?? ""} ${e.placeholder ?? ""}` : ""));
        const text = Object.entries(answers).find(([words]) => new RegExp(words, "i").test(label))?.[1];
        if (text) await field.type(text, { delay: 40 * PACE });
      }
    },
    lastOfEachList: () => page.evaluate(() => document.querySelectorAll("select").forEach((s) => { s.selectedIndex = s.options.length - 1; s.dispatchEvent(new Event("change", { bubbles: true })); })),
  };
}

async function visit(browser, n) {
  const context = await browser.createBrowserContext(), page = await context.newPage(), missed = [], did = [];
  const phone = n % 4 === 3;
  await page.setUserAgent(phone ? PHONE : LAPTOP);
  await page.setViewport(phone ? { width: 412, height: 915, isMobile: true, hasTouch: true, deviceScaleFactor: 2.6 } : { width: 1366, height: 768 });
  await page.evaluateOnNewDocument(() => { document.cookie = "welcomebanner_status=dismiss"; document.cookie = "cookieconsent_status=dismiss"; });
  const me = hands(page, missed);
  const home = `http://127.0.0.1:${PORT + n}/`, password = "Lab-visitor-1";
  let basket = 0;
  const can = {
    product: async () => { await me.go("#/search"); await wait(1200); await me.press("more information about the product", -1); await think(8); await page.keyboard.press("Escape"); },
    search: async () => { await me.go(`#/search?q=${any(["apple", "juice", "lemon", "mug", "shirt"])}`); },
    about: async () => { await me.go("#/about"); },
    photos: async () => { await me.go("#/photo-wall"); },
    contact: async () => { await me.go("#/contact"); },
    privacy: async () => { await me.go("#/privacy-security/privacy-policy"); },
    reload: async () => { await page.reload({ waitUntil: "load" }); },
    signUp: async () => {
      const mail = `chrome${Date.now()}${n}@lab.test`;
      await me.go("#/register"); await think(2);
      await me.type("#emailControl", mail); await me.type("#passwordControl", password); await me.type("#repeatPasswordControl", password);
      await page.evaluate(() => document.querySelector("mat-select")?.click()); await wait(500);
      await page.evaluate(() => document.querySelector("mat-option")?.click()); await wait(300);
      await me.type("#securityAnswerControl", "none"); await me.press("complete the registration|^\\s*register"); await wait(1500);
      await can.signIn(mail);
    },
    signIn: async (mail = `visitor${String(n).padStart(2, "0")}@lab.test`, typos = 0) => {
      await me.go("#/login"); await wait(1000);
      for (let k = 0; k <= typos; k++) {
        await me.type("#email", mail); await me.type("#password", k < typos ? password.slice(0, -1) : password);
        await page.evaluate(() => document.querySelector("#loginButton")?.click()); await think(3);
      }
    },
    add: async () => { await me.go("#/search"); await wait(1200); await me.press("add to basket", -1); basket++; },
    quantity: async () => { await me.go("#/basket"); await wait(1200); await page.evaluate(() => document.querySelectorAll(".mat-column-quantity button, mat-cell.mat-column-quantity button")[1]?.click()); },
    review: async () => {
      await me.go("#/search"); await wait(1200); await me.press("more information about the product", -1); await think(6);
      await me.type("mat-dialog-container textarea", "Tastes fine."); await page.evaluate(() => document.querySelector("mat-dialog-container #submitButton")?.click()); await wait(800); await page.keyboard.press("Escape");
    },
    order: async () => {
      if (!basket) await can.add();
      await me.go("#/basket"); await think(4); await page.evaluate(() => document.querySelector("#checkoutButton")?.click()); await think(2);
      await me.press("^\\s*add new address"); await wait(800);
      await me.fill({ country: "India", mobile: "9876543210", zip: "560001", "^\\s*address": "1 Lab Road", city: "Bengaluru", state: "Karnataka", name: "Lab Visitor" });
      await me.press("submit"); await think(2); await me.choose(); await me.press("continue"); await think(2); await me.choose(); await me.press("continue"); await think(2);
      if (Math.random() < 0.5) { await me.press("coupon"); await me.type("#coupon", "SUMMER2026"); await page.evaluate(() => document.querySelector("#applyCouponButton")?.click()); await think(3); }
      await me.press("add new card"); await wait(600); await me.fill({ "card number": "4111111111111111", name: "Lab Visitor" }); await me.lastOfEachList(); await me.press("submit"); await think(2);
      await me.choose(); await me.press("continue"); await think(3); await me.press("place your order"); await wait(2500);
    },
  };
  const looking = ["product", "product", "product", "search", "about", "photos", "contact", "privacy", "reload"];
  const some = (k) => Array.from({ length: k }, () => any(looking));
  const plans = [
    [...some(7)],
    [...some(2), "signUp", "add", "add", "quantity", ...some(1), "order"],
    [...some(2), "typo", "add", "review", ...some(3)],
    [...some(1), "signUp", "add", "review", "add", ...some(2)],
    [...some(1), "signIn", "add", "add", "quantity", "order", ...some(1)],
  ];
  try {
    await page.goto(home, { waitUntil: "load" });
    for (const what of plans[n % plans.length]) {
      await think();
      await (what === "typo" ? can.signIn(undefined, 1) : can[what]());
      did.push(what);
    }
    await think();
  } catch (e) { missed.push(`stopped: ${e.message.slice(0, 60)}`); }
  await context.close();
  return { address: `172.30.0.${FIRST + n}`, phone, did, missed };
}

const ask = (sql) => docker("exec", "clickhouse", "clickhouse-client", "-q", `${sql} FORMAT JSONEachRow`).split("\n").filter(Boolean).map((l) => JSON.parse(l));

openDoor();
const began = new Date().toISOString().slice(0, 19).replace("T", " ");
const visits = [];
const browser = await puppeteer.launch({ executablePath: CHROME, headless: true });
try {
  await wait(4000);
  for (let from = 0; from < VISITS; from += TOGETHER)
    visits.push(...await Promise.all(Array.from({ length: Math.min(TOGETHER, VISITS - from) }, async (_, i) => { await wait(i * 1500); return visit(browser, from + i); })));
  await wait(6000); // the last lines are still on their way
} finally {
  await browser.close();
  closeDoor();
}
const list = visits.map((v) => `'${v.address}'`).join(",");
const seen = Object.fromEntries(ask(`SELECT ip, count() AS requests, dateDiff('second', min(event_ts), max(event_ts)) AS seconds, arrayStringConcat(groupUniqArrayArray(JSONExtract(rule_hits, 'Array(String)')), ', ') AS rules FROM netra.events WHERE host = 'juice-shop' AND event_ts >= '${began}' AND ip IN (${list}) GROUP BY ip`).map((r) => [r.ip, r]));
const judged = Object.fromEntries(ask(`SELECT src_ip, max(anomaly_score) AS top, max(is_anomaly) AS flagged, argMax(reasons, anomaly_score) AS why FROM netra.ml_scores WHERE model LIKE 'web-%' AND scored_ts >= '${began}' AND src_ip IN (${list}) GROUP BY src_ip`).map((r) => [r.src_ip, r]));
for (const v of visits) {
  const s = seen[v.address], j = judged[v.address];
  console.log(`${v.address} ${v.phone ? "phone " : "laptop"} ${String(s?.requests ?? 0).padStart(4)} requests in ${String(s?.seconds ?? 0).padStart(3)} s  highest score ${j ? j.top.toFixed(2) : "none"} ${Number(j?.flagged) ? `FLAGGED: ${JSON.parse(j.why).map((r) => r.sentence).join("; ")}` : ""}  rules: ${s?.rules || "none"}  ${v.did.join(" ")}${v.missed.length ? `  (not found: ${v.missed.join(", ")})` : ""}`);
}
console.log(`\nreal Chrome visits: ${visits.length}, judged: ${Object.keys(judged).length}, flagged by the model: ${Object.values(judged).filter((j) => Number(j.flagged)).length} (0.50 is the alert line), by a rule: ${Object.values(seen).filter((s) => s.rules).length}`);
