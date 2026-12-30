# The NETRA video

[`netra_demo.mp4`](netra_demo.mp4): 1920 × 1080, 30 pictures a second, no sound ([why](#music)). Every scene is drawn by code in [`motion/scene.html`](motion/scene.html), so a sentence or a number can be changed and the video made again.

**Who it is for:** the person who decides at a school, a college or a small company. They have someone for IT, and no security team.
**What they should remember:** NETRA shows which attack comes first, and one click really stops it.

## Scenes

| Seconds | What it says | What you see | Real or drawn |
|---|---|---|---|
| 0 to 6 | They get attacked too. | A hundred blocks for each kind of school. As many are hit as the survey found. | Drawn, real numbers |
| 6 to 12 | Big organisations never look into 42% of their alerts. And a school with one IT person? | A wall of alerts. 42% of them go dark, then all but one. | Drawn, real number |
| 12 to 14 | NETRA. For teams with an IT person and no security team. | An eye opens on the title. *Netra* means eye. | |
| 14 to 20 | **01** It spots attacks no rule covers. It learned only what ordinary visitors do. | 384 visitors, 92 of them attackers. The rules find 40, then the AI finds 80. | Drawn, real counts |
| 20 to 26 | **02** Every attack gets a clock. Ranked by how bad, how sure and how soon. | Three clocks. The one NETRA ranks highest moves to the front. | Drawn, NETRA's own time limits |
| 26 to 33 | **03** You press Block. It really happens. Everyone else still gets in. | Visitors stream to a website. The attacker's are stopped at the gate. The counter runs in real time. | Drawn, measured time |
| 33 to 38 | **04** It fits any website. | The website turns into another one, and only the settings change. | Drawn, real settings |
| 38 to 42 | No security team. No new code. One person decides. | | |
| 42 to 60 | Someone is trying stolen passwords. One works. NETRA explains what happened. It suggests fixes, and says why. One click, and they are blocked. Changed your mind? Undo. | The dashboard, filmed. | The real dashboard with a simulated attack. Cut twice, otherwise at true speed. |
| 60 to 63 | Next time, you’ll know which one comes first. | The wall again. One alert stands out. | Drawn |
| 63 to 67 | We watch the stream. You make the call. | Logo and address. | |

## Where each number comes from

| In the video | Source |
|---|---|
| 73% of secondary schools, 88% of colleges, 98% of universities found a breach or attack within a year | UK government, [Cyber Security Breaches Survey 2025/2026, education institutions](https://www.gov.uk/government/statistics/cyber-security-breaches-survey-20252026/cyber-security-breaches-survey-20252026-education-institutions-findings), 30 April 2026. The survey's words are "further education colleges" and "higher education institutions". |
| 42% of alerts are never looked into | [Microsoft and Omdia](https://www.microsoft.com/en-us/security/blog/2026/02/17/unify-now-or-pay-later-new-research-exposes-the-operational-cost-of-a-fragmented-soc/), 17 February 2026. They asked 300 security professionals in organisations with more than 750 employees. |
| Of 92 attacks, the rules caught 40 and the AI 80. The AI also flagged 8 of 292 harmless visits | The web visitor model's one exam, 29 December 2026: [ML_WEB.md](../ML_WEB.md). The drawing has one block per visit, and the overlap is right too: 36 caught by both, 4 only by the rules, 44 only by the AI, 8 by neither. The rules wrongly flagged 48 harmless visits, which the video does not say. The attacks and visitors were our own scripts. |
| 1.8 seconds from the click to a blocked attacker | Our own measurement on 29 December 2026: 8 approvals on each of two websites, median 1.8 s on both, longest 2.0 s. See [GATEWAY.md](../GATEWAY.md). |
| The clocks: 10, 3 and 15 minutes to act | `windowMin` in [`catalog.ts`](../../frontend/src/data/catalog.ts). These are NETRA's own estimates for data leaving, a flood of requests and scanning. They are not industry figures. The order is what NETRA's ranking rule ([`rank.ts`](../../frontend/src/lib/rank.ts)) gives when it is equally sure of all three: 0.63 for the flood, 0.53 for the data, 0.23 for the scan. |
| The two settings files | [`juice-shop.env`](../../sites/juice-shop.env) and [`forge.env`](../../sites/forge.env), as they are in this repo. The shop's file has one more line that the video leaves out: the addresses never to touch. These two are the only websites tried so far. |
| "Tested with attacks we ran ourselves. What it missed is published too." | What the web visitor model caught and what it missed: [ML_WEB.md](../ML_WEB.md), under "What it missed". |

What the video does not say, because it is not true yet: that a school uses NETRA, or that NETRA acts by itself.

## Music

The soundtrack is *Da Fonk* by Mochakk, ft. Joni (Nervous Records, 2022). The song isn't ours to share, so neither the song nor the version with it is in this repository.

The song plays from 4:47.8, so that its changes meet the scene changes at 14 and 60 seconds. It rises from silence to 80% volume in the first 10 seconds, stays there, and rises to 100% in the last 10. With your own copy of the song as `song.mp3`, this makes the version with music (Git ignores `data/`):

```bash
ffmpeg -i docs/demo/netra_demo.mp4 -ss 287.82 -t 67 -i song.mp3 -map 0:v -map 1:a -c:v copy -c:a aac -b:a 256k -af "asetnsamples=64, volume='0.8*pow(pow(min(t/10,1),2)*(3-2*min(t/10,1)),2) + 0.2*pow(clip((t-57)/10,0,1),2)*(3-2*clip((t-57)/10,0,1))':eval=frame, alimiter=limit=0.94:attack=2:release=40:level=false:latency=true, afade=t=out:st=66.88:d=0.12" -movflags +faststart data/netra_demo_with_music.mp4
```

## Making it again

You need Node, Chrome and ffmpeg. The first line fetches two packages without adding them to the project.

```bash
npm --prefix frontend install --no-save three@0.169.0 puppeteer-core@26.3.0
npm --prefix frontend run dev                                      # the dashboard with simulated traffic; leave it running
node docs/demo/motion/record.mjs data/film                         # films the dashboard: 642 pictures, about 360 MB (Git ignores data/)
node docs/demo/motion/render.mjs docs/demo/netra_demo.mp4 --film data/film
```

`render.mjs … --at 3,9.5` draws only those seconds as pictures, to check a change quickly.
