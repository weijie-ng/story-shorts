# Script

Stage 3: storycraft's beat sheet, one row per shot, with the words each shot carries. The approach is set in `brief.md`. Lines are only written here: at stage 4 the `VO` lines go into `01_story/narration.json`, and `story-shorts narrate` records them.

## Narration settings
One line each, copied from `brief.md`.

- **Approach and narration voice:** (for example "Narrated, atmospheric")
- **Point of view and tense:**

## Lines

**Type** says where the line is heard:

| Type | Meaning | Where it goes |
|---|---|---|
| `VO` | Narrator, never on screen | `narration.json` at stage 4, recorded by `story-shorts narrate` and laid over the cut; the take's VOICE line says `No dialogue, no voice-over.` |
| `DLG` | A character speaks on screen | Spoken in the take: `<Character>, facing the camera, says: "..."`, delivery outside the quotes |
| `THOUGHT` | A character's inner voice | Spoken in the take: `<Character>'s inner voice is heard as a voice-over while her mouth stays closed. <Character> thinks: <line>` (test at 360p) |
| `SOUND` | Non-word vocal sound | In the take: `<Character> squeaks / gasps / growls softly. No words.` |
| `TEXT` | On-screen text | Added in the edit, never in a prompt |
| `NONE` | No voice in this shot | `No dialogue, no voice-over.` |

Every `SOUND` line ends with `No words.` Paste the character's quoted voice from their `character.md` with it, so a shot doesn't give a character a new voice.

- About 2 spoken words per second at storybook pace, up to 3 for storytime.
- A line must fit one clip of at most 15 s with a short tail; a longer line means two shots, now.
- Keep tone and pace in Delivery, outside the quotes.
- Run storycraft's setup and payoff audit before asking for the yes.

One row per shot, in film order. Dur is an estimate until the narration is recorded and timed.

| Shot | Beat | Dur (est.) | Type | Speaker | Line | Words | Delivery (tone, pace) | Heard (ambience, effects) |
|---|---|---|---|---|---|---|---|---|
| S01 | | | `NONE` | – | – | 0 | | |
