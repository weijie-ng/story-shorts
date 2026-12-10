# Beat sheet

One row per shot: the bridge from the treatment to the script, and where you
prove the structure works before spending anything. Each row is a clip you will
eventually pay for, so the table doubles as a budget and a story-logic ledger.
Get the rows right and the script is mechanical.

## Contents

- [What it is](#what-it-is)
- [The table layout](#the-table-layout)
- [Distributing structure across the rows](#distributing-structure-across-the-rows)
- [Pacing and the duration budget](#pacing-and-the-duration-budget)
- [The audit patterns](#the-audit-patterns)
- [Checklist](#checklist)

## What it is

The treatment gives you the why and the acts; the beat sheet breaks those acts
into the units that get generated. Every row names its content, a film-time
slot, a duration and the narration line that rides under it. Nothing is a
finished prompt yet. You are deciding, for free, that the cut tells the story
before any image exists.

Scale the form to the film. A five-shot piece where each shot is one clean beat
needs a plain table. A film where a setup must pay off much later, or where a
theme has to be carried across a dozen shots, earns the audit sections below.

## The table layout

A twelve-shot lighthouse short, one beat per row:

```
| # | Shot | Time | Dur | Beat | Narration |
| --- | --- | --- | --- | --- | --- |
| S01 | Last arrival | 0:00-0:06 | 6s | suitcase closes / relief approaches / dark tower waits | "He had kept the light for forty years." |
| S02 | Refusal | 0:06-0:12 | 6s | offer refused / key retained / mugs kept apart | |
| S03 | Worn link | 0:12-0:18 | 6s | he listens / she measures / warning dismissed | "She said the drive was tired." |
| S04 | Boat approaches | 0:18-0:24 | 6s | radio static / boat in fog / keeper climbs | |
| S05 | Pride breaks drive | 0:24-0:30 | 6s | lamp ignites / link breaks / beam stops inland | |
| S06 | Reef in dark | 0:30-0:36 | 6s | reef appears / wheel fails / weak signal | |
| S07 | Hand crank fails | 0:36-0:42 | 6s | key forced / train kicks / keeper injured | |
| S08 | Motor needs key | 0:42-0:48 | 6s | motor mounted / clutch locked / key needed | |
| S09 | Trust turns light | 0:48-0:54 | 6s | key offered / methods combine / lens turns | "Some things only turn together." |
| S10 | Safe water | 0:54-1:00 | 6s | beam finds boat / wheel turns / reef clears | |
| S11 | Duty handed over | 1:00-1:06 | 6s | key left / key taken / keeper departs | |
| S12 | Next watch | 1:06-1:12 | 6s | she listens / lamp starts / beam reaches stranger | |
```

- **#**: the shot id, the key every later file uses.
- **Shot**: a short human name for the beat.
- **Time**: the running slot on the timeline. Continuous, including cards, so
  the arithmetic stays honest.
- **Dur**: an estimate of the clip length in seconds, until the narration is
  recorded. The recorded narration sets the final shot lengths, clamped to
  <!-- models:begin restyle-clip-length -->3 to 15 s<!-- models:end restyle-clip-length --> clips.
- **Beat**: what happens, written as the internal beats that become the shot.
  Three per row here; the count follows the story, not a house rule.
- **Narration**: the scratch voiceover line for this slot, if any.

Add a column when the film needs one: a character's age, the location, or the
light state. Cards are rows because they consume real runtime.

A clip of 12 seconds or more usually holds several beats. Give it an internal
timestamp plan (`0-4s she climbs / 4-8s the offered hand is refused / 8-12s the
door closes`): contiguous spans covering the whole duration, roughly one beat
per 4 to 8 seconds. A bare beat list has decided what happens but not when.

## Distributing structure across the rows

Pick a structural frame first (`story-principles.md`), then map it onto N rows.

- **Design the FINAL beat first.** Decide the last image, then work backward so
  every earlier row drives at it. The lighthouse short designed S12 first: old
  key and new meter share the frame while the inherited beam reaches a stranger.
- **Escalate down the rows.** Each beat should raise the stakes or tighten the
  screw over the one above. A flat middle is the most common structural
  failure, and the table makes it visible at a glance.
- **One causal step per row.** A row should follow from the row above with "and
  so" or "but then", not merely sit after it with "and then". Two adjacent rows
  with no causal link mean a gap to fill or a beat to cut.

## Pacing and the duration budget

Do the arithmetic before any spend.

- Add every clip duration. That is your video spend, the expensive number.
- Add every card duration separately. Cards cost nothing to generate but extend
  runtime, so a film that "feels" two minutes runs longer once titles land.
- Check the total against the target length. Twelve shots at 6 s is 72 s.
- Keep each clip a story unit, not a padded or always-maximum length. Give the
  hook and the final image room; let quick inserts be short.
- Narration budget: about 2 to 3 spoken words per second of clip, to estimate
  each slot. The narration is recorded first and its real timing sets each
  shot's length, clamped to <!-- models:begin restyle-clip-length -->3 to 15 s<!-- models:end restyle-clip-length -->. A line that pushes a shot past <!-- models:begin restyle-max-length -->15 s<!-- models:end restyle-max-length --> means
  splitting the shot into two, not cramming the line.

If the total runs long or a shot bulges, fix it here by trimming the story,
merging beats, splitting a shot, or moving a beat across a shot boundary, while
it is still free. Re-add the durations once the narration is recorded.

## The audit patterns

The strongest reason to keep a full beat sheet. After the table, add sections
that trace one thread through every row and confirm it is set up, advanced, and
paid off. Audits catch dropped setups and broken constraints while the fix is a
re-typed row rather than a paid regeneration.

Four kinds worth running:

- **Theme ladder.** One line per beat showing how it advances the controlling
  idea. For the lighthouse short: the keeper retains the key, dismisses the
  relief's meter, fails alone, combines methods, hands over the key, and finally
  leaves key and meter together. A rung that does not advance the idea is
  decoration.
- **Setup and payoff audit.** List every setup (a planted object, a line, a
  rule, a wound) and the row where it pays off; list every payoff and the row
  where it was planted. A setup with no payoff is clutter the viewer will
  wait on; a payoff with no setup is a coincidence (Pixar rule 19). Cut the
  setup or write the payoff.
  A setup that moves from words to picture (its narration line is cut) needs a
  shot that shows it: name the shot.
- **An object traced as states.** Follow one thing through its whole life. The
  key: withheld (S02), used unsuccessfully (S07), required by both methods
  (S08), passed during the climax (S09), inherited (S11 and S12), integrated
  with the meter (S12). Every state gets a row.
- **Constraint audits.** Rules the film must never break, verified row by row:
  the lamp is dark until S05, the key stays with the keeper until S10, his left
  palm is uninjured before S08 and wrapped after it.

Write each audit as a trace with a tick per satisfied beat, so a gap shows up
as a missing entry.

## Checklist

- Every beat causally follows the one before it.
- The final beat was designed first and every earlier row drives at it.
- Stakes escalate down the rows; no flat middle.
- Every clip of 12 seconds or more carries an internal timestamp plan.
- The runtime arithmetic is honest: clips summed, cards added separately.
- Durations are marked as estimates; the recorded narration sets the final
  lengths (<!-- models:begin restyle-clip-length -->3 to 15 s<!-- models:end restyle-clip-length -->), and a line over <!-- models:begin restyle-max-length -->15 s<!-- models:end restyle-max-length --> splits its shot.
- The theme ladder is traced and every rung advances the controlling idea.
- Every setup has a payoff and every payoff has a setup; constraint audits pass.
