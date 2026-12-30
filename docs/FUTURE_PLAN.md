# What comes next

NETRA won its hackathon as a prototype, and it works in our lab today. With proper infrastructure and resources behind it, NETRA will protect real institutions. This is how it gets there, in four steps. Each step ends with a test, and the next one starts when that test is passed. The steps have an order and no dates, because each one depends on what the one before it shows.

## What NETRA does today, and what it will do
As of 29 December 2026:

| today, measured in our lab | with proper infrastructure and resources, NETRA will | step |
|---|---|---|
| It watches two very different websites, each connected with one settings file, on the same machine as NETRA | watch websites anywhere, over an encrypted connection | 1 |
| Its AI model caught 80 of 92 attacks and wrongly flagged 8 of 292 harmless visits, on one website, with visitors we scripted | learn from the real visitors of every website it protects | 1 |
| It shows a ranked list, the reasons, and three suggested fixes | send a message to your phone when something needs you | 2 |
| It watches sign-ins on the website's own page | watch sign-ins through Google and Microsoft too | 2 |
| It gets to know a website from a settings file, written by hand | fill in that file by itself, from a setup page | 2 |
| It has accounts, roles, and a record of every decision, for one institution | look after many institutions at once, each with its own accounts, data and keys | 3 |
| If it stops, the website keeps running | keep going when any one machine fails, the gateway's included | 3 |
| It carries out two fixes and can undo them, for up to 50 addresses at a time | carry out more fixes, and stop bigger attacks with one approval | 4 |
| It judges every visitor while they are still there, one address at a time, from the fifth request on | judge whole groups of visitors, and notice attacks that take a single request | 4 |
| Its network model found all 577 incidents in Cisco firewall logs, and 93% of the lines it flagged weren't malicious | read AWS logs too, with fewer false alarms | 4 |

How each of these was measured: [GATEWAY.md](GATEWAY.md), [ML_WEB.md](ML_WEB.md), [ML_EVAL.md](ML_EVAL.md).

## Step 1: one real institution
**Why first.** Every number we have comes from our own lab. The next ones will come from people we didn't invent.

**What it takes**
- An encrypted connection will carry the gateway's lines from the institution to NETRA, so that the two can run in different places. Fetching approved fixes already works that way.
- The AI model will learn from the website's real visitors instead of from our scripts.
- A written agreement will say which data about visitors is kept, for how long, and who can see it. Today NETRA deletes the requests it stored after two days.
- Somebody outside the team will try to break into NETRA and the gateway before the website depends on them.

**How it runs**
1. At first, NETRA only watches. The rules work from the first day.
2. Once it has seen enough ordinary visits, the AI model is trained on them and starts to speak up.
3. Approving fixes comes last, when the institution's IT person has seen the suggestions for a while and agrees with them.

**Done when** a month of results is published, good or bad: false alarms per day, how many incidents the IT person found useful, the time from alert to decision, and what the gateway adds to a page's loading time.

## Step 2: made for one busy person
**Why.** Somebody who also runs the Wi-Fi and the printers doesn't sit in front of a dashboard.

- **NETRA will call you.** A message on your phone when something needs a decision, with the reason and a link to the button. Quiet days stay quiet. NETRA can already send one to a chat when one of its own parts fails; incidents will take the same road.
- **A setup page will replace the settings file.** You'll enter the website's address and sign in with a test account, once with the right password and once with a wrong one. NETRA will see which answer means what, and fill in the rest.
- **Sign-ins through Google and Microsoft will be watched too.** NETRA will read their sign-in records.
- **Plain words everywhere.** Technique numbers and formulas will move behind a "details" button, and the dashboard will speak more languages than English.
- **One page a month** that a head teacher or a manager can read: what happened, what was done, what to repair.

**Done when** five people who have never seen NETRA each connect a test website without our help. We'll publish how long each one took and where they got stuck.

## Step 3: many institutions, one service
**Why.** A school shouldn't have to run a server to be looked after.

- Every institution will have its own accounts, data and gateway keys.
- Everything that matters will run on a second machine as well, so that one can fail. The gateway comes first, because the website depends on it.
- Whoever looks after many institutions will see them all in one view: a school district, a university's IT centre, a local IT company.
- Institutions that want to take part will warn each other: an address that attacked one of them is marked at the others.

**Done when** automated tests prove that no institution can see or change anything of another's, and a machine can be switched off in the middle of an attack without losing an event.

## Step 4: more fixes, better eyes
**Why.** Slowing down and blocking buy time. A small team also needs help with what comes after.

- **More fixes that really happen:** lock one account, make everybody at one address sign in again, end connections that are already open, close one page until it's repaired. The same rules as today: a person approves, it ends by itself, one button undoes it.
- **"Slow down" will fit the attacker's pace,** so that it stops patient attackers too. Today "Block" does that.
- **The AI will judge groups of visitors,** for attacks spread over many addresses or moving from one to the next. One approval will cover the whole group.
- **It will catch the three attacks it misses today:** one sign-in with a stolen password, attacks of fewer than five requests, and patiently copying a whole catalogue.
- **The network model will read AWS logs too.** On those it does no better than chance today, so it will be trained again, on more of them.
- **NETRA will learn from decisions:** what people approved, rejected or undid, and how much time they really had. Today the time left is our own estimate.
- **Security professionals will rate its suggestions.** So far we compare them with public knowledge bases.

**Done when** it passes a new exam, with attacks written by someone outside the team, among them attackers who use a real browser at a person's pace. The target: more than today's 87% of attacks caught, and fewer than 1 in 100 harmless visits flagged.

## What could go wrong
| risk | what we do about it |
|---|---|
| Real people behave differently from our scripts, and there are more false alarms | Step 1 starts by watching only, and publishes the false alarms |
| The gateway stands in front of the website: if it fails, nobody gets through | It's small and separate from NETRA. Pointing the website's address back takes it out again. Step 3 adds a second one |
| A block hits everybody behind one address, such as a whole school | The effect is shown before anyone approves, a fix ends by itself, and the institution's own list is never touched |
| Visitors' addresses can count as personal data | Little is kept, for a short time, by written agreement. The password somebody types never reaches NETRA |
| Somebody attacks NETRA itself | It can't read or change the website, and an outside tester looks for holes before step 1 goes live |

## What stays the same in every step
- A person decides.
- The website isn't changed.
- Every number we publish comes from a run we can show, the bad ones too.
