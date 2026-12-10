# Visual styles

Choose the look before you make any reference image. Every sheet is generated in it, so changing it later means regenerating everything.

## Contents

- How style works in a story-shorts project
- What a style lock contains
- Rules that keep a style stable
- Starting from existing art
- Choosing a style
- Catalogue
- Sources

## How style works in a story-shorts project

1. Pick a family from the catalogue below.
2. Copy `02_references/style/_template/style.md` to `02_references/style/style.md`. Paste the family's lock into **Locked style** and adjust it: palette, detail level, what your source art looks like.
3. In your jobs file set `"style_suffix": "@02_references/style/style.md#Locked style"`. `story-shorts refs` appends it to every image prompt. A job can opt out with `"use_style": false`.
4. Generate the style frame and style guide first (the `style_frame_hero` and `style_guide` jobs). Check them before any character sheet.
5. `story-shorts prompts` pastes the same locked words into the STYLE line of every shot's prompt, then the **Motion feel** line (`shots.json` reads both from `style.md`). Attach `style-frame.png` when a clip drifts.

The worked example is `02_references/style/example_style.md`, in a project made with `story-shorts init --with-example`.

## What a style lock contains

| Part | Examples |
|---|---|
| Medium or technique | needle-felted wool stop-motion · watercolour on paper · cel-shaded 2D |
| Line | no outlines · thick uniform black outline · loose graphite lines |
| Shape language | round and soft · chunky · angular |
| Palette | warm reds and creams with muted forest greens |
| Surface and texture | fuzzy wool fibres · visible paper grain · thumbprints in clay |
| Detail level | simple, few details · high detail |
| Base grade | soft contrast, lifted blacks, muted saturation · fine film grain · no filter |
| Negatives | not photorealistic · no 3D shading · no gradients |

**Leave out** lighting, time of day, weather, mood changes and camera. Those change from location to location and shot to shot, and character sheets need flat, even light (`STANDARDS.md` in the art-designer skill). The lock says *how* things are drawn, not *what the scene feels like*. **Give the base grade:** contrast, black level, saturation, grain and any filter. It is the one grade that never changes. Each mood key of the colour script changes it, and the style frame shows it.

**Motion feel** is separate because still images have no motion: smooth · animated on twos · stop-motion stutter · handheld wobble.

## Rules that keep a style stable

1. **Same words, every prompt.** Paste the lock. Don't paraphrase it. Switching between near-synonyms such as "cartoon" and "illustrated" introduces drift ([veo3ai animation guide](https://www.veo3ai.io/blog/veo-3-animation-guide-2026)).
2. **Describe the look; don't lean on a name.** "Pixar-style" or "Ghibli-style" is a shortcut that means different things to different models and gives you nothing to adjust. The adjectives carry over from shot to shot. Never name a living artist.
3. **One dominant style, at most one accent.** Two equally weighted styles "often produce results that commit to neither" ([veo3ai](https://www.veo3ai.io/blog/veo-3-animation-guide-2026)). Name the dominant one first.
4. **Watch for photoreal creep.** Google's own team found Veo's first pass "too photorealistic" for their painterly short ([Dear Upstairs Neighbors](https://blog.google/innovation-and-ai/models-and-research/google-deepmind/dear-upstairs-neighbors/)). For any stylized look, add "not photorealistic" to the lock. If a clip still drifts, attach the style frame and move the STYLE line to the top of the prompt.
5. **Fewer details drift less.** Every stripe, button and freckle is something the next clip can get wrong. Simple shapes and a short palette survive more generations.
6. **Images beat words for style.** The award-winning AI films all fed in human-made art: drawings, rough animation, photos ([award-winning shorts](award-winning-shorts.md#ai-films)). Your style frame, style guide and existing art are your strongest controls.
7. **Expect texture to vary between takes.** Make 3–5 takes of key shots in handmade styles ([OpusClip on claymation](https://www.opus.pro/blog/claymation-ai)), and pick the one that matches the style frame.
8. **Reference-sheet rules don't change with the style.** Plain light-grey background, flat light, no text, whatever the look. A pencil or paper style may draw the paper itself, which is fine if the background stays plain.

## Starting from existing art

If `raw/` holds drawings or photos of your characters, decide first whether the film should **match** them or **redesign** them.

- **Match:** write the lock from the art: its line, fills, palette and texture. Attach the art as a `ref` on the style-frame and portrait jobs.
- **Redesign:** attach the art as a `ref` on the portrait job and prompt "Redesign this character in the rendering style below. Keep its shapes, proportions and colours." Record what to keep in the character's **Source art** section.

Don't mix: if one character comes from a flat cartoon and another from a plush-toy photo, pick one family and redesign the other to match.

## Choosing a style

| Story feels like... | Consider |
|---|---|
| Cozy, bedtime, winter, holiday | felt or knitted stop-motion · coloured pencil and crayon · watercolour storybook · claymation |
| Kids' comedy, mascot, loop | flat 2D cartoon · plush toy · claymation · stylized 3D |
| Family adventure | stylized 3D · anime · watercolour storybook |
| Memory, grief, quiet drama | watercolour · pencil · charcoal and ink · restricted palette |
| Horror, mystery | photoreal · handheld · charcoal and ink · silhouette |
| Myth, fable, folk tale | paper cutout · silhouette · painterly |
| Action | anime · graphic novel · stylized 3D |
| Nature-documentary parody | photoreal |

Then check it against your narration choice ([`narration-styles.md`](narration-styles.md)):

- **Characters that speak on screen need mouths that can move.** Stylized 3D, claymation, anime and flat 2D lip-sync well. Plush toys with embroidered mouths, needle-felted characters, silhouettes and photoreal animals don't, or look uncanny when they do. Pair those with narration or a wordless film.
- **Wordless films need readable faces and bodies.** Big eyes, clear silhouettes and strong poses carry the story. Styles with tiny or fixed faces work better narrated.
- **Abstract or loose styles** (painterly, pencil, watercolour) can blur identity from shot to shot. A narrator can carry who-is-who where the picture can't.

## Catalogue

Each **lock** is a starting point. Copy it into `style.md` and adjust. All of them end with `No text, no watermark, no logos.`, which is left off below.

### Realistic

#### Cinematic photoreal
- **Look:** live-action film. Real materials, shallow depth of field, film grain.
- **Lock:** `Rendering style: photorealistic live-action film look, natural skin and fur texture, real-world materials, shallow depth of field, subtle 35mm film grain, natural colour grade.`
- **Motion feel:** real-time live-action motion, steady cinematic camera.
- **Fits:** drama, mystery, thriller, realistic animals, nature-documentary parody.
- **Watch for:** identity drift is most visible on real faces. Talking photoreal animals look uncanny, so narrate over them instead. Hands, text and small objects get closer scrutiny.

#### Handheld phone / found footage
- **Look:** shot on a phone by someone inside the story.
- **Lock:** `Rendering style: photorealistic smartphone footage, natural available light, mild compression, small auto-exposure shifts, vertical phone framing.`
- **Motion feel:** handheld with slight wobble and quick reframes.
- **Fits:** first- or second-person POV, horror, mockumentary, "caught on camera".
- **Watch for:** pairs naturally with first-person narration. Keep the camera operator's height and hand consistent.

### 3D and handmade

#### Stylized 3D feature animation
- **Look:** polished CG with soft, sculpted shapes. This is the Mira example.
- **Lock:** `Rendering style: stylized 3D animated feature-film look, soft global illumination, gentle subsurface shading on skin, clean appealing shapes, rich warm palette, high detail.`
- **Motion feel:** smooth, appealing character animation with soft follow-through.
- **Fits:** family adventure, comedy, pets, almost anything.
- **Watch for:** it drifts toward a generic look. A specific palette and shape language keep it yours.
- **Award example:** *Bao*, *Piper*, *War Is Over!* (Oscar winners, CG).

#### Claymation
- **Look:** plasticine puppets on a miniature set.
- **Lock:** `Rendering style: handmade stop-motion clay animation, plasticine characters with visible thumbprints and tool marks, slightly imperfect surfaces, miniature handcrafted set with felt grass and paper props, matte finish. Not photorealistic, no smooth CG surfaces.`
- **Motion feel:** stop-motion on twos, a slight stutter between frames. Guides disagree on 12 fps versus 24 fps phrasing, so test both ([OpusClip](https://www.opus.pro/blog/claymation-ai)).
- **Fits:** cozy daily life, comedy, kids, holiday, mascots. A poor fit for urgent or sleek content (OpusClip).
- **Watch for:** fingerprints that swim across the surface, and texture that changes between takes. Make 3–5 takes.
- **Award example:** *The Girl Who Cried Pearls* (stop-motion puppets, Oscar 2026).

#### Felt and knitted stop-motion
- **Look:** needle-felted wool characters, knitted props, a set made of fabric and card.
- **Lock:** `Rendering style: handmade needle-felted wool stop-motion, soft fuzzy fibres with stray strands, knitted and crocheted fabric details, miniature set built from felt, wool and cardboard, matte soft textures, simple rounded shapes. Not photorealistic.`
- **Motion feel:** gentle stop-motion on twos.
- **Fits:** winter and Christmas, bedtime, woodland animals, any story where a fabric object matters.
- **Watch for:** effects such as snow, water and fire. Keep them in the same material world: "snow made of cotton wool and white felt". Watch for felt turning into real fur.

#### Plush toy / miniature photography
- **Look:** soft toys photographed on a tiny set.
- **Lock:** `Rendering style: soft plush-toy characters made of velvety minky fabric with embroidered eyes and visible seams, posed on a handcrafted miniature set, macro toy photography, shallow depth of field, soft pastel palette. Not real animals.`
- **Motion feel:** small puppet-like movements, gentle stop-motion.
- **Fits:** toddler content, kawaii, mascots, toy and merch tie-ins.
- **Watch for:** plush turning into real animals, so keep "Not real animals." Embroidered mouths can't lip-sync, so narrate or go wordless.

### 2D

#### Flat 2D cartoon (kawaii / vector)
- **Look:** thick outlines, flat fills, simple round shapes.
- **Lock:** `Rendering style: flat 2D cartoon, thick uniform black outlines, flat solid colour fills with no gradients or shading, simple rounded shapes, big heads and small bodies, bright cheerful palette, simple flat backgrounds. Not 3D, not photorealistic.`
- **Motion feel:** simple, bouncy 2D animation with held poses, on twos.
- **Fits:** kids, comedy, loops, mascots.
- **Watch for:** the model adding 3D shading or gradients, outlines changing thickness, and backgrounds becoming detailed.
- **Award example:** *Feast*. It's CG, but rendered as flat, line-free colour shapes.

#### Anime / cel-shaded
- **Look:** clean line art, two-tone hard shadows, painted backgrounds.
- **Lock:** `Rendering style: 2D cel-shaded anime, clean thin line art, hard-edged two-tone shadows, expressive eyes, richly hand-painted backgrounds.`
- **Motion feel:** held poses with snappy key motion, wind moving hair and grass.
- **Fits:** action, adventure, romance, slice of life.
- **Watch for:** line weight jitter between frames, and face proportions drifting from shot to shot. Keep the expression sheet attached for close-ups.

#### Watercolour storybook
- **Look:** a picture book come to life.
- **Lock:** `Rendering style: hand-painted watercolour storybook illustration, soft bleeding edges, transparent colour washes, visible paper grain, loose ink linework, gentle muted palette with white paper showing through. Not 3D, not photorealistic.`
- **Motion feel:** slow, gentle movement. Paper texture stays still while characters move. Test this phrase.
- **Fits:** bedtime stories, fables, gentle emotion, narrated stories.
- **Watch for:** paper texture sliding over moving shapes, and edges going digital-clean.
- **Award example:** *The Boy, the Mole, the Fox and the Horse* (pencil with watercolour-look backgrounds). *If Anything Happens I Love You* (watercolour backgrounds).

#### Pencil / graphite sketch
- **Look:** a sketchbook drawing that moves.
- **Lock:** `Rendering style: hand-drawn graphite pencil sketch on off-white paper, loose expressive lines, hatching and cross-hatching for shading, faint construction lines, monochrome grey tones only. Not coloured, not 3D, not photorealistic.`
- **Motion feel:** hand-drawn animation with a slight line boil, where lines redraw a little each frame.
- **Fits:** memories, flashbacks, dreams, biography, melancholy. It works well as an accent for a flashback inside another style.
- **Watch for:** colour creeping in (keep "monochrome ... only"), heavy line boil, and loose lines losing the face. Attach a clean portrait for close-ups.

#### Coloured pencil and crayon
- **Look:** soft, grainy, childlike texture in every fill.
- **Lock:** `Rendering style: hand-drawn coloured pencil and wax crayon on textured paper, soft grainy strokes, gentle pastel colours, visible pencil texture inside every fill, simple soft-edged shapes. Not 3D, not photorealistic.`
- **Motion feel:** hand-drawn, on twos, slight line boil.
- **Fits:** winter, childhood, nostalgia, Christmas.
- **Award example:** *The Snowman* (pastels and crayons, Oscar-nominated). *The Man Who Planted Trees* (coloured pencil on frosted cels, Oscar winner).

#### Charcoal and ink (restricted palette)
- **Look:** high-contrast black and white, smudged edges.
- **Lock:** `Rendering style: charcoal and black ink wash on paper, high contrast, smudged soft edges, deep blacks and paper-white highlights, monochrome.` Add one accent colour if the story has a key object.
- **Motion feel:** hand-drawn, slight smudge between frames.
- **Fits:** grief, war, history, horror, quiet drama.
- **Award example:** *Paperman* (black and white with one red accent). *If Anything Happens I Love You* (mostly black and white).

#### Paper cutout / collage
- **Look:** layers of cut card, like a pop-up book.
- **Lock:** `Rendering style: layered paper cutout animation, characters and sets cut from coloured card and textured paper, visible paper fibres and torn edges, soft drop shadows between flat layers at different depths. Not 3D-modelled, not photorealistic.`
- **Motion feel:** cutout animation where parts slide and rotate on flat layers, with a slight stop-motion stutter.
- **Fits:** fables, folk tales, explainers, kids.
- **Watch for:** layers flattening into one plane, or turning into rounded 3D.

#### Painterly (oil, gouache, paint on glass)
- **Look:** a moving painting with visible brushstrokes.
- **Lock:** `Rendering style: painterly oil-paint animation, visible thick brushstrokes, rich blended colour, soft edges, textured canvas. Not photorealistic.`
- **Motion feel:** brushstrokes shift gently between frames, like paint on glass.
- **Fits:** dreams, the sea, poetry, emotional peaks, narrated pieces.
- **Award example:** *The Old Man and the Sea* (paint on glass, Oscar winner). *The Windshield Wiper* (painted look mixed with 3D, Oscar winner).

#### Graphic novel / comic
- **Look:** bold ink, halftone dots, flat muted colour.
- **Lock:** `Rendering style: graphic novel illustration, bold black ink lines, halftone dot shading, flat muted colours, strong shadow shapes. No speech bubbles, no lettering.`
- **Motion feel:** limited animation with held dramatic poses.
- **Fits:** action, noir, mystery.
- **Watch for:** the model adding speech bubbles and captions. Keep the negatives.

#### Silhouette / shadow puppet
- **Look:** black cut-paper figures against a glowing coloured backdrop.
- **Lock:** `Rendering style: black paper silhouette cutouts against a glowing coloured gradient backdrop, intricate lace-like cut details, no interior detail on the figures.`
- **Motion feel:** cutout puppet motion, jointed limbs.
- **Fits:** myths, folk tales, ghost stories, flashbacks.
- **Watch for:** characters can only be told apart by outline, so design distinct silhouettes. No lip-sync, so narrate.

#### Pixel art
- **Look:** retro game graphics.
- **Lock:** `Rendering style: 16-bit pixel art, crisp square pixels, limited palette, no anti-aliasing, side-on game-like view.`
- **Watch for:** video models rarely hold a true pixel grid. Pixels blur and change size as the camera moves. Keep the camera locked off, or pixelate a smooth 2D clip in the edit.

### Hybrid

#### 2D characters in a handmade world
- **Look:** drawn characters inside a physical miniature set, or flat-rendered CG.
- **Lock:** name the dominant layer first, for example `Rendering style: hand-drawn 2D characters with soft coloured-pencil texture placed inside a handmade miniature stop-motion set of felt, wood and card.`
- **Fits:** a premium, crafted feel for seasonal and brand stories.
- **Watch for:** the model merging the two layers into one. Keep a reference of each layer attached.
- **Award example:** *The Bear & The Hare* (John Lewis, 2013: hand-drawn characters with stop-motion sets, a D&AD Wood Pencil). *Paperman* (2D line over 3D).

## Sources
- [17 Viral AI Video Styles of 2026, OpusClip](https://www.opus.pro/blog/viral-ai-video-styles-2026)
- [Veo 3 animation guide 2026, veo3ai.io](https://www.veo3ai.io/blog/veo-3-animation-guide-2026)
- [Claymation AI, OpusClip](https://www.opus.pro/blog/claymation-ai)
- [How animators and AI researchers made "Dear Upstairs Neighbors", Google](https://blog.google/innovation-and-ai/models-and-research/google-deepmind/dear-upstairs-neighbors/)
- [Generative media style library, Descript](https://help.descript.com/hc/en-us/articles/38625352821389)
- Film facts: see the sources in [`award-winning-shorts.md`](award-winning-shorts.md#sources).

Most of these are vendor blogs. Treat their prompt phrases as starting points to test, not guarantees.
