---
name: transitions
description: Plans how one shot leads into the next in an AI-video short, and where each transition is built (camera plan, Blender layout, clip-pair matching, ffmpeg edit, or sound). Use when choosing a transition, planning a time or place jump, building a match cut, foreground wipe, whip pan, rack focus, dissolve, dip or J/L cut, setting how often to use transitions, or fixing a jarring cut between two Omni clips. Defaults to a hard cut, caps visible transitions, and gives routes (hide, motivate, separate, regenerate) when two clips do not match.
---

# Transitions

A transition is how shot A hands over to shot B. In this pipeline each clip is restyled alone, so a join can fail in ways a normal film cut cannot: the look, the light or a prop drifts between two clips. That makes the choice of transition a pipeline decision as well as a story decision.

Three rules do most of the work:

1. **A hard cut is the default.** Pick something else only when the hard cut would confuse the viewer, would expose a clip mismatch, or the story wants a deliberate effect.
2. **Every non-default transition is motivated** by something the viewer can feel or follow: a time jump, a place change, a thought carried over, a shock, a reveal.
3. **Every transition has a build place and an owner.** A transition no role is told to build will not happen.

## Decision procedure

Copy this checklist into the shot-list notes and tick it per join.

```
Join S__ -> S__
- [ ] 1. Story moment named (what must the viewer know or feel at this join?)
- [ ] 2. Hard cut tried first, and a reason written down if it fails
- [ ] 3. Family chosen, and it matches the film's one family
- [ ] 4. Budget checked (cap below)
- [ ] 5. Build place chosen (table below)
- [ ] 6. Each role's job written into the plan
- [ ] 7. Narration timing checked across the join
- [ ] 8. Omni risk read in the catalogue entry
```

### 1. Name the story moment

| The join is... | Start from |
|---|---|
| Same place, same time, action continues | hard cut, cut on action |
| Same scene, looking at a detail or reaction | hard cut, insert or cutaway |
| Two things happening at once | cross-cutting (hard cuts) |
| Time jump, small (hours, a day) | hard cut with a narrated line, or a dissolve |
| Time jump, large, or a chapter ends | dip to black |
| Place change, narrated | hard cut under a narration line, J-cut |
| Place or time change, no narration | match cut, or a clear dip or dissolve |
| Two images should rhyme (idea, shape, motion) | match cut (graphic, action, idea) |
| Shock, a joke, a reversal | smash cut |
| A reveal | pull-out reveal, rack focus, cut |
| A memory or a dream | dissolve, defocus, dip to white |
| Two clips that do not match | [mismatch-routes.md](references/mismatch-routes.md) |

Then open [catalogue.md](references/catalogue.md) at the entry. It holds what each transition signals, when not to use it, the budget, the build place and the AI-clip risk.

### 2. Try the hard cut first

Ask three questions. If all answers are no, use a hard cut and stop.

- Will the viewer be lost about time or place after the cut, even with the narration and the picture together?
- Will the cut expose a drift between the two clips that the viewer reads as an error (lighting, wardrobe, set, scale)?
- Does the story want the join to be felt (shock, irony, a rhyme between two images)?

Narration often answers the first question for free. "Two days later, in the next town" already carries the jump; the picture only needs to not contradict it.

### 3. One family, and a budget

Pick one family for the whole film so the transitions read as a style, not a sampler. Families are in the catalogue: cuts, optical, in-camera, sound, digital.

Visible transitions are every join that is not a plain cut: dissolve, dip, wipe, iris, whip pan, foreground wipe, flash, speed ramp, morph, glitch, split screen, and a graphic or idea match cut the viewer will notice. Count those.

| Film length | Visible transitions, at most |
|---|---|
| 30 s | 2 |
| 60 s | 4 |
| 90 s | 5 |

- These are working limits. Go lower when in doubt: a piece with one strong transition beats one with five.
- Quiet joins do not count: hard cuts, cut on action, cutaways, inserts, J-cuts, L-cuts, sound bridges.
- Spend the budget on the joins the story turns on, not on the weakest clip pair. A transition used to hide a bad join marks the join instead of hiding it.
- Never use the same visible transition twice in a row unless the repeat is the point (a motif).

**When the request asks for a different effect on every join** (a list of whip pan, glitch, iris, dissolve, morph, speed ramp), do not plan them as asked. Push back first, then give a plan:

1. Default every join to a hard cut and say so. A list over the budget is a no.
2. Morph, speed ramp and glitch are the digital family: use rarely, and not in a calm or realistic story.
3. Keep only the transitions that have a named story reason, usually one or two (for example a dissolve or dip to black for falling asleep or a time skip). Say which joins and why, and leave the choice to the director.
4. Keep those in the film's one transition family (above), and say so: one family for the whole film, not a different effect on each join.
5. Effects used to hide clip drift make the join more noticeable. Fix drift with the routes in `references/mismatch-routes.md`.

### 4. Pick where it is built

Four places. Many transitions use two or three.

| Built | By | Examples |
|---|---|---|
| **In the shot** | camera agent plans, layout agent builds it in Blender, Omni restyles it | foreground wipe, rack focus, defocus, whip pan, push into a dark surface, pull-out reveal, passing through a door |
| **Across two clips** | camera agent plans, layout agent blocks both clips to match, Omni restyles each, the editor checks | match cut, graphic match, match on action |
| **In the edit** | editor, in the cut or with ffmpeg | dissolve, dip, wipe, iris, flash, smash cut, J-cut, L-cut, speed ramp |
| **In sound** | director confirms narration, editor places it | sound bridge, pre-lap, match sound, J-cut, L-cut |

A choice made in the camera plan changes what the layout agent blocks, so decide the transition before blocking starts. Fixing a match cut after the clips are restyled costs a regeneration.

### 5. What each role does

**Director (main conversation)**
- Confirms the narration first. Each line's timing sets its shot's length, so decide whether a narration line covers the join, overlaps it (J/L), or stops short of it.
- Approves the family and the budget. Says no to extra transitions.
- Decides at a true mismatch: accept, re-plan the join, or pay for a retake.

**Camera agent**
- Writes the transition under the shot in the camera plan (`05_prompts/camera-plan.md`), or in `notes` in `shots.json`, never in the `camera` field (that field goes to Omni). In plain words, as `S04 -> S05: match cut on the lantern circle, both clips blocked from one shared layout` or `hard cut`. Writes `hard cut` explicitly, so the editor knows it was a choice.
- Plans the last second of shot A and the first second of shot B together: framing, screen direction, subject position, size, light, motion direction and speed.
- Adds a hold at each end of a clip so the editor has handles (a clip that ends on a move gives no room to trim).
- For a clip-pair match, plans the end frame of A and the start frame of B as a pair, and writes the matched element's screen position, size and motion into both. Omni enlarges input frames a little (2.2 to 2.8 %), so a chained start frame opens slightly closer than the end frame it came from. Plan for a near match, not a pixel match.
- Marks any in-shot transition that relies on Omni keeping blur, occlusion or a fast move as a risk, and names the fallback (below). Quote the entry's `Omni:` status line from the catalogue as it stands (tested, partly kept or untested) rather than predicting; whatever the status, compare the last frame of A with the first frame of B after the restyle before accepting.

**Layout agent (Blender)**
- Blocks the in-shot transition: the occluder, the focus pull, the whip, the camera path into a dark surface.
- Keeps the occluder or dark surface a flat colour or grey that nothing else uses, at least 0.15 from its neighbours in a colour film, so Omni sees a shape and not a hole.
- For a match cut, the two matched elements (say a lantern disc and a moon) share one role, so the same colour and brightness (or their own grey), distinct from everything else, so Omni treats them as one shape.
- For a clip-pair match, builds both clips from one shared blocking: same screen position, size, angle and motion for the matched element. Renders a still of the last frame of A and the first frame of B side by side to check.
- Keeps the transition inside the clip's length, with a clean frame at each end for the editor.

**Editor (ffmpeg)**
- Builds edit-side transitions: a dissolve in the cut (`edit.dissolve_s` on the incoming shot); dip, flash, wipe, speed ramp and J/L overlaps as the editor skill says. Keep a dissolve to 0.5 to 1 s; a dip is longer.
- Places sound: bridge, pre-lap, room tone across the join, as `edit.sfx` in the cut. Ask the user to listen at each join, giving its time; the smooth cut carries the outgoing sound on under Omni's fade-in.
- Remembers that every dissolve shortens the film by its length. Sound effects are laid in the cut; the order of the export, captions, dissolves and dips is in `story-shorts:editor` (stage 13).
- Reports any join that fails a first-time viewer's read to the director, with the route from the mismatch file that fits.

**Reviewer**
- Checks that each non-default transition has a stated reason, the budget holds, the family is one, and the join reads at 1x speed on a phone-size frame.

### 6. Narration across the join

- A narration line that ends exactly on a cut makes the cut feel sudden. Let the line trail over the cut (L-cut) or let the next line start early (J-cut) when the join is a time or place jump.
- Do not put a visible transition under the first word of a line; the viewer is reading the picture at that moment and misses the words.
- A dip or a long dissolve needs a pause in the narration or music under it. For one of D seconds, the pause is planned at stage 5, when the lengths are set: the outgoing shot runs D past its last line and the incoming line starts at least D in (`story-shorts:camera`, Lengths). The editor checks it again in the rough cut.

## Worked example 1: a narrated place-and-time jump

*Setup:* S04 ends on the hero closing a door at night. S05 opens two days later in another town. The narration line over S05 begins "Two days on, in the next town..."

1. Moment: place and time jump, narrated. The narration carries the information.
2. Hard cut test: after the cut the viewer sees a new place and hears the time. Not lost. Does the cut expose a mismatch? Night to day and a new set differ in light, but the change is large and clean, so it reads as a jump, not an error. The hard cut works.
3. Add polish, not weight: a J-cut. The narration line starts 0.4 s before the picture changes, over the last frames of the closing door. The pre-roll of town ambience under it tells the ear first.
4. Build: camera agent writes `S04 -> S05: hard cut, J-cut on the narration line` and plans the last frame of S04 as a held, closed door (a handle for the cut). Layout agent blocks nothing special. Editor places the narration early and the ambience bed. No dip is needed. If the director wants a chapter break, a dip to black is the next step up, and it costs the budget.
5. Budget: 0 visible transitions used.

## Worked example 2: a match cut between two clips

*Setup:* S08 ends on the hero lifting a round lantern in a dark cave. S09 opens on the full moon over the town the hero is heading for. The story wants "the light the hero carries is the one the hero is walking toward."

1. Moment: two images rhyme (graphic match, idea match). No dissolve, because a hard cut on a matched shape is the point.
2. Build place: across two clips. Camera agent plans a pair: last frame of S08 has the lantern disc centred, filling about a fifth of the frame width; first frame of S09 has the moon centred at the same size and the same screen position.
3. Layout agent blocks both clips with the disc at one shared position, size and a slow drift in the same direction; the cave and the sky stay separate flat greys, the disc a third colour or grey so Omni treats it as one object.
4. Omni restyles each clip alone. Check the pair: shape, centre, size within a few percent, brightness, edge softness, motion direction. If the disc is off by more than a few percent, fix in order of cost: (a) `edit.reframe` the clip whose disc is smaller (`zoom` only enlarges; `anchor_y` is the point that stays put), an edit that costs no generation, but a zoom past about 12% visibly softens a 720p take; (b) if that is not enough, or for the colour gap, take the next route from the mismatch file (hide or separate the join, then regenerate) and give the reason. Regenerating one clip with its prompt pushed toward the other's colour temperature is a paid retake, so it is the last of these. A colour gap can be motivated (cool moonlight against warm lantern is the story) or pulled closer; do not ignore it. A size gap a reframe can close is not a retake.
5. Editor hard-cuts on the frame where the two discs coincide. Sound: the lantern's hum carries over the cut and fades into night wind (match sound or sound bridge).
6. Budget: 1 visible transition.

## Files

- [catalogue.md](references/catalogue.md): every transition, with purpose, limits, budget, build place, AI-clip risk, and the Omni status lines. Read the entry for any transition you plan to use.
- [mismatch-routes.md](references/mismatch-routes.md): what to do when two clips do not match.
- [sources.md](references/sources.md): the film-craft sources behind the catalogue.
- [CREDITS.md](CREDITS.md): licence notice for adapted material.

## Output

For each join, return one line plus, if not a hard cut, a role table:

```
S05 -> S06: dissolve 0.8 s, same-framing time jump (dusk to night)
  camera: hold last 1 s of S05 and first 1 s of S06 still
  layout: none
  editor: dissolve_s 0.8 on S06's edit, made by the cut; shortens film by 0.8 s
  sound: music holds under it
  budget: visible 2 of 3
  risk: lighting jump reads as a glitch at a hard cut, so the dissolve is the fix
```
