# Character: <NAME>

Copy this `_template` folder to `characters/<name>/` for each character. See `STANDARDS.md` in the art-designer skill's `references/` folder.

- **Type:** animated character / real person / animal

## Files (make them in this order)
- [ ] `portrait.png` (1:1): **hero image.** Front head-and-shoulders, neutral expression. Approve this before anything else.
- [ ] `fullbody.png` (9:16): head to shoes, same outfit, generated *from* the portrait
- [ ] `three-quarter.png` (1:1): head and shoulders turned a full 45°
- [ ] `character-sheet.png` (16:9): turnaround, front · ¾ · side · back in one row, same scale
- [ ] `pose-sheet.png` (16:9): the poses it uses in motion (walk, run, reach, sit, land), one row, same scale and proportions, feet on one baseline. Make it from the approved portrait and sheet, and cover every pose the shot list needs
- [ ] `expressions.png` (16:9): neutral, happy, sad, angry, surprised, determined

All of them use a plain light-grey background, flat even lighting, no ground or contact shadow, no props in hand and no text. They are rendered in the film's locked style (`02_references/style/style.md`), so lock the style first.

## Source art
- **Existing drawings or photos** (in `raw/`; a real person's photos go in this folder's `source/`):
- **Keep from them:** (e.g. shape of the ears, hat, colours)
- **Change for the film's style:**

If you have source art of an invented character, attach it as a `ref` on the portrait job and say "Redesign this character in the rendering style below. Keep its shapes, proportions and colours."

A real person (`**Type:** real person`) has no portrait job: put at least two photos of them, each cropped to that person, in `source/`, and make `portrait.png` as a crop of one (art-designer skill, stage 6).

## User notes
Each note the user gives about this character's look, dated and quoted exactly as they wrote it. Never edit, shorten or re-word one. Copy a note in before any rule below is changed.

- <YYYY-MM-DD: "the user's exact words">

## Locked description
The generator reads this quoted (`>`) paragraph into every prompt that uses the character, so keep the `>`. Update it if the hero image differs from what you wrote.

> <name, age, height in cm (from the Size column of the brief; never your choice), build, skin tone, face, eyes, hair length/style/colour, accessories, outfit top to shoes>

## Proportions
Measure the approved `fullbody.png` and write the numbers here, each as a ratio with the pixels it came from. Reviews compare every frame and clip with the reference and these numbers, not with words. Measure again if the image changes.

- **Head height to full body height:** <e.g. 0.4 (240 / 600 px)>
- **Head width to torso width:** <ratio>
- **Ear to head (height):** <ratio>
- **Leg length to body height:** <ratio>
- **Hands, feet to head:** <ratio>
- **Eye line, up from the soles, to full height:** <ratio>
- **Ear or hat tips to full height:** <ratio, or none>

One block per state sheet (a costume piece off, a prop state): repeat the bullets above under a bold label such as **Coat off, from `pose-sheet-coat-off.png`:**, each measured on the sheet where the part is visible (a hat hides the base of what is under it). Keep every block under this heading, as bullets and bold lines, never as a heading of its own.

## Moving
Limits around the reference, not targets. Say what must not change in terms of the ratios above; never write a target ("a small body"), because a model aims at it and overshoots.

- <e.g. head stays at least as tall as the torso in every pose; legs stay as short as on the sheet>
- Each moving part gets a limit as a number in terms of the ratios: <e.g. a lowered arm keeps its length; the hand stays above the knee>. "Not longer" is never the only limit.
- Each rule changed to answer a user note says which note it answers: <e.g. (answers the note of YYYY-MM-DD)>.
- **How far the head turns from the body:** <degrees, e.g. at most 45; the reviewer uses about 45 when this is empty>

## Cannot
Fill this in when you write the locked description. What this body cannot do, and what it does instead. The director, camera and reviewer check every action in the film against it.

- <e.g. has no hands: holds nothing in them (for example, cannot hold a cup); it hugs things to its chest instead>

## Voice
Fill in what applies. A character who never says words (wordless shorts, or a narrator tells their story) still needs their sounds described at the end.

- **Speaks as:** on-screen dialogue / inner monologue / never (a first-person narrator's recorded voice goes in `02_references/voice/narrator.md`)
- **Sample line for testing:**

Omni voices the character inside the take from this description alone: paste the quoted voice into every prompt where this character talks, word for word, so the voice stays the same from clip to clip.

> <age range, gender, accent, timbre, energy, pace>

Non-speaking sounds (squeaks, growls, humming) count as voice too. Describe them here so they stay consistent.

## Never changes
- (e.g., star clip above right ear, round tortoiseshell glasses)
