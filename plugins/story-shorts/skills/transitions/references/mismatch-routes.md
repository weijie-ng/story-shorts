# When two clips do not match

Each clip is restyled alone, so a join can show a drift: a different light, colour, set, scale, prop or face. Use this file when a join that should be a plain cut looks wrong, or when a planned match cut did not land.

Adapted from the `editing-montage` skill in calesthio/generative-media-skills (MIT); see [../CREDITS.md](../CREDITS.md).

## Contents

- Name the mismatch first
- The four routes
- Choosing a route
- Cost order
- Check after the fix

## Name the mismatch first

Look at the last frame of A beside the first frame of B at phone size. Name what differs:

| Mismatch | Typical cause |
|---|---|
| Light or colour temperature | each clip restyled alone; a time-of-day change |
| Scale or framing | Omni enlarges chained input frames a little (2.2 to 2.8 %) |
| Set or prop | the set or object redrawn differently |
| Character look | a face, outfit or colour drifted |
| Motion or direction | speed or screen direction changed across the join |
| Sound | room tone or level jumps; Omni fades each clip's sound in over about 0.75 s |

## The four routes

### 1. Hide it

Cover or reduce the join so the viewer does not look at it.

- A light step between two shots of one scene that nothing plans: the free tone match in the cut (`edit.tone`, `story-shorts:editor`, stage 12). Try it before the others.
- A cutaway or an insert over the join (a reaction, a detail, a prop). The cutaway has to belong to the scene.
- A reframe of one clip (`edit.reframe` zoom about a fixed point) to match scale, or to push a changed detail past the frame edge.
- Trim the unstable or drifting frames at the head or tail, which is why the camera agent leaves handles.
- A foreground wipe or a hidden cut behind motion or darkness, if the film's family is in-camera (the catalogue marks its Omni status).
- Sound carried across the join (an L-cut or a bridge), because the ear holds the viewer across a visual change.

Best for: small drifts in light, scale or background detail.
Do not use for: a changed character or key prop. A hidden fault is still wrong when the viewer notices it later.

### 2. Motivate it

Turn the mismatch into a story reason, so it reads as intended.

- A light or colour change becomes a time-of-day jump, if narration or a caption says so.
- A set change becomes a place change.
- A look change becomes a memory, a dream or a change of mood (dissolve, defocus, dip to white).
- A mismatch of idea becomes a match cut: choose the shared shape, motion or sound and strengthen it.

Best for: a big, clean difference that the story can own.
Do not use for: a drift in a face or a prop; no reason in the story will make that look intended. Motivating a mismatch with a glitch is rarely right unless the story is about a fault.

### 3. Separate it

Put something between the two clips, so each is read on its own.

- A dip to black, white or colour.
- A title card, a caption, a map or a chapter beat.
- A sound bridge, a pre-lap or a beat of silence.
- A flash.

Best for: two clips that cannot be brought closer, at a point where the story already has a break.
Do not use for: a join in the middle of a continuous action. A separator there reads as a break in the story. A separator also costs pace and counts against the budget.

### 4. Regenerate or replace it

Make one of the clips again, or replace it, when the mismatch corrupts something the story depends on.

- Identity: a face, a body or a prop the viewer tracks changes.
- A fact the story uses (the number of items, the colour that is the clue).
- A continuity that no cover can fix.

Route it to the camera agent for a retake with a cost gate, naming the exact change (for example: "end frame of S05 edited to match S04's last frame; attach the character reference to the edit"). A retake with the wrong cause just buys a second mismatch, so name the cause first. Check with the director before spending.

## Choosing a route

1. Does it corrupt identity or a story fact? Regenerate (4).
2. Is there a story reason available that costs nothing? Motivate (2).
3. Is there a natural break in the story here? Separate (3).
4. Otherwise hide (1).

Prefer the route that keeps the film's one family. A film of hard cuts that suddenly gets a dip to hide one join marks that join.

## Cost order

Hide and motivate cost an edit. Separate costs an edit and some pace. Regenerate costs a generation and a check. When two routes work, take the cheaper one, unless the cheaper one adds a visible transition and the budget is spent.

## Check after the fix

- View the join at 1x speed at phone size, twice, without the plan in mind.
- Check the budget and the family are intact.
- Ask the user to listen at the join, with the sound on, giving its time.
- A reviewer who has not seen the plan should be able to say what the join means.
