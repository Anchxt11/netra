# What comes next

NETRA works in our lab today. This is how it gets to real institutions, in four steps. Each step ends with a test, and the next one starts when that test is passed. The steps have an order and no dates, because each one depends on what the one before it shows.

## Where NETRA stands
On 29 December 2026:

| works today, and measured | the limit | removed in |
|---|---|---|
| Two very different websites connected, with a settings file each | The gateway and NETRA have to be on the same machine | Step 1 |
| An AI model that caught 80 of 92 attacks and wrongly flagged 8 of 292 harmless visits | It knows one website, and that website's visitors were scripts we wrote | Step 1 |
| A ranked list, the reasons, and three suggested fixes | Somebody has to look at the screen. No message goes out when an incident opens | Step 2 |
| Sign-ins on the website's own page are watched | Sign-ins through Google or Microsoft can't be seen | Step 2 |
| Everything about a website is in one settings file | Somebody has to write it by hand | Step 2 |
| Accounts, roles, and a record of every decision | One institution per NETRA, on one machine | Step 3 |
| Two fixes that really happen, and can be undone | The others are advice for a person | Step 4 |
| Every visitor is judged while they are still there | One address at a time, and only after five requests | Step 4 |

How each of these was measured: [GATEWAY.md](GATEWAY.md), [ML_WEB.md](ML_WEB.md).

## Step 1: one real institution
**Why first.** Every number we have comes from our own lab. What we need to know next is how NETRA behaves among people we didn't invent.

**What it takes**
- An encrypted connection that carries the gateway's lines from the institution to NETRA. Fetching approved fixes already works over a network. Sending the lines doesn't yet.
- Training the AI model on the website's real visitors instead of on our scripts.
- A written agreement about visitors' data: what is kept, for how long, and who can see it. Today NETRA deletes the requests it stored after two days.
- Somebody outside the team who tries to break into NETRA and the gateway before the website depends on them.

**How it runs**
1. NETRA only watches. The rules work from the first day.
2. Once it has seen enough ordinary visits, the AI model is trained on them and starts to speak up.
3. Approving fixes comes last, when the institution's IT person has seen the suggestions for a while and agrees with them.

**Done when** a month of results is published, good or bad: false alarms per day, how many incidents the IT person found useful, the time from alert to decision, and what the gateway adds to a page's loading time.

## Step 2: made for one busy person
**Why.** Somebody who also runs the Wi-Fi and the printers doesn't sit in front of a dashboard.

- **NETRA calls you.** A message on your phone when something needs a decision, with the reason and a link to the button. Quiet days stay quiet. NETRA can already send one to a chat when one of its own parts fails; incidents will take the same road.
- **A setup page instead of a settings file.** You enter the website's address and sign in with a test account, once with the right password and once with a wrong one. NETRA sees which answer means what and fills in the rest.
- **Sign-ins through Google and Microsoft.** NETRA reads their sign-in records, so those accounts are watched too.
- **Plain words everywhere.** Technique numbers and formulas move behind a "details" button, and the dashboard speaks more languages than English.
- **One page a month** that a head teacher or a manager can read: what happened, what was done, what to repair.

**Done when** five people who have never seen NETRA each connect a test website without our help. We publish how long each one took and where they got stuck.

## Step 3: many institutions, one service
**Why.** A school shouldn't have to run a server to be looked after.

- Separate accounts, data and gateway keys for every institution.
- A second machine for everything that matters, so that one can fail. The gateway comes first, because the website depends on it.
- One view for whoever looks after many institutions at once: a school district, a university's IT centre, a local IT company.
- Shared warnings: an address that attacked one institution is marked at the others, if they choose to take part.

**Done when** automated tests prove that no institution can see or change anything of another's, and a machine can be switched off in the middle of an attack without losing an event.

## Step 4: more fixes, better eyes
**Why.** Slowing down and blocking buy time. A small team also needs help with what comes after.

- **More fixes that really happen:** lock one account, make everybody at one address sign in again, close one page until it's repaired. The same rules as today: a person approves, it ends by itself, one button undoes it.
- **An AI that also judges groups of visitors,** for attacks spread over many addresses.
- **It learns from decisions:** what people approved, rejected or undid.
- **The three attacks the model misses today:** one sign-in with a stolen password, attacks of fewer than five requests, and patiently copying a whole catalogue.

**Done when** it passes a new exam, with attacks written by someone outside the team. The target: more than today's 87% of attacks caught, and fewer than 1 in 100 harmless visits flagged.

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
