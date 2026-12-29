# The gateway: connecting NETRA to any company's site

NETRA used to watch one site, our own lab. The gateway makes it a module you can put in front of any website, and it is what turns two approved fixes into something that really happens.

It is a **reverse proxy**: a small server that stands in front of the company's site. Visitors talk to it, and it passes their requests on. The site itself doesn't change.

```mermaid
flowchart LR
  V["Visitors<br/>and attackers"] --> G["Gateway<br/>one per site"]
  G --> S["The company's site<br/>unchanged"]
  G -- "one line per request" --> N["NETRA<br/>rules, AI models, dashboard"]
  N -- "suggested fix" --> P["Analyst"]
  P -- "approves" --> N
  G -- "every 2 s: what should be in force?" --> N
```

## What it does
1. **It tells NETRA what happens.** One line per request: address, page, answer, size, time. For a sign-in, the account name and whether it worked. Never the password: what a visitor sends is not written to the log or passed to NETRA.
2. **It carries out two fixes, once a person approved them.**

| fix | what the visitor gets | what the site gets |
|---|---|---|
| **Slow down** | 30 requests at once, then 30 a minute; the rest is answered "too many requests" (429) | only the requests that got through |
| **Block** | "blocked for a while", with a reference number (403) | nothing |

Both are for one address, at one site, for one hour (up to 24 through the API), and can be undone with one click. Everything else on NETRA's fix cards is still advice for a person.

## Rules it follows
- **Nothing without a person.** The recommender suggests, an analyst approves, and the record keeps who, when, what it stopped and who ended it.
- **The gateway asks; NETRA never connects in.** NETRA needs no way into the company's network and no password of the company's servers.
- **See the effect first.** Before approving, the card says how many requests came from that address and how many accounts signed in from there. One address can be a whole office or thousands of phones.
- **The company has the last word.** Addresses on the site's own never-touch list are never slowed or blocked, whatever NETRA says. The gateway itself enforces that, and NETRA refuses the approval with the reason.
- **If NETRA stops, the site keeps running.** Fixes in force stay until their own end time, and no new ones arrive.
- **It understands two orders and nothing else.** Someone who broke into NETRA could block addresses for a while. They couldn't read data, change a page or send visitors elsewhere.

## Measured
On 29 December 2026, on a laptop with everything on it, by [`tools/gateway/live_check.py`](../tools/gateway/live_check.py):

| what | the lab's shop | the second site |
|---|---|---|
| Approved to first refused request, 8 times | 1.8 s, longest 1.9 s | 1.8 s, longest 2.0 s |
| Undone to first answered request, 8 times | 1.7 s, longest 1.9 s | 1.8 s, longest 1.9 s |
| A slowed address asking 20 times a second, in 30 s | 45 of 597 requests got through | 45 of 598 |
| NETRA stopped: a blocked address | 545 of 545 requests still refused, let in 1.0 s after its end time | 545 of 545, 0.9 s |
| NETRA stopped: everyone else | 581 of 581 answered | 580 of 580 |
| Another visitor during all of this | 978 of 978 answered | 974 of 974 |
| One page through the gateway, and without it | 9.8 ms and 9.5 ms | 3.2 ms and 2.4 ms |

Times are medians. Blocking an address on the shop's never-touch list was refused, with the reason.

## Connect another site
Everything particular to a site is in one settings file. NETRA's code isn't touched.

1. Copy [`sites/example.env`](../sites/example.env) to `sites/my-company.env` and fill it in: the site's name, where it runs, where people sign in and which answers mean it worked. Each line is explained in the file.
   With NETRA on the same machine, use `NETRA_URL=http://api:8000` and leave `NETRA_KEY` empty: they share a key by themselves.
2. Build the gateway once and start it next to a running NETRA (`make up`, and `make lab` or `make site2` for the part that reads the lines):
   ```bash
   docker build -t netra-gateway gateway
   docker run -d --name my-company-gateway --env-file sites/my-company.env -p 80:80 \
     --network netra_gateways -v netra_gateway-key:/run/netra:ro -v netra_gateway-logs:/var/log/netra netra-gateway
   ```
   A wrong setting stops it at once, with a sentence that says which one.
   Use a Linux server for a real site. Docker Desktop (Windows, Mac) hides who is visiting: everyone from outside seems to come from Docker's own address. The gateway never touches that address, so a block can't hit everybody by accident, but it can't stop one of them either.
3. Point the site's address at the gateway instead of at the site.

**Proof that it works on something else:** the repo connects two very different applications. The only thing that differs between them is the settings file.

| | the lab's shop | the second site |
|---|---|---|
| application | OWASP Juice Shop | Gitea, a code-hosting tool |
| settings | [`sites/juice-shop.env`](../sites/juice-shop.env) | [`sites/forge.env`](../sites/forge.env) |
| sign-in | JSON, field `email` | web form, field `user_name` |
| a wrong password | answers 401 | answers 200 and shows the form again |
| start it | `make lab` | `make site2` |

On the second site, 18 wrong passwords opened a brute-force incident. The block was in force 1.7 s after it was approved, and stopped 212 requests.

**HTTPS.** Either keep whatever ends HTTPS today in front of the gateway and list it in `TRUSTED_PROXIES`, or give the gateway the certificate. Put it in a folder together with a file `https.conf`, and add `-p 443:443 -v /path/to/the/folder:/etc/nginx/site.d:ro` to the command above:
```nginx
listen 443 ssl;
ssl_certificate     /etc/nginx/site.d/site.crt;
ssl_certificate_key /etc/nginx/site.d/site.key;
if ($scheme = http) {
  return 301 https://$host$request_uri;
}
```

## What it can't do
- **It doesn't repair the hole.** It buys time. The bug in the site still has to be fixed.
- **Slowing down does nothing to a slow attacker.** It allows 30 requests at once and then one every two seconds (the shop's setting). An attacker opening other people's records at less than one a second made 41 requests in the 50 seconds after it was slowed down, and all 41 were answered. Blocking stops those.
- **One approval reaches at most 50 addresses.** With more, the dashboard says how many stay as they are.
- **An attacker can change address.** Then it's a new incident, and a new decision.
- **A block reaches everyone behind that address.** That's why the effect is shown first and every fix ends by itself.
- **The site now depends on the gateway being up.** If it fails, point the address back at the site.
- **An open connection stays open.** A fix counts from the next request.
- **It sees sign-ins on the site's own page only,** not through Google, Microsoft or another sign-in service.
- **Passwords in a page's address are only hidden under common names** (`password`, `token`, `key` and similar). Sites shouldn't put them there.
- **The AI model that watches web visitors knows only the site it was trained on.** A new site runs on the rules until it has a model of its own: [ML_WEB.md](ML_WEB.md).
- **One company per NETRA.** Accounts, data and the gateways' key aren't separated between companies.

**Next, with a real company:** sending the gateway's lines from their network to NETRA over the internet. Fetching approved fixes already works that way, but the lines are read from a shared disk today, so the gateway and NETRA have to be on one machine. It's step 1 of [the plan](FUTURE_PLAN.md).

## How it's built
| part | where |
|---|---|
| The gateway: nginx, plus a small script inside it | [`gateway/`](../gateway) |
| The list of approved fixes, and the safety checks | [`api/app/gateway.py`](../api/app/gateway.py) |
| Request lines to NETRA's events, the same for every site | [`gateway/vector.yaml`](../gateway/vector.yaml), [`normalizer/`](../normalizer) |
| The messages between them | [`contracts/LIVE_API.md`](../contracts/LIVE_API.md), section 4.8 |

Tests: `tests/test_gateway_container.py` runs the real gateway between a stand-in site and a stand-in NETRA (needs Docker), `tests/test_api_gateway.py` runs NETRA's side on a real Postgres.

## Why this way
We looked at how companies that do this for a living solve it, and copied the parts that fit:

- Detection and enforcement kept apart, with the proxy fetching its decisions: [CrowdSec](https://docs.crowdsec.net/u/bouncers/nginx).
- A reverse proxy needs no change to the site's code: [Fastly](https://www.fastly.com/documentation/guides/next-gen-waf/deployment-types/reverse-proxy-deployment/about-reverse-proxy-deployment).
- One address can be thousands of people, so slow down before blocking: [Cloudflare](https://blog.cloudflare.com/detecting-cgn-to-reduce-collateral-damage/).
- See what a rule would do before switching it on: [AWS](https://docs.aws.amazon.com/waf/latest/developerguide/web-acl-testing.html).
- Learn each site's own traffic first: [open-appsec](https://docs.openappsec.io).
- A fix in front of the site doesn't replace fixing the site: [OWASP](https://cheatsheetseries.owasp.org/cheatsheets/Virtual_Patching_Cheat_Sheet.html).
