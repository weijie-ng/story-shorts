# Style: <NAME>

Copy this file to `02_references/style/style.md`. Pick the style family in `visual-styles.md` in the director skill's `references/` folder first, then lock it here before you make any character sheet. Every reference image is generated in this style, so changing it later means regenerating everything.

## Files
- [ ] `style-frame.png` (the film's shape): the film's look in one frame, no characters
- [ ] `style-guide.png` (16:9): palette swatches, material samples, two lighting examples

## Style family
- **Family** (from `visual-styles.md`):
- **Why it fits this story:**
- **Source art it must match** (files in `raw/`, if any):
- **Accent style** (optional, only one, see "Mixing styles"):

## Locked style
`story-shorts refs` appends this quoted paragraph to every image prompt when the jobs file says `"style_suffix": "@02_references/style/style.md#Locked style"`. `shots.json` pastes the same words into the STYLE line of every prompt as `{STYLE}`. Never paraphrase it.

Describe how things are **rendered**: medium, line, shape, colour, surface. Keep lighting, weather and mood out. They belong to locations and shots, and character sheets need flat, even light. Give the base grade (the one grade the film keeps): contrast, black level, saturation, grain and any filter. A grade that changes during the film goes in `colour-script.md`, in this folder (copy `_template/colour-script.md`). Each key there only changes this base grade.

> Rendering style: <medium or technique>, <line quality>, <shape language>, <palette>, <surface texture>, <level of detail>, <base grade: contrast, black level, saturation, grain, filter>. <style negatives, e.g. not photorealistic, no 3D shading>. No text, no watermark, no logos.

## Motion feel
For video prompts only. Still images have no motion, so the generator doesn't read this unless you add it as a variable. `shots.json` pastes it after the locked style as `{MOTION}`.

> <e.g. animated on twos with a slight stop-motion stutter / smooth fluid character animation / handheld camera with gentle sway>

## Restyle sentence
The opening of every `blender` shot's restyle prompt; `shots.json` pastes it as `{RESTYLE}`. Copy the sentence from the art-designer skill (stage 2) word for word and change only `<the locked style>`, to the style family's short name. The skill has two forms: the colour-coded sentence for a film whose clay uses colour rules (the default for a new film) and the grey clay sentence for a grey film.

> <the colour-coded or grey clay restyle sentence from the art-designer skill, with the style family's short name for its locked style>

## Palette
| Colour | Used for |
|---|---|
| | |

## Never
- (e.g. glossy plastic surfaces, photoreal fur, lens flares, gradients on a flat 2D look)
