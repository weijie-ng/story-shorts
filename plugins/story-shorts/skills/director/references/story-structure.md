# Story structure for shorts

How to shape a story that fits in 15–90 seconds of vertical or widescreen video, and how to cut a longer story down to that size. Record the result in `01_story/brief.md`, then split it into shots in `01_story/shot-list.md`.

## Contents

- Length and budgets
- The spine
- Beat templates
- Hooks: the first 1–3 seconds
- Cutting a long story down
- Endings
- Telling it in pictures (rules for AI clips)
- Retention and finishing
- Sources

## Length and budgets

| Length | Clips (5–8s each) | Narration words (if narrated) | What fits |
|---|---|---|---|
| 15–20s | 2–4 | 25–40 | One moment, one turn |
| 30s | 4–6 | 50–70 | Setup, turn, payoff |
| 45–60s | 7–10 | 90–140 | A full mini-arc |
| 60–90s | 10–15 | 140–200 | A mini-arc plus one set piece (a chase, a storm) |

- Word counts assume about 2–2.5 spoken words per second, with silences left in (`narration-styles.md`).
- Every clip costs several takes, so the shot count is also your budget.
- Omni clips run <!-- models:begin restyle-clip-length -->3 to 15 s<!-- models:end restyle-clip-length --> (<!-- models:begin two-frame-length gemini-omni-1.2-flash -->3 to 10 s<!-- models:end two-frame-length gemini-omni-1.2-flash --> for a shot with both a start and an end frame). In a narrated film the recorded narration sets each shot's length (stage 4), so a line longer than one clip means two shots.
- **Platform limits:** YouTube Shorts allows up to 3 minutes (since October 2024). TikTok and Instagram allow longer uploads, but Instagram reportedly doesn't recommend Reels over 3 minutes to new audiences. These figures come from third-party guides ([Piktochart](https://piktochart.com/blog/how-long-youtube-shorts/), [Reap](https://reap.video/blog/best-video-length-youtube-shorts-reels-tiktok)), so check the upload screen on the account you post from.

## The spine

Every story, however short, needs five things:

1. **Someone** we care about within seconds.
2. **A want.** Something they're trying to do.
3. **An obstacle** that makes it hard.
4. **A choice** that shows who they are. This is the heart of the story.
5. **A result** that pays off the want, or changes it.

Write it as the logline in `brief.md`: *<character> wants <goal>, but <obstacle>, so <choice>.* If you can't fill that sentence in, the short isn't ready to generate.

## Beat templates

**30 seconds: three beats**
| Time | Beat |
|---|---|
| 0–3s | Hook: the most striking image or question |
| 3–20s | Turn: the obstacle hits and the character chooses |
| 20–30s | Payoff and a closing image |

**60 seconds: six beats**
| Time | Beat | Clips |
|---|---|---|
| 0–3s | Hook | 1 |
| 3–10s | Setup: who they are, what they want, the key object | 1–2 |
| 10–18s | Inciting incident: the thing that starts the story | 1–2 |
| 18–38s | Escalation: the obstacle grows, the set piece | 2–3 |
| 38–50s | Low point and choice | 1–2 |
| 50–60s | Payoff and closing image | 1–2 |

**45 seconds, storytime format** ([FluxNote](https://fluxnote.io/guides/youtube-shorts-storytelling-format-2026)): Hook 5s · Context 10s · Conflict 15s · Resolution 10s · Takeaway 5s. Lead with the dramatic moment, not the beginning.

**Story spine** (Kenn Adams' improv structure, popularised by Pixar's Emma Coats). It's a good first draft for any length: *Once upon a time… Every day… One day… Because of that… Because of that… Until finally… And ever since then…*

## Hooks: the first 1–3 seconds

- **Open on motion or something wrong.** A glow inside a locked trunk is a hook. A slow establishing shot of a house is not.
- **Start late.** Open at the moment of highest tension and rewind if you must ("Start with the dramatic moment, not the beginning", FluxNote).
- **Pose a question, don't answer it.** Keep the resolution hidden until the end. A spoiled hook gives viewers no reason to stay.
- **No logos, title cards or slow fades up front.**
- In a narrated short, the first line is part of the hook. In a wordless one, the first sound is.

## Cutting a long story down

Most source stories, such as a page of prose in `raw/`, hold far more than 60 seconds. To cut one down:

1. **Write the spine in one sentence.** Anything that doesn't serve it is a candidate to cut.
2. **List every event**, then mark each one **Keep**, **Merge**, **Cut** or **Show instead of tell**.
3. **Find the object that carries the emotion.** Award winners hang the whole film on one: the bun in *Bao*, the hair in *Hair Love*, the paper planes in *Paperman* ([award-winning shorts](award-winning-shorts.md#patterns)). Introduce it in the first 10 seconds, put it in danger in the middle, and transform it at the end.
4. **Cut locations.** Each one needs its own references (establishing view, floor plan, reverse angle). Use 2–3 locations at most for a 60s short.
5. **Cut characters who don't change the outcome.** A crowd that "smiles" can be one shot, or a line of narration.
6. **Keep one set piece** and cut it to its 3–4 best shots.
7. **Turn exposition into an image or one narrated line.** Backstory such as "a gift from her grandmother" is one line of narration, or a two-second flashback in an accent style.
8. **End on an echo of the opening.** Same framing, changed situation.

## Endings

| Ending | How it works | Good for |
|---|---|---|
| **Echo / bookend** | The last shot mirrors the first, but something has changed | Emotional stories |
| **Loop** | The last shot or line flows straight into the first | Replays, comedy, mystery |
| **Twist** | A last-second reveal recontextualises everything | Mystery, horror, comedy |
| **Emotional button** | One small gesture after the climax: a smile, a breath, a beat of silence | Warm stories |
| **Takeaway line** | A specific last line. "Viewers remember the last thing you said", and specific beats generic (FluxNote) | Storytime, narrated |

## Telling it in pictures (rules for AI clips)

- **One action per clip.** Two actions in one prompt means one of them gets dropped or merged.
- **Establish the place once** with a wide shot, then go closer. Use the location's floor-plan cameras (`STANDARDS.md` in the art-designer skill).
- **Keep screen direction.** If the journey goes left to right, every travelling shot does. Don't cross the line between two characters facing each other (the 180° rule).
- **Emotion in close-ups, action in wides.** A reaction shot after every big event tells the viewer how to feel.
- **Every shot changes something.** If nothing changes, cut it.
- **Plan colour in a colour script** (stage 5). One key for each beat or scene, for example warm, then cold and dark at the low point, then warm again. A change of key says that the story changed, so give each one a reason. The director skill has the format. A restricted palette with one accent colour is a recurring award-winner device (*Paperman*, *If Anything Happens I Love You*).
- **Repeat key framings.** It helps continuity, and repeated images let time pass without words (*Father and Daughter*).

## Retention and finishing

- **Cut dead air.** Start the first clip mid-motion. Trim the half-second of stillness that generated clips often begin and end with.
- **Read the retention graph.** A dip means confusion, delay or lost interest. Don't build a format on one outlier ([Magic Hour](https://magichour.ai/blog/faceless-youtube-channels)).
- **Captions:** burn them in for narrated shorts, in one consistent font and style across the channel ([OpusClip](https://www.opus.pro/blog/faceless-creator-playbook-2026)).
- **Safe zones on a vertical 1080×1920 frame** (for 16:9 and the 2.39 letterbox, see the composition skill's film shapes): keep captions and key action clear of roughly the bottom 300–350 px, the right 120–160 px and the top 120 px, where the platform's buttons and text sit. These are third-party estimates ([Kapwing](https://www.kapwing.com/video-editor/youtube-shorts/safe-zone), [Reap](https://reap.video/blog/short-form-video-safe-zones)), so check against a current overlay before publishing.
- **Series:** a recurring character with a fixed look and voice builds an audience faster than one-offs, and your reference sheets pay for themselves again.

## Sources
- [YouTube Shorts storytelling format 2026, FluxNote](https://fluxnote.io/guides/youtube-shorts-storytelling-format-2026)
- [Faceless YouTube channels, Magic Hour](https://magichour.ai/blog/faceless-youtube-channels)
- [The faceless creator playbook, OpusClip](https://www.opus.pro/blog/faceless-creator-playbook-2026)
- [How long should YouTube Shorts be, Piktochart](https://piktochart.com/blog/how-long-youtube-shorts/)
- [Best video length for Shorts, Reels and TikTok, Reap](https://reap.video/blog/best-video-length-youtube-shorts-reels-tiktok)
- [YouTube Shorts safe zones, Kapwing](https://www.kapwing.com/video-editor/youtube-shorts/safe-zone) · [Short-form safe zones, Reap](https://reap.video/blog/short-form-video-safe-zones)
- Film facts: see [`award-winning-shorts.md`](award-winning-shorts.md#sources).
