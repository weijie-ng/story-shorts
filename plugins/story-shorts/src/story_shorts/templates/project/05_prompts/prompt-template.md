# Prompt Template (Omni)

The camera fills `05_prompts/shots.json`, one entry per shot with the eight fields below, and runs `story-shorts prompts`. It writes `05_prompts/S01.md` and so on, pastes every `{VARIABLE}` word for word, warns about missing attachments and keeps each file's `## Takes` log. Never hand-edit a prompt block: change `shots.json` and rebuild. The full recipe is in the camera skill (`story-shorts:camera`, stage 10).

## `blender` shots: a restyle of the approved clay

Omni gets the clay, the shot's character and prop references and these words, nothing else. The paragraphs in `{...}` are the art designer's, pasted unchanged; the camera adds the move, the beats and the times.

```
SHOT & CAMERA: {RESTYLE} <shot size>. <the move, where it starts and ends, with its times>. <each beat with its time>.
STYLE:         {STYLE} {MOTION}
LIGHTING:      {<LOC>_<STATE>} From <time> s, {<LOC>_<CHANGE>}
LOCATION:      {<LOC>_CLAY}
ACTION:        The <colour, or grey on grey clay> <figure> is <Name>, and <she> looks exactly like the reference images of <Name>: {<NAME>} <expression beat with its time>. <each prop and how it is attached, in the same words in every shot>.
VOICE:         <one of the voice lines below>
SOUND:         <ambience>. <one sound effect, timed to the action>. <music, or "No music.">
ON-SCREEN TEXT: none
```

- `RESTYLE`, `STYLE` and `MOTION` are declared in `shots.json` and read `02_references/style/style.md` (`## Restyle sentence`, `## Locked style`, `## Motion feel`). `<LOC>_CLAY` reads the location's `## Clay materials` (for the attic, `{ATTIC_CLAY}`), the light variables its light states, and `<NAME>` the character's `## Locked description`; the art designer adds these to `02_references/refs.json`.
- Never ask for a different framing, size or camera than the clay shows.

## `frames` shots: from start (and end) frames

```
SHOT & CAMERA: <the start frame's own size, height and angle> + <one camera move>   (no more than 2 camera instructions)
STYLE:         {STYLE} {MOTION}
LIGHTING:      {<LOC>_<STATE>}
LOCATION:      <setting, time of day>
ACTION:        {<NAME>} <does one thing>
VOICE:         <one of the voice lines below>
SOUND:         <ambience>. <one sound effect, timed to the action>. <music, or "No music.">
ON-SCREEN TEXT: none
```

## Attachments (`attach`)

- Character and prop references only, at most 6 images: each character's `character-sheet` and closest pose, each prop's state image (else its hero). Never a `locations/` image or the floor plan.
- A `blender` shot sends them with its approved clay. A `frames` shot names its start (and end) frame in `frames` (or takes its start from `chain`), never in `attach`; the frames count toward the 6.

## VOICE line, by type in `01_story/script.md`

| Type | Paste |
|---|---|
| `VO`, `NONE` | `No dialogue, no voice-over.` The narration is recorded at stage 4 and laid over the cut |
| `DLG` | `<Character>, facing the camera, says: "<line>" Delivery: <tone, pace>. <locked character voice>. No overlapping speakers.` |
| `THOUGHT` | `<Character>'s inner voice is heard as a voice-over while their mouth stays closed: "<line>"` (test at 360p) |
| `SOUND` | `<Character> <gasps / squeaks / growls> softly. No words.` |

- Keep tone and pace **outside** the quotes. Words inside them may get spoken.
- About 2–3 words per second of clip. An 8 s clip holds about 15–20 words.

## Edits (`story-shorts edit`)

Change one thing per edit, in positive wording, with the characters' and props' references attached (`--ref`):

```
<the single change>. Keep everything else the same.
```

## Tips
- Test at 360p, then make the keeper at 720p. There is no upscale.
- Don't use ALL CAPS to emphasise audio.
- Keep edit instructions short.
