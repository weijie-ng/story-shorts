# Screenplay

A script rendering of the film, human-readable, to feel the story play before
it is broken into shots. In story-shorts the working script is
`01_story/script.md` (one row per shot); this file covers the craft of writing
the narration and action text that goes into it, and an optional whole-film
reading copy in screenplay form.

Write a reading copy when the story has enough scenes, dialogue or narration
that reading it whole catches pacing and tone problems the beat sheet would
hide. Skip it for a one-idea piece where the beat sheet already reads cleanly.

## Contents

- [Standard screenplay format](#standard-screenplay-format)
- [Fountain plain-text syntax](#fountain-plain-text-syntax)
- [A reading-copy house format](#a-reading-copy-house-format)
- [Narration discipline](#narration-discipline)
- [Checklist](#checklist)

## Standard screenplay format

- **Scene headings (sluglines):** `INT.` or `EXT.`, the LOCATION, and the TIME,
  all caps. Example: `EXT. SNOWY MARKET LANE - 1926`.
- **Action lines:** present tense, describing only what is seen and heard. Keep
  them concise. Reveal character through action (show, do not tell). Write "The
  keeper hauls the iron door open and shoulders through it," not "The keeper is
  determined."
- **Character cues:** the speaker's name in CAPS above their dialogue.
  Introduce a new character in CAPS on first appearance in an action line
  (`THE KEEPER (60s, navy wool coat)`), then normal case after.
- **Dialogue:** the spoken line, under the cue.
- **Parentheticals:** a short `(beat)` or `(whispering)` between cue and line.
  Use sparingly.
- **Transitions:** `FADE IN:`, `CUT TO:`, `FADE OUT.` Use sparingly; the cuts
  are implied by new headings.

One page is roughly one minute of screen time, a useful gut check on length.

## Fountain plain-text syntax

Fountain is a plain-text screenplay convention that needs no special
characters:

- A line starting with `INT.` or `EXT.` is a scene heading.
- A standalone line in all caps is a character cue; the text under it is
  dialogue.
- `(parenthetical)` on its own line modifies the line below it.
- `> CENTERED <` centers text (good for cards).
- A line ending in `>` is a forced transition (`CUT TO: >`).
- Emphasis: `*italics*`, `**bold**`, `_underline_`.

Keep it light. You are writing for a human reader, not a compiler.

## A reading-copy house format

Extend Fountain with a few markdown conventions that tie each scene back to its
shot:

- **Scene headings as markdown H2:** `## EXT. LOCATION - TIME - [S01, 0:00-0:06]`.
- **The `[Sxx, timestamp]` marker** at the end of each heading ties the scene to
  its shot id and its place in the cut.
- **Narration as `> NARRATOR (V.O.)` blocks** under the action they cover.
- **`SOUND:` cue lines** listing the shot's sound effects and ambience.

```markdown
## EXT. HEADLAND AND LIGHTHOUSE - LAST LIGHT - [S01, 0:00-0:06]

Wind flattens the long grass in fast waves. Gulls scatter off the
cliff edge. THE KEEPER (60s, navy wool coat) strides across the wet
grass toward the tower, hauls the iron door open, and swings it shut
behind him.

> NARRATOR (V.O.)
> He has never once been late.

SOUND: wind gusting, surf on rock far below, a hinge groan, a slam.
```

## Narration discipline

- Narration carries what the picture cannot, and never says what the picture
  already shows. If the narrator says "he was angry" over a slammed door, cut
  the narrator.
- Record the narration first. Its timing sets the shot's length, clamped to
  <!-- models:begin restyle-clip-length -->3 to 15 s<!-- models:end restyle-clip-length --> clips (about 2 to 3 spoken words per second as an estimate). A line
  that runs past <!-- models:begin restyle-max-length -->15 s<!-- models:end restyle-max-length --> means splitting the shot, not cramming the line.
- Keep every line in one register, the brief's `Narration register` line, and
  read the whole set aloud in order before locking it.
- Leave air: a shot with no line gives the next line its weight.
- A wordless film replaces this section with sound: say what is heard.

## Checklist

- Every scene has a slugline (`INT.`/`EXT.`, location, time, all caps).
- Action lines are present tense and concise.
- Character revealed through action, not stated.
- Each heading carries its shot marker.
- Narration lines are timed to the cut and in one register.
- The document reads as a complete story on its own.
