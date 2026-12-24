# Prompt Template (Omni)

A guide for the camera; no command reads this file. `story-shorts prompts` builds every prompt from `05_prompts/shots.json`. The rules are in the plugin and update with it: the camera skill's stage 10 (`story-shorts:camera`) and its `references/omni-prompting.md`. A group of shots that share one call gets one prompt, in `05_prompts/G01.md`: its form is in `references/grouped-takes.md` in the camera skill.

```
SHOT & CAMERA:  {RESTYLE} <shot size>. <the move, where it starts and ends, with its times>. <each beat with its time>.
STYLE:          {STYLE} {MOOD_<KEY>} {MOTION}
LIGHTING:       {<LOC>_<STATE>} From <time> s, {<LOC>_<CHANGE>}
LOCATION:       {<LOC>_CLAY}
ACTION:         The <colour, or grey on grey clay> <figure> is <Name>, and <she> looks exactly like the reference images of <Name>: {<NAME>} <expression beat with its time>. <each prop and how it is attached>.
VOICE:          <one of the lines below>
SOUND:          <ambience>. <one sound effect, timed to the action>. <music, or "No music.">
ON-SCREEN TEXT: none
EYELINES:       <where each character looks, in positive words; from the shot's `eyeline`>
```

This is the `blender` form. The shot's `mood` names its colour-script key, and its `style` pastes the key after the locked style; a film with no colour script keeps `{STYLE} {MOTION}`. A `frames` shot's camera field has no `{RESTYLE}`; it reads `<the start frame's shot size, height and angle>. <one camera move, with its times>. One continuous shot, no jump cuts.`

## VOICE

| Type | Paste |
|---|---|
| `VO`, `NONE` | `No dialogue, no voice-over.` |
| `DLG` | `<Character>, facing the camera, says: <line>. Delivery: <tone, pace>. <locked character voice>. No overlapping speakers.` |
| `THOUGHT` | `<Character>'s inner voice is heard as a voice-over while <her> mouth stays closed. <Character> thinks: <line>` |
| `SOUND` | `<Character> <gasps / squeaks / growls> softly. No words.` |

## Edits

Change one thing, in positive wording, with the references attached: `<the single change>. Keep everything else the same.`
