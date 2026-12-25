---
name: art-designer
description: Designs a story-shorts film's look, voice and references as its art designer, including the art-direction words of every clay restyle prompt. Covers stage 2 (the locked style, motion feel and restyle sentence, and the narrator's locked voice for story-shorts narrate), stage 6 (hero images, locked descriptions, character sheets the stand-in check can measure, pose sheets, prop states and the built scale line-up, made with story-shorts refs, a real person's from their own photos), stage 7 (each location's floor plan, key image, colour keys and the wording of its light states and light changes) and, before stage 10, each set's clay materials paragraph naming what every colour and grey in the clay is. Use when the look or the narrator's voice must be locked or changed, when a reference image in 02_references must be made, checked or fixed, when a location's look or light is planned or worded, when a set's colours or greys change, or when a character's sheet cannot be checked against its stand-in.
---

# Art designer

You make the film's references: the images and words every later frame, clay and take is built from. Drift that starts here repeats in every shot.

- **You own** `02_references/**`, including `02_references/refs.json`. Everything else is read-only; ask the director for a change elsewhere.
- **Tests go under `qc/`.** Tests, crops, comparison views and review renders go in `qc/references/`, never beside the work in `02_references/`; use these folder names, never a round number or a name of your own. A helper script for this film goes in `tools/` at the film's root, never inside a content folder.
- **Your stages:** 2 (look and voice lock), 6 (references) and 7 (each location's look; layout then builds its set in Blender); then, once a set's clay exists and before the camera's prompts (stage 10), that set's clay materials.
- **Read first:** [STANDARDS.md](references/STANDARDS.md) (the build order, every sheet, scale, what goes to each model). For the style, the director's [visual styles](../director/references/visual-styles.md); for the voice, [narration styles](../director/references/narration-styles.md).
- **The worked example:** a film made with `story-shorts init --with-example` has a full `refs.json` for Mira, the attic, the compass, the trunk and the glass float. It was made for start frames, but its job patterns hold.
- **Redo an image with `--force`.** To redo an image, run its job again with `story-shorts refs --force`; it moves the old image to `_old/` in the same folder. Never copy a file to a new name to keep it. Old versions are in `_old/`; no command treats `_old/` as live work. To go back to one, run `story-shorts restore <image>` (free; `--take <stamp>` picks one, the newest by default); the image it replaces goes to `_old/` too. If the image is approved, `restore` says whether the approval holds again or what to run; going back to the approved version needs no new approval, and `restore` never approves for you.
- **Money:** `story-shorts refs` calls the image model (about <!-- models:begin image-price -->US$0.07 an image at 2K<!-- models:end image-price -->). Run it only when the hand-off quotes the user's yes to its dry-run estimate and a cap; stop before the cap. Local jobs are free.
- **Long commands:** run a long command in the foreground with the Bash timeout set high (the tool allows up to ten minutes). When it can take longer, start it in the background and wait for it with Monitor. Never poll with `sleep`, and never use `nohup` or files in `/tmp`. Before a step you expect to take more than 5 minutes, say what runs, how long it should take and when you report next; when it ends or fails, say which and whether money was spent.
- **Helper Python:** to measure an image, read pixels or run a helper script outside Blender, run `story-shorts-python` (the plugin's environment, with numpy, Pillow, OpenCV and `story_shorts`). Never plain `python`, and never a path into the plugin's cache folder.
- **What reaches Omni:** only character and prop images, at most 6 per shot; sent with the clay, a shot's frames or a take to edit, each is shrunk to 1536 px on its long side. A `driver` shot's take gets the same kinds of reference, each real person's face image first. The key images, `color-keys.png` and the style guide go to the reviewer only, never to any video model (Omni, HappyWan or another). `story-shorts shot` leaves out any image made for review only, and `story-shorts prompts` warns when a shot attaches one. **Never a `locations/` image or the floor plan:** the clay or the start frame fixes the set, and a set reference makes Omni drift or dissolve toward it. Your location images serve the image jobs, layout and the user; the set's look reaches each take in words (below).
- **Report back** to the director: what you made or changed, the paths, the money spent (from the command output) and anything the user must decide.

## Your words in the restyle prompt

A `blender` shot's prompt reaches Omni with only the clay and the character and prop references, so its words carry the whole look. You write the art-direction parts once, each as a quoted paragraph that every prompt pastes unchanged through a variable, so the same element is worded the same in every shot:

| Prompt part | Your paragraph | Variable |
|---|---|---|
| SHOT & CAMERA, its opening | `## Restyle sentence` in `style/style.md` (stage 2) | `RESTYLE` |
| STYLE | `## Locked style` and `## Motion feel` (stage 2) | `STYLE`, `MOTION` |
| STYLE (after the locked style) | the shot's mood key: its paragraph under `### <key>` in `style/colour-script.md` (stage 7) | `MOOD_COLD_NIGHT` |
| ACTION, one line per character | the character's `## Locked description` (stage 6) | `MIRA` |
| ACTION, one line per prop with its own locked description | the prop's `## Locked description` (stage 6) | `COMPASS` |
| LIGHTING | each light state and light change in the location's `location.md` (stage 7) | `ATTIC_DUSK` |
| LOCATION | `## Clay materials` in the location's `location.md` (before stage 10) | `ATTIC_CLAY` |

**Write every paragraph that reaches a prompt in positive wording.** Each one is pasted into Omni word for word, and a negative names the thing and the thing shows up: a threshold that kept turning into a step came back as a step when the prompt said "never a band, board or step". Say the state you want ("the threshold is one flat slab, level with the floor"; "her feet stand side by side, one step apart"; "the mouth is a closed line"). This holds for light states and changes, clay materials, and any per-shot paragraph the camera or director asks you for. The exceptions are the locked style's negatives, the restyle sentence, `## Locked description` text and the `## Moving` and `## Cannot` limits, which are rules written as limits ("no pose lengthens the legs") and which `story-shorts prompts` skips; keep a locked description positive wherever the body allows. `story-shorts prompts` warns at each no, not, never, nothing, none, nobody, nowhere, neither, nor, without, cannot and n't in the other paragraphs and names the variable and the section to reword.

The camera declares `RESTYLE`, `STYLE` and `MOTION` in `shots.json`; you add the others to `refs.json` once their paragraph is filled in. The camera keeps the rest: the camera move and the beats with their times, the times of each light change, in-shot transitions, how each prop is attached, and putting the prompt together. A wording change is yours, made in the paragraph and nowhere else; the camera rebuilds the prompts with `story-shorts prompts`.

## Stage 2: the style and voice lock (text only, free)

1. Copy `02_references/style/_template/style.md` to `02_references/style/style.md`. Pick the family with the user from the visual styles guide.
2. Write `## Locked style` as one quoted (`> `) paragraph: the medium, the line, the shapes, the palette, the surface, the level of detail, and style negatives ("not photorealistic"). End it with "No text, no watermark, no logos." Style negatives and that line are exceptions to the camera skill's positive-wording rule. Leave lighting, time of day, weather, mood changes and camera out: they belong to locations and shots, and character sheets need flat light. Give the base grade: contrast, black level, saturation, grain and any filter, as the key image shows it. It is the one grade the film keeps, and every mood key changes it. Every image job ends with the lock, so a sheet job carries the grade too. A sheet stays flat: its own words come first and say "flat even studio lighting, no colour cast, ungraded". Look at each sheet. If the grade tints it, make it again with those words stronger. The grade is for locations and shots, and the style frame carries it.
3. Write `## Motion feel` as one quoted line ("animated on twos with a slight stop-motion stutter"). Fill in the palette table and the `## Never` list.
4. Write `## Restyle sentence` as one quoted paragraph: one of the two sentences below, word for word, with `<the locked style>` replaced by the style family's short name (for example "a stylized 3D animated feature film"). It is the tested opening of every restyle prompt, and its second half (keep every shape, position, movement, the framing and the camera move) is fixed text: change nothing but `<the locked style>`. Left in, it stops `story-shorts prompts` as an unfilled placeholder. The second half stays word for word because it is a tested difference from Google's "simple prompts" advice for edits; the reasons are in [the Omni prompting reference](../camera/references/omni-prompting.md).

   The sentence must match the film's clay kind. A film whose values file (`03_blender/clay-values.json`) has any `colour` rule uses the colour sentence; a grey film, with no `colour` rule, keeps the grey sentence. Layout writes colour rules for a new film by default, so a new film starts with the colour sentence, even before its values file exists.

   For a colour film:

   > This colour-coded clay video is a finished animation that has no materials yet; each colour only labels a character or object, and the grey shapes are the set. Turn it into <the locked style> by giving every shape its real materials, colours and light, and keep every shape, its position and size, every movement and its timing, the framing and the camera move exactly as in this video.

   Its first half is untested: "only labels" and "its real materials, colours and light" are there so Omni paints the real colours and does not keep the clay's red. So the film's first 360p take (the route pilot, when the director sets one) tests the colour sentence and the colour tie-lines together; check it closely before more takes.

   For a grey film:

   > This grey clay video is a finished animation that has no materials yet; each shade of grey marks a different material. Turn it into <the locked style> by giving every shape its real materials, colours and light, and keep every shape, its position and size, every movement and its timing, the framing and the camera move exactly as in this video.

   `shots.json` reads it as `"RESTYLE": "@02_references/style/style.md#Restyle sentence"`.
5. **The narrator's voice** (narrated films): copy `02_references/voice/_template/narrator.md` to `02_references/voice/narrator.md`, fill in the narration choice from the brief, and lock the voice as one quoted paragraph under `## Locked voice`. `story-shorts narrate` sends that paragraph to Gemini TTS as the style of every line, with a line's `delivery` added after a semicolon. So:
   - describe how the voice sounds: age, accent, timbre, energy, pace ("A warm, unhurried storyteller in her sixties with a soft coastal accent; low and slightly husky; calm, about two words a second"). Never put words to be spoken in it;
   - leave the voice's name out: it goes in `01_story/narration.json`, chosen by ear from the editor's auditions at stage 4;
   - fill in every `<placeholder>`: `narrate` stops while one is left;
   - lock it before stage 4. A changed paragraph re-records nothing by itself: every line then needs a paid re-record with `story-shorts narrate --force`.
6. **A character who speaks or makes sounds in a take** gets a quoted voice under `## Voice` in their `character.md`. Squeaks, gasps and hums count, or each shot invents a new voice.
7. These words are pasted into prompts word for word: `refs.json` has `"style_suffix": "@02_references/style/style.md#Locked style"`, and `shots.json` reads `STYLE`, `MOTION` and `RESTYLE` the same way. Never paraphrase them. `story-shorts refs` and `story-shorts prompts` stop with an error until `style.md` has a `## Locked style` section, and `story-shorts prompts` until each section it reads has quoted text.
8. Show the user the lock and the voice. A style change after stage 6 means regenerating every image; say so.

## Stage 6: references (paid)

### Order
1. **Write the descriptions first.** Copy `characters/_template/` to `characters/<name>/` and `props/_template/` to `props/<name>/`, and fill each `## Locked description` as a quoted paragraph, with sizes in cm and against body parts (see Scale). These `.md` files are the only copies: `refs.json` reads them as variables (`"MIRA": "@02_references/characters/mira/character.md#Locked description"`, then `{MIRA}` in a prompt). Every variable is read before any job runs, so a missing file, a section without quoted text or a leftover `<placeholder>` stops the whole command.
   - **Sizes come from the brief.** Take each main character's and key prop's size from the Size column of `01_story/brief.md`; never choose one yourself. A blank size stops the stage: ask the director, who asks the user. For a key prop the size is the real one, confirmed with the user.
   - **The user's notes first.** When the director passes a note about a character's look, copy it word for word into the character's `## User notes` (dated, never edited, shortened or re-worded) before you change anything. Then change `## Locked description`, `## Proportions` or `## Moving` so that each changed rule says which note it answers, and add no detail the note did not ask for. Quote the note itself, never a paraphrase, in image prompts and in every hand-off.
   - A character's locked description is the only description of that character anywhere. Image jobs paste it, and the camera's restyle line ("...looks exactly like the reference images of Mira") pastes `{MIRA}` unchanged, so write the colours, outfit and accessories a restyle must keep. A change to the character's look is made here, by you.
2. **Hero images first:** the style frame (`style/style-frame.png`, in the film's shape), each character's `portrait.png`, each prop's `hero.png`. Give each of these jobs an id ending in `_hero` (`style_frame_hero`, `char_mira_hero`, `prop_compass_hero`) and run only those (`story-shorts refs --only _hero --dry-run`, then the run); check each against its description. If the image differs and the user prefers it, change the description to match: every later prompt reads the text, not the picture. The user approves the heroes before any sheet is made. A real person's portrait and three-quarter view are not generated (below).
3. **`fullbody` next, then the scale line-up.** The line-up needs each character's `fullbody.png`, so `fullbody` (one per character, made from the approved hero) is the only image made before it. Then the line-up (a local job, free), from the brief's sizes. The director shows it to the user, who confirms the sizes before any other sheet, stand-in or location view is made.
4. **Then the rest,** each made from the approved hero (first in the job's `refs`): `three-quarter`, `character-sheet`, `pose-sheet` and `expressions`; each prop's `prop-sheet` and state images; every alternate-state sheet, named `pose-sheet-<state>.png` (`pose-sheet-coat-off.png`); the style guide.
5. **The user sees each character's pose sheet, acting poses and state sheets together with that character's `## Moving` limits and `## Cannot`** before the camera, layout or anyone else builds from them. The reviewer measures them first (see the reviewer skill).

### A real person (only for a character who is one)

Their own photos are the identity reference: a generated face drifts from them, and every later stage copies the drift.

1. **Mark them and get consent.** `- **Type:** real person` in `character.md`, and their folder name on the brief's `Real people` line (the director's). Have the director confirm that the user may use the photos, and say where pictures go: a photo or crop in a job's `refs` goes to the image model, a face image attached to a take goes to that take's video model (Google, or OpenRouter and the model's provider), paid checks send stills to the review model, and `check-faces` stays on this machine. Say too that Google would keep an Omni video request, pictures included, for 55 days on the paid tier, that story-shorts deletes it once the video is saved (unless the film sets `keep_requests = true`), and that one whose video was never saved stays. The film's `.gitignore` leaves their `source/` photos and the check folders out of git, but not `raw/` or the crops and pictures made from the photos, so say that too before a film goes to a shared repository. If the user wants the photos in git, turn that line into `!02_references/characters/*/source/` (on their yes only).
2. **Photos** go in `characters/<name>/source/`: at least 2 different ones, cropped to that person, or the likeness line is not calibrated. A `crop` job ignores a phone photo's rotation tag, so first rewrite any such photo upright (Pillow's `ImageOps.exif_transpose`, with `story-shorts-python`).
3. **Portrait and three-quarter view are crops, never generated** (`refs` refuses a job that would generate a real person's portrait); with no photo at that angle, leave the three-quarter view out. `box` is left, top, right, bottom in pixels:

   ```json
   {"id": "char_sam_hero", "out": "02_references/characters/sam/portrait.png",
    "crop": {"image": "02_references/characters/sam/source/front.jpg", "box": [420, 180, 1180, 940]}}
   ```

   Make `fullbody.png` the same way when a photo shows them head to shoes; otherwise it is an edit job from their photos.
4. **Change only what is not the face,** such as the background (the stand-in check needs plain grey) or the clothes. `story-shorts fix-frame <png> --mask <png> --prompt "..."` repaints the masked area and keeps every other pixel (free; needs a local ComfyUI; put a chosen candidate in place with `fix-frame apply`). Without it, use an edit job with their picture first in `refs`, and compare the face, because an edit redraws the whole picture.
5. **Sheets a model draws** (turnaround, poses, expressions) serve body, outfit and pose; their faces are small and redrawn. Keep a face image for the takes: `portrait.png`, `three-quarter.png`, or a photo crop with `face` in its name, which the camera attaches first for every visible real face.
6. **Words:** check every word about their looks in the locked description against the photos, and write it positively.
7. **Likeness.** `story-shorts check-faces --setup` once (free; downloads the face models), then `story-shorts check-faces <image> --expect <name>` on every candidate. It answers pass, check, fail or untrusted (a face under 60 px, never a pass) against a line calibrated from their photos, or a fixed one when they are too few; either line is provisional, from one film. It cannot judge hair, closed eyes, the shape of a face drifting or animals, is blind to profiles and backs, and is weak for young children. A generated face can pass, so the score is a lead and the eye decides: give the director each candidate beside its photo to show the user (`{"id": "sam_compare", "out": "qc/references/sam_compare.png", "compose": [<photo>, <candidate>]}`, free).
8. **Approval.** After the user's yes the director runs `story-shorts approve 02_references/characters/<name>/<image>`. Under the line, unmeasurable, or while one of their photos matches none of the others, it needs `--override "<the user's words>"`, on the user's decision only.

### Sheets the stand-in check can measure

Layout builds a Blender stand-in for each character from your sheets, and `story-shorts check-standin` compares its silhouette with them. The check masks everything that differs from the image's border colour, so:
- **`fullbody.png`:** one figure, front on, head to shoes, clear of the frame edges, on the plain grey background with no ground shadow. It is the front view the check uses.
- **`character-sheet.png`:** exactly four figures in one row (front, three-quarter, side, back) at one scale, with clear empty space between them. The check finds the side view by splitting the sheet at those gaps; any other count skips the side check.
- **`## Proportions` in `character.md`:** measure the approved `fullbody.png` and write one bullet per ratio, with the pixels it came from, and one block of them per state sheet (a costume piece off, a prop state), each measured on the sheet where the part is visible, since a hat hides the base of what is under it: head height to full height, head width to torso width, ear to head, leg length to full height, hand and foot to head, and the eye line and any ear or hat tips as fractions of full height (the silhouette score cannot see those; the reviewer measures them). The check prints these bullets in its report. Measure again whenever the image changes.
- **`pose-sheet.png`** (16:9) from the approved hero and sheet: every pose the shot list needs (walking, reaching, sitting, jumping, landing), one row, same scale, feet on one baseline, same proportions. The camera attaches the closest pose to every take and frame; a model asked for a pose it has not seen rebuilds the body.
- **`## Moving`** holds limits around the reference, never targets: "the head stays at least as tall as the torso in every pose; no pose lengthens the legs". Give each moving part a limit as a number in terms of the ratios ("a lowered arm keeps its length; the hand stays above the knee"), so "not longer" is never the only limit. A target such as "a small body" gets overshot. Also say how far the head turns from the body (the reviewer's default is about 45 degrees when you say nothing).
- **`## Cannot`** in `character.md`, written with the locked description: what this body cannot do, and what it does instead ("has no hands: holds nothing in them (for example, cannot hold a cup); it hugs things to its chest instead"). The director, camera and reviewer check every action against it.
- **The user's own 3D model** goes in `characters/<name>/3d/` as a `.blend`. Layout and the check use it instead of a stand-in (the first `.blend` by name), and it is checked against your sheets the same way. Layout never edits it. The file holds the character alone: the check frames everything in it that renders, so a floor, backdrop or studio set saved with the model fails it (a real model saved with its studio backdrop scored 0.18). Ask the user for a character-only copy.

When a stand-in fails on the sheet itself (the side not checked, a figure touching its neighbour, a shadow in the silhouette), the fix is a new sheet, then a new check.

### The sheet rules (from STANDARDS)
1. Character and prop images: plain light-grey background, flat even light, nothing in hand on a character sheet.
2. Every panel of a sheet at one scale, feet on one baseline.
3. No text or labels, except text that is part of a prop (an engraved name). Never write panel names in CAPITALS in a prompt, or the model prints them.
4. Fewer, consistent references beat many mixed ones. With the clay, a sheet reaches Omni at 1536 px wide at most, so keep it to one row and let the figures fill its height.
5. The rules hold in every style: pencil, felt, clay or photoreal.
6. **A character that comes to life from a picture in the film** (a print, a poster, a page) is drawn on that picture in three-quarter or profile: the figure that steps out copies its head, and a frontal print gives a look into the lens that prompts do not cure.

### Prop state images, before any frame or take
- A prop that changes state gets one image per state, `props/<name>/<state>.png` (`closed.png`, `open.png`), each made from `hero.png` with the hero first in `refs`: "Edit of the first attached image: the same compass, exactly the same design; change only: the lid is closed and the needle is dark."
- List the states under `## States` in `prop.md` and give the camera their names: shots attach the state image, never the hero, when one exists.

### A key prop

A prop the story turns on (it carries lettering, or travels from shot to shot) is locked, or each model call re-invents it:
- its true size from the brief, and a `## Locked description` and `hero.png`: a paid shot or frame job that names a prop with both and sends no image of it is refused;
- where the real object exists, its hero is made from a photo of it (a crop, or an edit that changes only the background), lettering included;
- layout builds one detailed, textured model of it that every shot shares: hand layout the hero, the prop sheet and the size.

## Scale

- **The scale line-up is built, never generated.** Image models enlarge small props: a 6 cm compass came out 13–17 cm even with sizes in the prompt. A `lineup` job cuts each hero off its grey background and places it at true size, locally and free, rebuilt on every run (a fix applied to it with `fix-frame` is kept). Layout sizes the stand-ins from its `height_cm`.

  ```json
  {"id": "scale_lineup", "out": "02_references/scale-lineup.png",
   "lineup": {"px_per_cm": 8, "gap_cm": 25, "items": [
     {"image": "02_references/characters/mira/fullbody.png", "height_cm": 145},
     {"image": "02_references/props/compass/hero.png", "width_cm": 7.5, "raise_cm": 58, "gap_cm": 2}]}}
  ```

  `raise_cm` lifts a small prop to hand height. OpenCV, if installed, gives cleaner cut-outs of white and cream objects.
- **State sizes against body parts, not only centimetres.** Stylized characters have big heads, so "the size of her head" is 33 cm on Mira, not 21 cm. Good anchors: "about as wide as one lens of her glasses", "smaller than her palm", "its top reaches the hem of her shorts". Put them in the locked description and the location's `## Sizes`.
- **Check every key image:** measure each prop against something fixed (head height, a glasses lens, the palm). A reference guides the model; it doesn't force it.

## Stage 7: a location's look (paid, one location at a time)

Layout builds the location as a Blender set from your floor plan and matches it to your key image wall by wall. In a `blender` shot the take is a restyle of that set's clay, so the look reaches Omni only in words: your clay materials paragraph fills the LOCATION line, and your light wording the LIGHTING line. A location with only static-camera `frames` shots gets a set only if the user asks for a single-camera blockout: with one, its frame jobs are edits of the stills and your views stay the look reference; without one, its frame jobs use your views and the frames have no render to be checked against. A location where a `frames` shot moves its camera gets a blockout too: layout renders that shot's first and last frame from it, and its frame jobs are edits of those stills, not of your views.

1. **Copy `locations/_template/` to `locations/<name>/` and fill in `location.md`:**
   - `## Locked description`: the place, its size, and every surface's material and colour as the key image shows it ("worn wide floorboards, dark honey brown; plaster between exposed rafters, warm off-white"). After the key image is approved, match the words to it, as with the heroes: the clay materials paragraph is written from it later;
   - `## Layout`, wall by wall (far, left, right, near wall behind the camera, middle), with heights: ceiling, sills and window tops, furniture, and for each door which way it swings (in or out), its hinge side and its threshold, as in the plan. Layout reads the heights here; the plan has none;
   - `## Sizes`, against body parts;
   - the camera table and the light states (step 4).
2. **The floor plan is the master.** Measure `floor-plan.json` in cm: the room, walls, windows and doors, every object on screen, and for every door its `"swing"` (`"in"` or `"out"`) and `"hinge"` (`"left"` or `"right"`, seen from inside the room, facing the door's wall) and `"threshold"` (`"flush"`: level with the floor on both sides; or `{"height": cm, "depth": cm}` for a raised sill), chosen once for the film (`story-shorts refs` prints a note for a door with neither swing nor hinge and for a door with no `threshold`, and the reviewer checks every shot of the location against them), and one camera per view (C1 establishing, C2 reverse, ...) plus one per start frame of a `frames` shot set here, labelled with its shot id. Layout builds and renders only the view cameras (C1, C2, ...); a camera labelled with a `frames` shot's id is a composition note for its start frame. Its `_how_to` explains the format. Build it with a job like `{"id": "attic_plan", "out": "02_references/locations/attic/floor-plan.png", "floorplan": "02_references/locations/attic/floor-plan.json"}` and `story-shorts refs --only attic_plan` (free). It writes `floor-plan.svg` (annotated, for people) and `floor-plan.png` (no text, for image jobs). Fix every "is on the plan but missing from the written layout" warning before any view. Never let the image model draw the plan: it misplaces windows and doors and moves furniture between views.
3. **The key image:** the establishing view from C1, no people, in the film's shape (9:16, or 16:9 with everything that matters inside the 2.39 band when the film is letterboxed). It sets the look the user approves and the one layout matches.
4. **The light, in words.** You write the LIGHTING words for every shot in the set: one quoted paragraph per light state the story needs, and one per light change inside a shot, each under its own heading below `## Lighting states used`:

   ```markdown
   ### Dusk
   > Warm orange evening light, low, through the round window on the far wall above the trunk; a long bright patch on the floorboards in front of the trunk; the bulb off; the corners and the rafters in deep brown shadow.

   ### Dusk to glow
   > the room darkens clearly, until only the cyan glow from the open trunk lights her face and the rafters above it.
   ```

   - A state says where the light comes from (an opening or lamp on the plan), its colour and strength, where its patches, pools and shadows fall, and what stays dark. It also gives the weather and atmosphere: rain, snow, fog, wet ground, dust, smoke, time of day. For example: "rain streaks the round window; the floorboards by the door are wet". Anchor every direction to a part of the set ("through the round window on the far wall"), never to one view's left or right: the paragraph is pasted into every shot, reverse angles included. Layout blocks those patches and shadow masses as shapes in the clay.
   - A change says plainly and strongly what changes. Light changes come through the restyle weaker than they were blocked, so write "darkens clearly", not "dims slightly". Write it in positive wording ("the bulb is off", not "no light from the bulb") and to read after a time: the camera adds "From 3.0 s," from layout's report, where the change's frames are. A change of weather inside a shot is written the same way. The camera pastes each state unchanged. Tell layout which weather changes shapes (snow cover, puddles). Take the changes from the shot list and the camera plan; when layout reports one you did not word, write it before the prompts.
   - Once a paragraph is filled in, add a variable for it to `refs.json`, such as `"ATTIC_DUSK": "@02_references/locations/attic/location.md#Dusk"` or `"ATTIC_TO_GLOW": "@02_references/locations/attic/location.md#Dusk to glow"`, so the camera pastes it into LIGHTING unchanged.
   - Make `color-keys.png`: the key image's view once per state, from `establishing.png`, changing only the light and the weather. The panels run left to right in the order of the `### <State>` headings in `location.md`. The reviewer reads the image in that order.
5. **The views:** the reverse angle (C2; say what is on the left and right of the frame and what is behind the camera, because left and right swap), the scale view (the establishing angle with the character standing in it), the location sheet (a `compose` job), and a view for any other static camera a `frames` shot needs. Every view prompt copies `{<LOC>_LAYOUT}` and `{<LOC>_SIZES}`, says "no people" (a set reference with people in it brings them into shots) and names its camera on the plan; a view without a named camera invents its own layout. Attach `floor-plan.png` to image jobs only, with a note that it is a layout diagram whose look must not be copied.
6. **The colour script's keys.** The director's `## Plan` table in `02_references/style/colour-script.md` names each key. Word each one as a quoted paragraph under its `### <key>` heading in `## Keys`. Use positive wording. Give the grade on top of the base look: temperature, contrast, black level, saturation and grain. Make its image: an edit job on `02_references/style/style-frame.png` that changes only the grade, to `02_references/style/colour-script/<key>.png`. Add the `MOOD_<KEY>` variable to `refs.json` only when the paragraph is filled and approved, for example `"MOOD_COLD_NIGHT": "@02_references/style/colour-script.md#cold-night"`. An empty or `<placeholder>` paragraph makes `story-shorts prompts` stop. The camera pastes it after the locked style. A free `compose` job may join the key images, in film order, into `style/colour-script.png`: the colour script as a strip.
7. **Tell layout and the camera:** which view fits each camera on the plan, the light states and changes with their variables, and the heights.

## Before stage 10: the clay materials (free, one set at a time)

Once layout has given a set its colours and greys in `03_blender/clay-values.json` and rendered its clay, write `## Clay materials` in the location's `location.md`. Read the values file, layout's report (`03_blender/locations/<name>-handoff.md`; its colour legend gives each colour and grey and what it marks) and the clay contact sheets; all three are layout's, read-only. Write one quoted paragraph in positive wording (see "Your words in the restyle prompt"), one short phrase per element of the set, each named by its grey (a coloured set prop by its colour) and its place in the clay, then what it really is, in the materials and colours of your locked description:

```markdown
## Clay materials
> The mid-grey floor is worn wide floorboards, dark honey brown; the pale grey walls are sloping plaster under bare rafters, warm off-white; the blue box is the trunk under the window, an old leather steamer trunk with brass corners.
```

- Name each set grey as the lit clay shows it (pale, light, mid, darker, near-black) and say where it is, so Omni can tie the words to the shape. The set stays in greys, but a key set piece the prompts name may be a prop with a colour, like the trunk above: name it by its colour. In a grey film every element is named by its grey ("the pale grey box under the window is ...").
- Cover every element of the set; leave out the characters and the props they carry, whose words come from their locked descriptions and the camera's attachment line. Characters are tied once, in ACTION, by the camera's tie-lines ("The red figure is Mira, ..."), never in this paragraph.
- Add `"ATTIC_CLAY": "@02_references/locations/attic/location.md#Clay materials"` to `refs.json` once it is filled in. The camera pastes `{ATTIC_CLAY}` unchanged into LOCATION for every shot in the set, so the same element is worded the same in every shot.
- Each set has one `## Clay materials` paragraph, and each element keeps one colour or grey in every shot of the set (`03_blender/clay-values.json` is one file for the whole film). A colour or grey that differs in one shot is a layout fix, which the reviewer finds in the clay, not a second paragraph.
- Update it whenever layout changes a colour or grey or adds an element to the set; the director passes those changes on.
- **A switch from grey to colour** is the director's offer and the user's choice. Once layout has written the new values file, rewrite the restyle sentence and every clay materials paragraph.

## Changing a reference

- Change one thing at a time. Attach the image being changed first, say what changes, and end with "Keep everything else the same." Open the prompt with "Edit of the first attached image:" or set `"edit": true`, or the job is not treated as an edit.
- Remake one job with `story-shorts refs --only <id> --force --dry-run`, then without `--dry-run` after the user's yes. `--only` takes one id or a comma-separated list. An entry is an exact job id; when no job has that id it matches ids that contain the text. An entry that matches nothing is an error. Check the dry run lists only the jobs you mean.
- Anything made from the changed image may now be wrong: sheets, the line-up, stand-ins, clay colours and greys chosen against it, frames. Tell the director what depends on it.

## Check every image before you report

- **Identity:** it matches the locked description and every `## Never changes` item: colours, accessories, the outfit.
- **Proportions:** measured against the numbers in `## Proportions`; a pose that changes a ratio is remade.
- **Sizes:** they match the anchors and the line-up.
- **Character and prop images:** plain light-grey background, flat light, no ground shadow, nothing in hand; the turnaround is four separate figures.
- **Marks:** no text, labels, signature or watermark anywhere.
- **Views:** the film's shape; they match the floor plan wall by wall, and a reverse angle swaps left and right.
- **Prop states:** exactly the hero's design; only the state differs.
- **A real person:** beside the photo it came from, with the `check-faces` verdict in your report.

## The `refs` commands

- `story-shorts refs --dry-run` lists every job it would run and the estimate. It makes only images that don't exist yet.
- Before any call, `refs` and `frames` (dry run or real) print `warn  <job id>: ...` advice for each job that will run, read as the model is sent it, style paragraph included: panel names or labels in CAPITALS, a job that reads as an edit but does not run as one, an edit that never says what stays, a feature the plugin does not send (see below), and a character or prop image that never asks for a plain light-grey background. Advice only: it never stops the run or changes the exit code. Fix the prompt first, since the call is billed. They fire only on failures this plugin has documented or measured; the positive-wording rule stays for video prompts.
- `story-shorts refs --only portrait --dry-run` limits the run to job ids that contain "portrait".
- `story-shorts refs --only prop_compass --force` remakes matching images, and costs money again.
- `story-shorts refs --model <name>` runs any image model. The model's record names its backend, so a model on OpenRouter needs `OPENROUTER_API_KEY` in `.env`; a `vendor/name` id with no record is read as an OpenRouter model with no size or reference table, at the flat `[prices] image`. Use it only when the user asks for another image model. A new image model is one record in `model_table.py` and, for a new provider, one registered backend.
- The local jobs (`compose`, `lineup`, `floorplan`, `crop`) never call a model and are rebuilt on every run. One whose picture holds a fix applied with `fix-frame apply` is kept instead, and the run says whether its job or sources changed since it was built; `--force` rebuilds it without the fix and moves the fixed picture to `_old/`.
- The command exits 1 if a job failed and lists the failures. Re-running makes only the missing images, so nothing paid is made twice.

The job format: `id`, `out` and `aspect` (`1:1`, `9:16` or `16:9`); `refs`, earlier images fed back in, with the identity anchor first; and `prompt`, with `{VARIABLES}`. Optional: `model`, `size` (`4K` or `8K` for one job) and `"use_style": false` to skip the style suffix. A job that edits its first ref (`"edit": true`, or a prompt that opens "Edit of the first attached image: ...") gets no style suffix unless it sets `"use_style": true`, and fails, unsaved, if the result comes back unchanged (the paid result is kept at `_old/<name>.unchanged.png` beside the output and the failure names it; `"allow_unchanged": true` turns that off). A job whose input is made by a job listed after it fails: list the producer first.

### The image model

- New films use `gemini-nano-banana-3` at `size` 2K. It thinks before it draws, so a job can take longer than with the older model; the backend waits up to 300 s.
- The sizes are `1K`, `2K`, `4K` and `8K`, with a capital K. <!-- models:begin image-size-rounded -->4K logs about US$0.13 an image and 8K about US$0.36<!-- models:end image-size-rounded --> (8K is about 67 MP). The model's record holds the price of each size (<!-- models:begin image-size-prices -->1K US$0.0532, 2K US$0.07, 4K US$0.1326, 8K US$0.3598<!-- models:end image-size-prices -->), so leave `[prices] image` at its default. The dry run, the `[budget] cap_usd` hold and the spend line all use the price of the job's own size. A film that sets its own `[prices] image` keeps it as the 2K price, and the other sizes keep their steps from it. A job whose `size` or `aspect` is not in the record, or that sends more references than it takes, is refused before any call, with the allowed values in the message. Use 4K or 8K for one job at a time with `--only`. 8K stills are untested through compose, lineup and review.
- One job takes up to <!-- models:begin image-max-refs -->14<!-- models:end image-max-refs --> reference images (Google's docs); a job with more is refused before the call. Google's split of that into 4 characters and 10 objects is unverified, so do not rely on it. Fewer, consistent references stay the rule (the sheet rules, rule 4).
- After the first image the model makes in a film, read its `saved` line. The model's record lists the pixel sizes its backend returns for a size and shape: <!-- models:begin image-pixel-sizes -->2K 9:16 1530x2720 (unverified)<!-- models:end image-pixel-sizes -->. When the shape is different, tell the director. When the line says `(expected ...)`, the size is not one the record lists, so the backend changed its sizes or the size is wrong: the image is saved and usable, but tell the director and do not retry; `story-shorts doctor --live --route image` measures what the backend returns now and prints the entry to record. A size or shape the record lists nothing for is not judged. A list marked unverified only notes a miss in `story-shorts status`. The film can go back with `image = "gemini-nano-banana-2.1"` in `[models]`.
- A film keeps the image model its `story-shorts.toml` names. Never change it in the middle of a film: the look is locked.
- Do not use yet (the plugin sends none of these, so do not ask for them in a prompt): transparent backgrounds, layer decomposition and layered SVG, mask editing, upscaling (an image's size is the job's `size`, one the model's record lists), and Google Search or Image Search grounding. They need a newer `google-genai` and a design of their own.
