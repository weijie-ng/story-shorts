---
name: storycraft
description: Story craft for 30 to 90 second AI short films, drawn from Disney, Pixar (Emma Coats's 22 rules) and DreamWorks practice. Covers the logline, the story spine, what the character wants versus needs, theme and stakes, a beat sheet with a pacing budget, a setup and payoff audit, and the narration voice decision (wordless, atmospheric or essential). Use when the user asks for a logline, a wordless short, a story spine, want vs need, a beat sheet or pacing budget, a setup and payoff check, how to write narration, "is my story working", "fix the second act", "what's the theme", "the protagonist is passive" or "raise the stakes", and in the director's brief and script stages.
---

# Storycraft

Story craft for a short film, so it moves someone before a single image is generated. It decides the WHAT and the WHY: structure, character, theme, stakes, pacing and the narration voice. The look, the camera and the edit belong to other roles.

Credit: the Pixar rules are Emma Coats's. This skill is adapted from `storycraft` in mblode/video-studio (MIT); see the plugin's `CREDITS.md`.

Read `references/story-principles.md` first for any story question. Then work in order, because each step commits something the next depends on: theme before beats, beats before script.

## Workflow

```text
Storycraft progress:
- [ ] Design the FINAL image first, then the throughline it proves (Pixar rule 7)
- [ ] Logline: who wants what, what is in the way, what is at stake
- [ ] Want vs need, and the flaw the want exposes
- [ ] Central dramatic argument: one sentence someone could disagree with
- [ ] Pick a structure (the Story Spine is usually enough for a short)
- [ ] Narration voice: wordless, atmospheric or essential, in one named voice and register
- [ ] Beat sheet: one row per shot, with a pacing budget
- [ ] Audits: theme ladder, setup and payoff, object states, constraints
- [ ] Script: narration and action text timed to the shots
- [ ] Read aloud: every narration line, in film order, as one piece
```

Design the ending before the middle. A story that is not proven on paper is expensive to fix once clips exist, so run the beat sheet audits while a fix is still a re-typed row.

## Pick a reference

| Task | Read |
| --- | --- |
| Any story question: structure, character, theme, stakes, getting unstuck | `references/story-principles.md` |
| Deciding the theme, or a structure will not hold | `references/theme-and-structure.md` |
| Logline, throughline, final image, narration voice, scope | `references/treatment.md` |
| One row per shot, the pacing budget, the setup and payoff audit | `references/beat-sheet.md` |
| Narration lines, action text, an optional reading copy of the script | `references/screenplay.md` |

## Deliver the story on the page

Answer with the artifact, not an offer to make it later: the beat sheet rows with a duration and running time each, not "I can turn this into a table".

- State the final image above the beat sheet, with one line on how the beats drive at it.
- Name the narration voice (essential, atmospheric or wordless) and its budget: at most about 2 to 3 spoken words per second of clip, written as a word count per row or in total.
- Stay on the story in the answer: no camera, lens, lighting or palette, which belong to the other roles, and no commands or tools the plugin does not have.

## Read the lines aloud

A line that passes alone can sound wrong after its neighbour, and a rewrite after recording is paid for again. Before the script's yes, and after any line changes, read every line aloud in film order, start to end, and mark each one that:

- sounds written rather than said, or trips the tongue;
- repeats a word or a sentence shape from the line before;
- leaves the register of the others;
- in verse, bends the word order or adds filler to reach its rhyme;
- has more words than its shot has room for.

Fix the marked lines and read the whole set again. When the wording is open, give the user 2 or 3 complete short sets, each read in order, to choose and mix from; for a young children's film, make one of them rhyme.

## Wordless short

Record "Wordless" as the voice decision and test it: would a viewer with the sound off still follow the want and the ending?

- Design the final image first, then a tiny Story Spine of about 4 to 6 shots for 30 s, one want and no B story. Give every shot a duration that sums to the target, with the hook and the last image given room.
- Carry the idea through one object traced as states (what it means in each row), so the meaning changes without a word of narration.
- Put the theme in an action and the final image. Never on screen as text.
- Sound effects and ambience carry what the picture cannot (off-screen, weight, time passing, a turn). Write what is heard in every row; do not invent voice-over.

## Fixing a beat sheet

Run the setup and payoff audit again whenever a narration line is cut, merged or moved, and again on the rough cut.

Run the first setup and payoff audit before any clip exists. After a cut, and again on the rough cut, run it on the changed rows, then retype them in the same table with the total runtime unchanged. Offer to trace the planted object as states across the rows to check the fix.

## Fit to the story-shorts stages

- Stage 1, brief: the logline, the throughline, the final image, the length and the shot count (`treatment.md`).
- Stage 1 also settles the narration voice (wordless, atmospheric or essential); stage 2's art designer records it in the voice file.
- Stage 3 asks the narration register (how the narrator speaks: plain, warm, rhyming), which the director records on the brief's `Narration register` line.
- Stage 3, script: the beat sheet becomes the rows of `01_story/script.md`; the narration rules in `screenplay.md` set what each line may say.
- Stage 3 also checks each action against the character's body (no mouth, no hands): write only what the design can do.
- Stage 4, narration: the user approves only after hearing the recordings in order over free pictures (`story-shorts animatic --narration`, once stage 5 has listed the shots). For other complete versions of the lines, the editor can run `story-shorts narrate --draft` (paid). The lines are recorded (`story-shorts narrate`) and timed (`story-shorts timing`) before any picture is paid for; their timing sets each shot's length, clamped to <!-- models:begin restyle-clip-length -->3 to 15 s<!-- models:end restyle-clip-length --> clips.

Keep the user's decisions in the director's own files. This skill gives the reasoning and the checks, and the director records the result.

## Gotchas

Common story failures, framed from Pixar's rules:

- **Passive protagonist (rule 13).** A character things happen TO is poison. Give them an opinion and let them drive the beats.
- **No stakes (rule 16).** If nothing is lost when they fail, the audience does not care. Name what is at risk and raise it each beat.
- **Theme stated, not shown (rule 3).** Do not have a character or the narrator announce the point. Prove it through action and the final image, then rewrite to earn it.
- **Coincidence solving the plot (rule 19).** Coincidence to get a character INTO trouble is fine; coincidence to get them OUT is cheating.
- **The first idea (rule 12).** Discount the first, second and third thing that comes to mind. The obvious version is rarely the good one.
- **Middle before ending (rule 7).** Writing the middle before the ending is locked is how shorts wander.
- **Over-stuffed short (rule 5).** Simplify, combine characters, hop over detours. A one-minute film carries one clear idea, not three.
- **Unpaid setups.** Every setup must pay off and every payoff must be set up. The setup and payoff audit in `beat-sheet.md` exists to catch this.
- **Narration that repeats the picture.** If the line says what the shot already shows, cut the line.
