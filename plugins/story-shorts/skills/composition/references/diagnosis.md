# Failure diagnosis

## Contents
- How to use this file
- Diagnosis order
- Symptom table
- Reviewing a frame
- Report format
- Fix routes

## How to use this file

Use it when a clay frame or a restyled frame looks wrong, or when asked to review a frame's composition. Composition faults are fixed in the Blender block (positions, camera) and the clay values (greys, or colours in a colour film), then re-rendered, and then the shot is restyled again. A prompt change cannot reliably fix them because Omni is asked to keep the shapes, positions and camera it was given.

## Diagnosis order

Go in this order, most common and cheapest first:

1. **Zone and margin.** Is anything key inside a platform UI zone (9:16), a 2.39 bar, or the outer 4% of the frame?
2. **Value separation.** Do the focal subject and its ground differ enough for the level? Do touching elements differ by 12 or more (15 or more in a colour film, in brightness)?
3. **Focal point.** Where does the eye land on the grey thumbnail (the thumbnail's brightness, in a colour film)? Is anything else larger, lighter or higher in contrast than the subject?
4. **Depth.** Are planes stepped in brightness? Does overlap read?
5. **Intensity.** Does the frame's level match its story beat and sit right in the sequence's curve?
6. **Shape fit.** Is the frame blocked for its film shape (figure count, lead room, line direction), or is it a crop of another shape?
7. **Pattern and lines.** Does the chosen pattern serve the moment; do the lines lead to the subject rather than out of the frame?
8. **Continuity.** Are colours, greys and positions stable across the shots of the scene (the camera skill covers the rest)?

## Symptom table

| Symptom | Likely cause | Fix |
|---|---|---|
| Subject blends into the ground in the clay; the restyle comes back muddled, outlines wander or the subject becomes part of the background | subject-ground grey gap too small | change the ground or the subject until the gap meets the level's threshold; clean the ground around the subject |
| Two touching elements fuse (a hand into a prop, a limb into a body, a figure into a wall) | neighbours within 12 grey steps (15 in a colour film) | separate by 12 or more, or 15 or more in a colour film; if the pair must look alike in the final, still keep a small gap |
| Two coloured elements fuse although their colours differ | equal brightness: hue alone gives no edge, and the clay comparison sees an edge only at 0.15 or more | change one colour so the pair differs by 0.15 or more in brightness (15 or more on the 0-100 scale) |
| Eye goes to the background | a background item has the extreme grey, a bright small patch, or high local contrast | pull it toward the ground; move the extreme to the subject |
| Eye has no landing point | several elements of equal grey and size | pick the focal subject, push the rest toward the ground |
| Frame looks flat when it should be deep | planes share a grey; no overlap; no size ratio | step the planes by 12-15 (15 or more in a colour film); add overlap; add a near mass |
| Two figures in a flat line facing the camera when the beat is a look, a hide or a find | staged as a portrait, not a beat | move one figure to another plane, turn a head or body toward the other, re-render the clay or remake the frame |
| Frame looks busy or like noise | more than five greys or colours, contrast on every component | cut the palette; keep contrast on one or two components |
| Climax reads like the setup | narrow tonal range, calm lines, flat space | widen the range; add scale contrast and a diagonal; remove one competing element |
| Setup feels like a fight | too much contrast too early | narrow the range; flatten; keep the line horizontal |
| Subject small and lost in a wide shot | no isolation or small gap | enlarge the subject, clean the ground, give the extreme grey; the camera skill also warns that Omni can enlarge small characters, so design them clearly bigger in wide frames |
| Large element steals the shot from a small subject | the large element has high contrast with the ground | move the large element's grey close to the ground (about 15 on the lit clay, never under 12 in a grey film or 15 in a colour film); keep the subject at the extreme |
| Face or key action under the platform UI (9:16) | the layout was blocked on the full frame | move up into the stage (about 6%-82% height); eyes about 25-35% from the top |
| Key shapes in the 2.39 bars, or the subject touches the band edge | the layout was blocked on the full 16:9 | move into the band (about 16%-84% height); re-block, do not crop |
| Figures too small or too many in 9:16 | a wide layout reused | restack in depth; cut figures to one or two; see film-shapes |
| Lead room missing, the subject looks into the edge | the subject placed centrally with a side gaze | shift the subject, or lead vertically in 9:16 |
| A line or edge passes through the subject's head or neck | a tangent (horizon, wall edge, pole) | shift the camera or the element a few percent; avoid kissing edges |
| Leading lines point out of the frame | the lines end beyond the subject | end them at the subject, or turn them with a bend |
| Depth reads backward (a far thing looks near) | brightness order against size order, by accident | reorder the brightness so nearer is stronger; make ambiguity deliberate or remove it |
| Hierarchy depends on colour; it fails when the restyle's colour comes back weak | no brightness gap on the colour pair | give the pair a brightness gap as well (15 or more in a colour film) |
| The colour accent has the same brightness as its neighbour | one brightness for two meanings | separate the brightness (grey film: 12 or more; colour film: 15 or more) |
| A frame feels wrong between cuts, with no single flaw | the intensity jump between shots | compare each shot with its neighbours; smooth or sharpen on purpose |
| Pattern mismatched to the beat (a central formal frame in a chase) | the pattern chosen from habit | return to the story moment; pick from the quick-pick table |

## Reviewing a frame

1. State the intended focal subject and level (from the plan, or infer and say so).
2. Make a grey thumbnail about 150 px wide. Say where the eye lands first and second.
3. Compare with the intended order. If different, name the element that wins and why (size, grey, position).
4. Check the zones or bars, the 4% margin, headroom and lead room for the film's shape.
5. Check neighbour gaps and plane steps by sampling the clay if it is available: the lit frames as rendered, not the base values in the values file.
6. Check the level against the sequence's neighbours.
7. List flaws, each with a severity, and a fix route.

Severity: **high** when the story or the focal subject is not readable (a subject that blends into its ground is high), or any part of a key shape is outside the 2.39 band (the letterbox bars are cut off in the export, not estimated); **medium** when the read is slow, or the intensity is off by a level; **low** when a polish detail (a tangent, a slightly noisy background).

The 9:16 UI zones are third-party estimates, unlike the bars: a key shape clearly inside a zone is **high**; one near or touching a zone is **low**.

## Report format

```
Flaw: <what is wrong>  (severity)
Evidence: <what you see: the grey thumbnail result, sampled values, position>
Cause: <diagnosis item>
Fix: <change in the Blender block or the clay values, with numbers>
```

## Fix routes

- **Block change:** move a figure, change the camera, add or remove an element, shift a plane. Then re-render the clay.
- **Value change:** set new greys or colours and re-render. Check by sampling and by the thumbnail.
- **Restyle only:** appropriate only for texture, colour and light problems. If the restyled frame has the right shapes but a wrong colour or light, fix it in the prompt or references (the art designer's area), and keep the shapes.
- **Re-plan:** when the pattern or level is wrong for the beat, go back to the decision procedure's steps 1-5.
