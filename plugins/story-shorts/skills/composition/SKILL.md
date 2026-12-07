---
name: composition
description: Plans and checks the composition of animated-film shots for a clay-block-then-restyle pipeline, in vertical 9:16 and widescreen 16:9 or 2.39:1. Use when framing a shot, blocking a shot in Blender, choosing the grey or colour values of a clay pass, picking a composition pattern, reviewing a frame's composition or a subject that blends into its ground, or planning the visual arc (contrast and intensity against story beats) of a film or sequence. Covers contrast and affinity, focal point and hierarchy, depth planes, negative space, frames within frames, leading lines, safe zones and failure diagnosis.
---

# Composition

Composition is decided in Blender, before any generation. The layout agent blocks the shot (stand-in characters, camera, animation) and renders a value-coded clay pass, one flat grey per element (or, in a colour film, a named colour for each character and prop, with the set in greys). Omni restyles that clay and keeps every shape, position and the camera move. So Omni cannot fix a weak composition and will not invent a strong one: **what the clay shows is what the film gets.** The clay's brightness carries the tonal hierarchy, which is the strongest focal cue the pipeline can pass through; in a colour film the colours label which shape is which.

## Scope

This skill adds the visual-design layer. It does not repeat shot size, angle, lens feel, camera moves, screen direction, the 180° line, the 30° rule or the 9:16 safe-zone numbers; those live in the `story-shorts:camera` skill and the `story-shorts:director` skill's `story-structure.md`. Read them for those decisions. In a composition plan, name only the angle a pattern needs (for example high angle) and write "lens, size and move: camera skill"; do not give lens, shot size or move rules.

| Need | Read |
|---|---|
| The pattern catalogue (64 patterns, when to use each, how to build it in clay) | [references/patterns.md](references/patterns.md) |
| Contrast and affinity, the seven components, intensity curve, depth, hierarchy | [references/theory.md](references/theory.md) |
| Choosing clay greys, thresholds, the check procedure | [references/clay-values.md](references/clay-values.md) |
| Vertical vs widescreen vs 2.39 differences, safe areas, restacking | [references/film-shapes.md](references/film-shapes.md) |
| A frame looks wrong; reviewing a frame | [references/diagnosis.md](references/diagnosis.md) |

## Principles

1. **A shot is a story decision.** Say what the viewer learns from it before choosing a pattern.
2. **Blocking before framing.** Decide what the bodies do in the space, then place the camera, then compose.
3. **One focal point per frame.** Everything else supports it or stays quiet.
4. **Intensity follows the story.** Low contrast in the setup, the most at the climax, back down at the end.
5. **Value first, colour second.** The clay labels each character and prop with a colour (in a colour film); brightness carries edges and the focal hierarchy. The real colours and their contrast come from the Omni prompt and references and are not guaranteed, so never let hue carry the hierarchy alone.

## Decision procedure

Copy and fill this per shot (or per sequence for step 1):

```
- [ ] 1. Story moment: what happens, what must the viewer see first?
- [ ] 2. Intensity level (1-4, or 1-2 for resolution), from the table below
- [ ] 3. Film shape: 9:16, 16:9, or 2.39 inside 16:9 (fixed for the film)
- [ ] 4. Space type and which components carry contrast (see Choosing space and contrast)
- [ ] 5. Pattern (one main, at most two supporting) from references/patterns.md
- [ ] 6. Block it: figure positions, depth planes, camera, as percentages of the full frame
- [ ] 7. Clay greys per element (in a colour film, a colour for each character and prop; references/clay-values.md)
- [ ] 8. Check: grey thumbnail and squint test, safe zones, edge margin, neighbour gaps (12 grey film, 15 colour film)
```

If a check fails, change the Blender block or the clay values and re-render the clay. Do not try to fix it in the Omni prompt. Whenever you give a fix, say its route in one line: fix in the Blender block and the clay values, re-render the clay, then restyle again; not an Omni prompt change.

### Intensity levels

Visual intensity is how hard the image pushes the viewer. Raise it by increasing difference (contrast) between elements; lower it by making elements alike (affinity). Map it to the story beat:

| Beat | Level | Space | Subject-ground gap | Lines and movement | Pattern tendency |
|---|---|---|---|---|---|
| Setup, ordinary world, rest | 1 | flat or limited | 20-30 | horizontals and verticals; static or slow | centred or thirds, negative space, pillow shot |
| Disturbance, first doubt | 2 | still calm, one element breaks the affinity | 30-40 | one diagonal or one off-direction mover | frame within frame, foreground occlusion |
| Rising conflict | 3 | deeper | 40-55 | diagonals, converging lines, more moving parts | depth stacking, leading lines, standoff |
| Climax | 4 | deepest, or deliberately ambiguous | 55-75, with the frame's full range in use | canted or diagonal, scale and direction in conflict | low or high angle impact, extreme scale contrast |
| Resolution | back to 1-2 | flat or open | 20-35 | horizontal again | wide resolution, final solitary frame |

Gaps are brightness differences on the 0-100 scale in [references/clay-values.md](references/clay-values.md), the same in a colour film (a colour's brightness is its luma). They are starting values to calibrate with a test render, not guarantees, and they are read on the clay as rendered (lit by default), not on the base values in the values file. Treat the gap as a band: under it the subject blends, well over it the shot reads a level higher than the beat.

Rules that keep the curve working:
- **Spend contrast once per shot.** Push one or two components hard (usually tone, plus scale or depth), name them, and say the rest stay simple. Three or more is noise. Contrast everywhere reads as noise, not climax.
- **The climax needs somewhere to climb from.** If every shot is level 3, level 4 has no room. Check the whole sequence's levels in a row before blocking any single shot.
- **Return with a difference.** Resolution restores the setup's calm but changes one thing (an object moved, a figure now centred), so the return means something.
- **A hook shot in a short** (the first seconds) may borrow one high-contrast element, a strong value separation or a bold scale, without going to level 3. Keep the rest calm.

## Choosing space and contrast

Pick the space type from the intensity level; the camera skill handles the lens that produces it.

| Space | How it reads | In the clay |
|---|---|---|
| Deep | high intensity, pursuit, awe | planes stepped in brightness, converging lines, strong size ratio near to far |
| Flat | low intensity, formality, distance between people | planes the same size and similar grey, frontal staging, horizontals |
| Limited | stacked flat layers (long lens) | few planes, close greys, little overlap tricks |
| Ambiguous | unease, dream, disorientation | planes whose grey order contradicts their size order, no clear horizon |

Then say which other components carry the contrast and which stay affine: **line** (straight, curved, converging), **shape** (simple to complex, round vs angular), **tone** (the clay's brightness), **colour** (labels in the clay of a colour film; the real colours are planned for the Omni prompt), **movement** (directions, speeds, who moves and who holds), **rhythm** (cut length and repetition across shots). Details are in [references/theory.md](references/theory.md).

## Focal point and hierarchy

- **Rank the eye's order.** Size, then contrast, then colour, then position decide what is seen first. In the clay, tone (brightness) is the contrast you control: the focal subject takes the frame's extreme value (the lightest or the darkest) against a ground of the opposite side.
- **Isolate it.** Give the focal subject a clear ground area around it: no other element of similar grey, no strong edge crossing its head or hands, no bright small thing elsewhere that pulls the eye.
- **Faces and hands outrank bodies.** If the story is in a face or a held object, that grey and its ground carry the frame, even when the subject is small.
- **Big beats small unless tone says otherwise.** A large element draws the eye by size. If the small subject must win, give it the extreme grey and the cleanest ground, and give the large element a quiet grey close to the ground (a mass, not a flash).
- **Look direction and motion count.** Eyelines, a pointing limb and a moving figure each pull the eye; point all of them at the focal subject or none.

## Staging in depth

Block three planes and give each a role and a value (adapted from the three-layer approach in `shot-composition`):

| Plane | Role | Clay treatment |
|---|---|---|
| Foreground | framing or overlap; usually not the subject | one or two masses, either near the ground grey (quiet) or at the opposite extreme from the subject (a dark frame), never a bright small spot |
| Midground | the subject and its action | the extreme grey of the frame |
| Background | place and mood | a narrow band of greys, drifting toward the ground tone with distance so depth reads |

Overlap is the cheapest depth cue in clay: a nearer element partly covering a farther one only reads if their brightness differs (15 or more in a colour film, 12 in a grey film). Keep at most three planes plus a sky or backdrop, and at most five distinct greys or colours in a shot. Drift never breaks the gap (12 grey film, 15 colour film) wherever a far plane touches the ground.

**Two or more figures.** Put them on different planes: one nearer, larger, and overlapping the other where the beat is about being seen or hidden. Do not line them up on one feet line facing the camera unless the beat is formal (see the Flat row). Their eyelines and the gap between them state the relationship, so pick it from [patterns.md](references/patterns.md) (proxemic distance, averted gaze) before you block.

## Negative space, frames within frames, leading lines

- **Negative space** is a decision: calm (level 1, room to breathe), loneliness (small subject, large empty ground), or pressure (the same emptiness with the subject squeezed to one edge). Put the lead room in the direction the subject looks or moves.
- **Frame within frame** (door, window, arch, gap between two masses): the frame must differ from the subject in brightness, and the subject must sit clearly inside it. Frames nest cleanly in 16:9; in 9:16 use tall frames (doors, shafts, gaps between trunks).
- **Leading lines** point at the subject, not past it. They need to be visible as a value or edge step in the clay (a path lighter than its verge, a wall edge darker than the wall). In 9:16 the strong line is vertical or a converging line into depth; in 16:9 it is horizontal or a receding diagonal. See [references/film-shapes.md](references/film-shapes.md).

## Film shapes in brief

Full detail, numbers and the restack method are in [references/film-shapes.md](references/film-shapes.md).

| | Vertical 9:16 | Widescreen 16:9 | 2.39:1 inside 16:9 |
|---|---|---|---|
| Frame | tall, narrow, UI covers top and bottom | wide, calm margins | a central band about 74% of the frame height; bars added in the edit |
| Where to put key shapes | the central band between the UI zones, centre of mass a little above middle | anywhere inside about 5% margins | inside about 16%-84% of the height (the band, with a few percent spare for Omni's zoom); nothing key in the top or bottom 13% |
| Figures | 1-2 at medium or closer; more only stacked in depth | 2-4 side by side | two- and three-shots fit naturally; one figure plus wide space is strong |
| Depth reads by | height in frame, overlap, scale, vertical lines | lateral layers, receding diagonals, horizon | lateral layers; little height to stack, so use scale and overlap |
| Headroom | tight to moderate; UI takes the top, so keep faces out of it | normal | small, since the band is short |
| Lead room | little horizontal space, so lead vertically or into depth | generous | generous |

Restack, do not crop: a 16:9 layout becomes 9:16 by re-blocking (side-by-side figures become stacked in depth or up the frame), not by cutting the sides off. Choose the shape once per film and block every shot for it.

## Worked examples

### Vertical 9:16, climax (level 4): a large chaser, a small subject

- **Moment:** {SUBJECT} sprints from {CHASER}; the viewer must feel the size gap and still follow {SUBJECT}.
- **Space and contrast:** deep space; contrast carried by tone and scale; line and rhythm held simple.
- **Pattern:** extreme scale contrast (one main pattern), seen from a high angle, with the path as a supporting converging line.
- **Block (percentages of the full frame):** {SUBJECT} at x 42%, y 62%, inside the safe band (above the bottom UI zone), small, running down-frame toward the camera, with a small side lead room (about 12% of the width). {CHASER} looms from the top as a huge mass, filling the top 45% and bleeding off the top edge (a plain mass may bleed; key shapes may not); its eyes sit at y 22% and at least 10% in from the sides, below the top UI zone. The path runs up from the bottom centre and converges between them.
- **Clay greys (a grey film):** ground 35; {SUBJECT} 92 (the only light extreme, gap 57); {CHASER} 22 (a quiet dark mass, gap 13 from the ground, 70 from {SUBJECT}); far backdrop 58; side foreground masses 48 (13 above the ground). Five greys, range 22-92.
- **Check:** grey thumbnail: the eye lands on the light spot first, then reads the dark mass above it. No two touching elements within 12 grey steps (15 in a colour film) on the lit clay frames; the chaser's 13 from the ground is a base value, so read it there and adjust if the light closes it. {SUBJECT} is clear of the bottom 17% and the right UI strip, and about 4% off every edge.

### Widescreen 2.39 inside 16:9, calm setup (level 1): a two-shot

- **Moment:** {A} and {B} sit apart; the gap between them is the story.
- **Space and contrast:** flat space, affinity everywhere; the only contrast is the gap itself.
- **Pattern:** proxemic distance plus negative space; the table as a divider.
- **Block:** the band runs from 12.8% to 87.2% of the frame height; key shapes stay inside about 16%-84%. {A} at x 30%, {B} at x 66%, eyes at y 38% (the upper third of the band). Table low between them. Lead room: both look toward the centre.
- **Clay greys (a grey film):** ground 78; table 64; {A} 48; {B} 52. Neighbours (table vs figures, table vs ground) are 12 or more apart (15 in a colour film); {A} and {B} are separate, so they may be alike, which says they are equals. Whole range 48-78 keeps it level 1.
- **Check:** nothing key sits in the bars; the set above and below the band stays quiet at the ground grey (78) and the layout is not a crop of another shape, since the bars are added in the edit; the empty ground between the figures is the largest area of unbroken grey; no line or edge crosses the gap. Each figure's gap to the ground (30 and 26) sits in the level 1-2 band.

## Handoff note

When the camera agent or the director passes a composition plan to the layout agent, use this shape so the clay can be built and judged from it:

```
Shot: S__   Shape: 9:16 | 16:9 | 2.39 in 16:9   Beat / level: ____
Space: deep | flat | limited | ambiguous      Pattern: ____ (one main, at most two supporting)
Focal subject: ____ at (x%, y%) of the full frame; lead room toward ____
Planes: foreground ____ / mid ____ / background ____
Contrast on (one or two): ____    Affine: ____
Clay values (greys; in a colour film a colour for each character and prop): subject __, ground __, plane2 __, plane3 __, (others) __
Safe zones respected: yes/no   Edge margin: ≥4% for key shapes (masses may bleed)
```

## Reviewing a frame

Use [references/diagnosis.md](references/diagnosis.md). Judge the clay frame and the restyled frame by the same questions: where does the eye land first, is that the intended focal subject, does the brightness separate the planes, is anything key inside a UI zone or a bar. Report each flaw with a severity (high / medium / low, as in diagnosis.md; a subject that blends into its ground or sits in a UI zone is high) and its fix route (change the block or the clay values, re-render the clay, restyle again), not a prompt change.
