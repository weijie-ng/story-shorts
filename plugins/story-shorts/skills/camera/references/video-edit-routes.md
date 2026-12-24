# Video edit routes

Which model and route fit a task, what each tends to get wrong, and how to write a driver edit. Read it before any paid video edit: a `driver` take or `story-shorts edit`. The commands and their order are in the camera skill's stage 11; model facts are in [happywan-facts.md](happywan-facts.md) and [google-flow-omni.md](google-flow-omni.md). What is said here about how a model behaves comes from one film's takes, with few tries of each: a lead to check on your own takes, not a rule.

## Contents

- [Which route for which task](#which-route-for-which-task)
- [HappyWan editing a driver video](#happywan-editing-a-driver-video)
- [Omni editing a take](#omni-editing-a-take)
- [Omni restyle and HappyWan frames](#omni-restyle-and-happywan-frames)
- [A refused reference](#a-refused-reference)
- [Prompt skeleton for a driver shot](#prompt-skeleton-for-a-driver-shot)
- [What failed, and what fixed it](#what-failed-and-what-fixed-it)

## Which route for which task

Prices are estimates per second; the dry run prints the figure for the shot.

| Task | Use | Price | Watch for |
|---|---|---|---|
| A photoreal shot with real people's faces, props that must match, or timed action | a `driver` shot: HappyWan edits the textured Blender render, with photo references | per second of driver video, <!-- models:begin edit-price alibaba/happywan -->US$0.10 per second at 480p and US$0.20 at 720p<!-- models:end edit-price alibaba/happywan -->; Prime <!-- models:begin edit-price alibaba/happywan-prime -->US$0.1088 per second at 480p and US$0.224 at 720p<!-- models:end edit-price alibaba/happywan-prime --> | the camera moving in, a prop redrawn larger, a glance at the lens, a brighter take, garbled small lettering, any fault in the driver |
| A stylised shot with invented characters, from clay | a `blender` shot: Omni restyles the clay | <!-- models:begin edit-price gemini-omni-1.2-flash -->US$0.036 per second at 360p and US$0.11 at 720p (720p provisional)<!-- models:end edit-price gemini-omni-1.2-flash --> | drift from the clay with real people, garbled lettering |
| A short beat from stills | a `frames` shot | HappyWan <!-- models:begin gen-price alibaba/happywan -->US$0.05 per second at 480p and US$0.10 at 720p<!-- models:end gen-price alibaba/happywan -->; Omni <!-- models:begin gen-price gemini-omni-1.2-flash -->US$0.023 per second at 360p and US$0.07 at 720p<!-- models:end gen-price gemini-omni-1.2-flash --> | poses drifting back, a broken freeze, a frontal head held |
| One narrow look change on a good take | `story-shorts edit` (Omni) | as the Omni restyle above | the whole clip is redrawn: the target unchanged, or something new |
| A set piece or an area wrong in part of an otherwise good take, under a still camera | `story-shorts patch`, from a clean frame or still | free | a moving camera is refused by default |
| A fault in a start or end frame | `story-shorts fix-frame` (needs a local ComfyUI) | free | the frame needs approving again |
| A light step against the neighbour shot, a bad head or tail, a length | the cut's `edit` keys (the editor's: tone, trim, reverse, retime) | free | |
| Motion, staging or eyeline wrong on a `driver` or `blender` shot | change the blocking, then one new take | the change is free, the take is paid | rewording the prompt instead |

Take the free rows first. A paid fix is quoted with `--dry-run` and needs the cap like any take.

## HappyWan editing a driver video

- The source video goes only as a public https URL (`--tunnel` or `--source-url`); the reference images go inside the request. So a take that already shows real faces cannot be put through HappyWan again without publishing those faces: do not.
- No length, shape or frame size can be asked for: the result follows the driver, a few frames short. It is <!-- models:begin clip-length alibaba/happywan -->2 to 45 s<!-- models:end clip-length alibaba/happywan --> long, with up to <!-- models:begin max-images alibaba/happywan -->50<!-- models:end max-images alibaba/happywan --> reference images.
- It copies the driver closely, faults included, and follows its timing.
- Negative wording works differently from Omni: one final exclusion line, for a failure already seen, can help ([happywan-prompting.md](happywan-prompting.md)). Everywhere else, write what is there.
- On one driver each, it kept likeness somewhat better than an Omni edit and followed the timing closely, while Omni held the camera and props more exactly and lagged a walk (provisional).

## Omni editing a take

- It takes a clip of whole seconds, <!-- models:begin restyle-clip-length -->3 to 15 s<!-- models:end restyle-clip-length -->, and up to <!-- models:begin restyle-max-images -->6<!-- models:end restyle-max-images --> references. Google advises references for at most two characters.
- The request cannot set shape or length, so a wrong-shape result happens and is billed (`--retry-shape 1` when the director's hand-off quotes it).
- It redraws the whole clip. The target can come back unchanged, or something not asked for can change: a second copy of a key prop, a fabric moved over a character.
- It cannot change a voice (Google: voice editing is not supported, and no voice sample can be sent), so a wrong line or voice needs a new take. The take's own sound goes in with the clip, and Google's Omni skill says it is kept or slightly adapted, not made anew (read 2026-12-25, untried here).
- Ask for one narrow change and name what stays: "change only the colour and weave of the blanket, keeping its shape and folds". "Change the blanket to match" reshapes it.
- A take that shows real faces goes to Google with the edit: say so when you quote it.
- **Compare it with its source.** `story-shorts check-clip` of the edited take writes `qc/clips/<shot>_<take>_edit.png` (source left, edit right) and lists new, missing or changed things as `collateral`. Watch the whole clip against the old one; when anything else changed, keep the source take.

## Omni restyle and HappyWan frames

- **Omni restyle** suits stylised films. With real people it drifts from the clay, and lettering comes out garbled.
- **HappyWan frames** can revert a pose to an earlier one, break a freeze, and hold the frontal head of the picture it was given: new start frames did not cure that. On a photoreal film, block such a beat as a `driver` shot.

## A refused reference

A provider may refuse a call over a reference (as third-party content, say). Check `.story-shorts/spend.jsonl` for a charge. Reword once, saying plainly what the image shows. If it is refused again, switch model where the route has another (`[models]` in `story-shorts.toml`, the director's file), else take another route.

## Prompt skeleton for a driver shot

`story-shorts prompts` opens the prompt with its own `EDIT:` line (turn the input video into the footage, keep its camera, framing, timing and movements), so the fields only describe the footage. Fill them from layout's `handoff.md`, in positive words. Places and sizes are percent of the frame; `<...>` is yours to write.

| Field | Write |
|---|---|
| `camera` | "Keep the camera exactly as in this video: <position and height, lens, framing>, <move> between <t1> and <t2> s, then a hold." A still camera: "locked on a tripod: <landmark> stays at <x> percent of the width in every frame." |
| `style` | "Photograph-real <time of day> in <room>: real materials, skin, hair and fabric, natural film grain." |
| `lighting` | the one light source, where its patch falls, how the shadows read. A source off screen is said to stand behind the camera, "so only its light reaches <place>": a source merely named gets drawn. |
| `location` | only what is visible, each set piece with its look and place: "<piece>, from <x> to <y> percent of the width" |
| `action` | in this order: the image map ("Image 1 is <character A>'s face. Image 2 is ...", numbered as `shot` lists them); each stand-in bound to its images, told apart by colour and position ("The <colour> figure at the left is <character A>, who looks exactly like Images 1 and 2: <face, hair, glasses>, wearing <full outfit>"); the key prop, "exactly at its size in this video", as its image shows it, any lettering quoted; where each one is at the start; timed beats with positions; counts ("there is only ever one <prop>"); who is in the shot ("and the room is otherwise empty") |
| `voice` | "No dialogue, no voice-over." |
| `sound` | timed effects and the room tone |
| `text` | "none" |
| `eyeline` | for every character: a target and what the camera sees of the head, "<character A> in side profile facing screen right, eyes on the <target>, far eye hidden" |

Describe an animal or creature with one fixed paragraph, its height included, pasted through a variable into every shot.

## What failed, and what fixed it

| Failure | What fixed it | What did not |
|---|---|---|
| A character looks into the lens, at the start or on the way out | new blocking (the head turned away, the exit in profile); a free trim of the take's head | a stronger eyeline sentence: nearly the same take each time |
| A key prop redrawn larger or moved, with the camera right | one retake with its place and size in percent; if still wrong, a composite for that one take | checking the camera alone |
| The camera moves in or reframes | one retake with the firmer framing sentence (camera skill, A `driver` shot) | |
| A set piece invented or replaced | name only what is visible; put an off-screen source behind the camera | naming the light of something out of frame |
| Something floats, stands up by itself, passes through or slides | the driver: the take copied it. Fix it there, then one take; a free trim when it is at an end | another take of the same driver |
| The take is brighter or toned unlike its neighbours | the cut's `edit.tone`, free | |
| A fabric differs in colour from the same one in another shot | one Omni edit of the colour and weave only | |
| An Omni edit leaves its target as it was | a free fix, or a retake | asking an edit for a facial action or a large furniture change |
| Small lettering garbled | keep lettering large in frame; composite only when it still fails | pasting the whole rendered prop back over a good take: it looks flat and ghosted |
| A small one-sided facial action is not performed | drop it, or show it in a still | |
| A take runs a few frames short | plan for it: end the action before the last frames | |
