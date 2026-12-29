# The web visitor model

NETRA's first model reads firewall and network logs, so it never saw the attacks in our own lab, which are web requests. This one does. It watches every visitor to a site and says when one doesn't behave like the ordinary ones.

**It has never been trained on an attack.** It learned only what harmless visits look like, so it can notice an attack nobody wrote a rule for. The price: it says "this is unusual, and here is why", not which attack it is. Naming the attack is the rules' job.

## The exam
New visitors and new attack runs, recorded after the exam's rules were committed, and used once (29 December 2026). A run is one attacker from start to finish. It counts as caught if the alarm goes off even once.

| | the model | the rules | the two together |
|---|---|---|---|
| 8 attack types the rules were written for | 24 of 32 | 28 of 32 | 28 of 32 |
| 8 types built to slip past the rules | **32 of 32** | 12 of 32 | 32 of 32 |
| 7 types written after the model was finished | **24 of 28** | 0 of 28 | 24 of 28 |
| **all attacks** | **80 of 92 (87%)** | 40 of 92 (43%) | 84 of 92 (91%) |
| **harmless visits flagged by mistake** | **8 of 292 (3%)** | 48 of 292 (16%) | 49 of 292 (17%) |

With so few runs, the true shares can be anywhere in these ranges (95% confidence): for the model, 79 to 92% of attacks and 1 to 5% of harmless visits; for the rules, 34 to 54% and 13 to 21%.

**Would one simple number do as well?** No. An alarm on the most refused requests, tuned the same way, caught 43 of 92 attacks and flagged 11 harmless visits. An alarm on the most requests caught 3.

**What it missed.** All 12 misses are three attack types, missed every time:
- **Account takeover:** one sign-in with the right, stolen password. It looks like the owner signing in, and the rules missed it too.
- **Cloud-metadata probe (SSRF):** fewer than five requests, the least the model needs. The rules caught all four.
- **Copying the whole catalogue:** product pages at a calm, even pace, much like the search engine it learned from. The rules missed it too.

**Whom it flagged by mistake.** 6 of 22 offices (many people behind one address), 1 of 30 visits by the phone app, and 1 of 18 people who forgot their password. None of the 160 shoppers and customers, and none of the 62 visits by the search engine, the price feed and the uptime check. The aim was 1 harmless visit in 100; it came out nearer 3.

**The rules' own mistakes.** 35 of the 48 come from one rule, "100 requests in a minute". An office or a busy shopper passes that, because one page of this shop loads dozens of files. Another 12 are people who mistyped a forgotten password five times within a minute.
We corrected the first one after the exam: pictures, scripts, styles and fonts no longer count. Replayed on the same recording, the rules then flag 34 harmless visits, none of them a shopper or customer by this rule, and still catch the same 40 attacks. The table shows the rules as they were on the day.

**How fast.** Fast attacks: within 3 seconds of the first request. Most others: within half a minute. The four that spread their requests out on purpose: after 70 to 94 seconds.

**What it makes of strangers.** Trained without one kind of harmless visitor, it flags nearly all of that kind: 20 of 22 offices, all 29 search-engine visits, 17 of 18 people who forgot their password. So the recording it learns from has to contain every kind of visitor a site really has.

### On the running system
**Real Chrome browsers** ([`ml/web/chrome_check.mjs`](../ml/web/chrome_check.mjs)): a script clicked and typed at a person's pace, and Chrome decided what to ask the shop for. Twenty-five visits: looking around, signing up, reviewing, ordering, mistyping a password, on a laptop or a phone. The live model judged all 25 and flagged none. The highest score was 0.43, where 0.50 raises the alarm. The first exam's model flagged a real Chrome almost at once.

The first 20 of them showed the fault in the rule above: "100 requests in a minute" flagged 5. With the corrected rule, the same requests set off none, and neither did the five visits that came after it.

**Every attack once, live** ([`ml/web/live_check.py`](../ml/web/live_check.py)): all 23 attack types within five minutes, 21 of them at the same time, with 40 ordinary visitors in the shop. The AI raised an alert on 20 of them and missed the same three as in the exam. The rules fired on 10. The fast attacks had their alert 2 to 5 seconds after their first request, most others within half a minute, the four slowest after 48 to 91 seconds. Ordinary visitors used 103 addresses, and none got an AI alert.

**From the alert to a stopped attacker.** Someone guesses discount codes, which no rule covers. The AI's alert came 14 seconds after the first request and opened an incident. "Block" was approved in the dashboard, and 1.2 seconds later the gateway had it in force: the attacker's answers changed from "no such code" to "refused". How that works: [GATEWAY.md](GATEWAY.md).

## How it works
1. A visitor is one address. Every second, the model looks at what each active visitor did in the last five minutes.
2. It turns that into 17 numbers: how many requests, how many refused, how many different accounts tried, how many pages other visitors rarely open, how much was downloaded, and so on ([`ml/web/features.py`](../ml/web/features.py)).
3. It measures how far those numbers are from the harmless visits it learned from.
4. Past the alert line, it raises an alert with the three things that stand out most. The line is the score that 1 in 100 of the harmless visits kept aside for this went over.

Left out on purpose:
- what would only recognise our lab: the name of the browser or tool, the address, the time of day, what the rules said;
- what says how the server is doing rather than the visitor: response times and server errors. The first test showed why.

## How we got here
The exam's rules were written down in [`ml/web/train.py`](../ml/web/train.py) and committed before each exam was recorded. It took three tries to get an exam worth having.

**27 December 2026: a void recording.** The shop ran out of memory and died before the first test recording ended, so we threw it out. Its ordinary visits, and only those, still showed two mistakes: the recorder saved requests twice, and response times made everyone look strange while an attack slowed the shop. Both were fixed.

**29 December 2026: the first real test, and a design mistake.** Trained on 319 ordinary visits:

| flagged | the model | the rules | alarm on "most failures" alone |
|---|---|---|---|
| attacks the rules were written for | 23 of 32 | 28 of 32 | 21 of 32 |
| attacks built to slip past the rules | **32 of 32** | 12 of 32 | 32 of 32 |
| ordinary visits, by mistake | **23 of 232 (10%)** | 2 of 232 | 19 of 232 |
| harmless visitors of a kind it had never seen | **81 of 81** | 24 of 81 | 47 of 81 |

It caught every attack that slips past the rules, but a one-number alarm did too, and it was wrong about 1 in 10 ordinary visits where 1 in 100 was the aim. 19 of those 23 came while a flood made the shop answer everybody with errors, and the errors counted as the visitor's own doing. It also flagged every search engine, every office behind one address and everyone who had forgotten their password, because it had never seen one.

So three things changed: server errors no longer count against a visitor, those three kinds of visitor became part of the training, and this recording became practice material. The exam got a new recording, with five attack types written after the model was finished.

**29 December 2026: the first exam, passed too easily.** 76 of 84 attack runs caught, 7 of 315 harmless visits flagged by mistake. Good numbers, so we looked at the reasons the model gave, and found two flaws in our harmless visitors:
- None of them ever opened an account, wrote a review, tried a discount code or ordered. An attack that did was caught for *where* it went, not for how much it did. A real customer opening an account would have been caught too.
- A real Chrome asks for much that our scripted browsers never asked for: pictures in newer formats, a connection that stays open, "has this changed?" for everything it already has. The model flagged a real Chrome almost at once.

So we recorded a real Chrome going through the shop page by page, made the scripted visitors ask for the same, and gave them those everyday habits. How the model works didn't change, except for one mistake: pictures in the two newest formats weren't counted as pictures. Then we recorded everything again, with two more attack types.

## What these numbers don't say
- **The harmless visitors are scripts we wrote** ([`lab/visitors`](../lab/visitors)): shoppers, customers who mistype passwords and place orders, a phone app, a price feed, an uptime check, a search engine, an office, people who forgot their password. What each page asks for is copied from a real Chrome; what people do, and when, is our guess. Real people are messier, so expect more false alarms on a real site.
- **We chose the 17 numbers knowing most of the attacks.** The model never trained on one, but its designers had them in mind. Only the seven new types are free of that, and we wrote those too.
- **Few runs:** four of each attack type. The ranges next to the results show how much that leaves open.
- **One site.** It knows the lab's shop and nothing else. A new site needs its own recording and training; until then the rules watch it.
- **It needs five requests** before it says anything, so attacks that take fewer stay invisible to it.
- **It judges one address at a time.** An attack spread over hundreds of addresses, each behaving normally, passes.
- **Our attack scripts ask only for what they need,** no pictures and no menus, and that is part of what gives them away. An attacker who drives a real browser at a person's pace would be much harder to notice.

## Do it again
```bash
python ml/web/record.py data/web-recording 1     # 30 minutes: ordinary visitors
python ml/web/record.py data/web-recording 2     # 32 minutes: new visitors, unusual ones too, and 16 attack types, four times each
python ml/web/record.py data/web-recording 3     # 32 minutes: the exam, with seven more attack types
python ml/web/train.py data/web-recording        # train, and compare on the practice attacks
python ml/web/train.py data/web-recording --exam --save    # the exam, and keep the model
```
It needs Docker for the recordings and `pip install -r tests/requirements.txt` for the training. A new recording gives slightly different numbers: ours aren't in the repo (416 MB). Used seeds: 21, 22 and 23 (`--seed`).

On the running lab, `python ml/web/live_check.py` starts every attack once between ordinary visitors and prints what the live service made of them (5 minutes), and `node ml/web/chrome_check.mjs` sends real Chrome browsers (12 minutes).
