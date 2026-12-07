# Choosing clay values

## Contents
- Why values matter here
- The scale
- Method in six steps
- Thresholds
- Per-level recipes
- Plane stepping and atmospheric drift
- Setting up the render and checking it
- Keeping colours and greys stable across shots
- Limits

## Why values matter here

The clay pass gives each element one flat value: a grey in a grey film; in a colour film, a named colour for each character and prop and a grey for the set. Omni restyles from it and is asked to keep the shapes and positions. Two consequences:
- **Edges come from brightness differences.** Where two touching elements share a brightness, there is no edge to keep, and the result is a merged or wobbling shape. In a colour film hue does not help: two colours of equal brightness fuse as surely as one grey.
- **The focal hierarchy that survives is the one in the brightness.** In a colour film the premise is that the clay labels identity with colour; brightness still carries edges and the focal hierarchy. Light and texture are invented by Omni from the prompt and references, and so are the real colours: the clay's colour only tells Omni which shape is which. Omni handles colour-coded clay on the user's report, and the route pilot's first take tests it. A hierarchy that depends on hue alone is a gamble.

## The scale

Use a 0-100 scale of rendered pixel brightness (0 black, 100 white; a colour's brightness is its luma). Keep every element's brightness between about 8 and 92, so nothing clips and the restyle still sees shape in the darkest and lightest areas. Differences ("gaps") are in the same units.

Every gap and band in this file, the level bands and the large-element gap included, is read on the clay as rendered. In this pipeline that render is lit by default, which moves the pixels away from the base greys you set, so judge on the lit frames; see Setting up the render and checking it. The level bands and the large-element (chaser) gap are provisional on lit clay: they come from base greys and a few lit tests, not a calibration.

## Method in six steps

1. **Choose the key.** Dark subject on a light ground, or light subject on a dark ground. Pick from the story: a dark figure on a pale field reads as lonely or small; a light figure in a dark space reads as hope or exposure. Keep the key consistent across the shots of a scene unless the story flips it.
2. **Fix the focal grey.** The focal subject takes an extreme of the frame: the lightest or darkest value present, on the side opposite to its ground.
3. **Set the ground.** Choose the ground grey so the subject-ground gap lands inside the level's band (the subject-ground column of the Intensity levels table in SKILL.md; the Thresholds table below gives only each level's minimum): below it the subject blends, far above it the shot jumps a level. The ground is the large area around and behind the subject.
4. **Assign the rest by role.** Rank the remaining elements by importance, from the focal subject down to background set and foreground masses. Less important elements move toward the ground grey; the foreground may instead take the opposite extreme as a dark frame, but only if it is large and quiet.
5. **Separate neighbours.** Any two elements that touch or overlap differ by at least 12 in a grey film and at least 15 in a colour film (brightness, whatever the hue). Elements that are apart in the frame may share a grey. Pieces of one role at different depths that the subject passes (a log and a rock, say) overlap in frame as one flat shape: give each its own role and grey or colour. `story-shorts check-clay` flags that overlap as `same_grey`. A new role makes the other shots' approved clay stale, so name those shots to the director.
6. **Limit the palette.** At most five distinct greys or colours in a shot, so each one means something. In a colour film give each character and prop one plain colour name; the set stays in neutral greys. Give the colours distinct brightness, and no two touching characters within 0.15 (15 here) of each other. Before you finish, list every touching pair with its gap and fix any pair under 12 (grey film) or 15 (colour film). A rule may carry the optional key `"measure": false`, which leaves an object (a ground, a backdrop, a prop that is no mass) out of `check-clay`'s set measurement; its grey is unchanged.

## Thresholds

| Pair | Minimum gap |
|---|---|
| Focal subject against its ground | level 1: 20; level 2: 30; level 3: 40; level 4: 55 |
| Touching or overlapping elements, any level | grey film: 12; colour film: 15 |
| Each depth plane against the next | grey film: 12-15; colour film: 15 or more |
| Focal subject against the next-strongest element in frame | 15 or more, so the second element cannot win |
| Whole frame range (lightest to darkest) | level 1: up to about 40; level 4: 70 or more |

The craft rule is 12 on a grey film, but the clay comparison sees an edge only at 0.15 or more (15 on this scale), so a colour film uses 15. Note that hue alone gives no edge: equal-brightness colours fuse, a red and a green of the same luma included. These are working defaults. Test one frame at 360p or on a still, adjust, and then fix the values for the film.

## Per-level recipes

- **Level 1 (calm):** narrow range, ground in the middle-to-light band, the subject a clear but gentle step darker. Everything affine: similar greys among background items.
- **Level 2 (disturbance):** same calm frame, with one element given a clearly different grey, so the eye notices the break.
- **Level 3 (rising):** widen the range. Step the planes (foreground darker, background lighter, or the reverse). A second element may sit between subject and ground to build tension.
- **Level 4 (climax):** subject at an extreme, ground at the other side, the antagonist or threat at a strong value too, so the two can be told apart by grey. Few elements; empty areas stay at the ground grey.
- **Resolution:** pull the range back in. Often the same key as the setup, with the subject's grey slightly different.

## Plane stepping and atmospheric drift

- Step the planes by 12-15 or more (15 or more in a colour film) so overlap reads as depth.
- Far planes drift toward the ground (or sky) brightness with distance. That is how aerial depth reads: contrast falls with distance.
- Foreground masses: either near the ground (quiet) or at the opposite extreme from the subject (a frame). A bright small foreground spot pulls the eye; avoid it.
- Large element against small subject: give the large element a grey close to the ground and the subject the extreme, so the subject-to-large-element gap is the biggest in the frame. The mass reads as a silhouette without outcompeting the subject. Aim for a gap of about 15 between the large element and the ground on the lit frames, never under 12 in a grey film or 15 in a colour film (the touching rule). As a working guide, keep it near that, roughly 20 at most, and if the grey thumbnail sends the eye to the mass first, pull it toward the ground. A dark character keeps its body at about 20 or more, so its eyes (about 8) still clear it by 12.
- Drift never breaks the touching rule: a far plane that touches the ground must still differ from it by 12 (15 in a colour film), so step it to the other side of the ground's value or merge it into the ground.

## Setting up the render and checking it

- **Judge the gaps on the clay as rendered, which is lit.** This pipeline renders the clay with a studio light, cavity and shadows by default, because that gave the best restyle in testing. The light shades each element around its base grey by the way its surfaces face, by about 25 points in tests: a floor seen from low down renders much darker than its base, a camera-facing wall lighter. So a pair that passes in the values file can merge on screen. Sample the lit frames per element and judge every gap and band there; see "Judge the gaps on the lit clay" in the grey rules of the `story-shorts:layout` skill.
- **Read the exact base greys on a flat render.** Flat, unlit materials (for example emission or a flat shader per element) with a **Standard** view transform put the base grey you set in the pixels. Use a flat still (the layout skill's `flat_still.py`) to check the values you set, not as the frame you judge the gaps on, and never switch the film's clay to flat for it. A Filmic or AgX transform remaps values and breaks the numbers.
- Check, in order:
  1. **Grey thumbnail.** Shrink the frame to about 150 px wide. Where does the eye land first? It must be the focal subject.
  2. **Squint or blur test.** Blur strongly. The focal subject and the second element must still separate, and the planes must still read as planes.
  3. **Edge test.** Run along every contact between two elements on the lit frames: gap of 12 or more (15 or more in a colour film)?
  4. **Zone test.** Overlay the safe zones (9:16) or the bars (2.39). Nothing key inside them.
  5. **Margin test.** Key shapes about 4% in from the frame edges, because Omni enlarges its input frames by a few percent, centred (see the camera skill).

## Keeping colours and greys stable across shots

Within a scene, give the same element the same colour or grey in every shot, so the restyle treats it as the same thing. In a colour film one colour means one role in every shot. Change a value between shots only when the intensity level or the key changes on purpose. This follows from how the restyle reads the clay; confirm on the first scene's test takes.

## Limits

- Colour planning (warm against cool, accent colours) belongs to the art designer and the Omni prompt. Colours in the clay are layout's labels; the art designer's real colours come from the prompt. Where a colour contrast matters to the story, also give that pair a brightness gap, so the shot still reads if the colour comes back weak.
- Light direction, rain, fog and glow are produced by Omni from the prompt. The clay can only hint: a lighter plane for fog, a brighter patch where a light source is. Patterns marked "Look" in the catalogue need the prompt and the art designer's light states, not the clay alone.
