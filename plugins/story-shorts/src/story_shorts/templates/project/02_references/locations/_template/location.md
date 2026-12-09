# Location: <NAME>

Copy this `_template` folder to `locations/<name>/`. See `STANDARDS.md` in the art-designer skill's `references/` folder.
`refs.json` and `shots.json` read the quoted (`>`) text under these headings through variables, so keep the `>` and fill in every `<placeholder>`.

## Required: vector floor plan

Every location needs a **`floor-plan.json`** before any location view, Blender set or start frame is made. It's the master for where everything is.

- **Measure in centimetres:** room size, walls, windows/doors, every object that appears on screen, and one camera per view plus one per start frame of a `frames` shot set here, labelled with its shot id. Start from the `floor-plan.json` in this folder; its `_how_to` explains the format.
- **Build:** `story-shorts refs --only <name>_plan` (job: `{"id": "<name>_plan", "out": ".../floor-plan.png", "floorplan": ".../floor-plan.json"}`). It writes:
  - `floor-plan.svg`: annotated vector plan for people (labels, dimensions, camera wedges, scale bar). Open it in a browser.
  - `floor-plan.png`: the same plan with **no text**, for image jobs. Attach it to view and frame jobs, and name the camera wedge in the prompt.
- **Keep text and plan in sync:** the build warns when a `key` on the plan is missing from the Layout section below. Fix every warning before generating.
- **Don't** have the image model draw the plan. It drew the window as an oval on the floor and moved furniture between views.
- **Never** send the plan, or any image in this folder, to Omni: the clay or the start frame fixes the set, and a set reference makes Omni drift toward it.

## Files (in this order)
- [ ] `establishing.png` (the film's shape): master camera view, no people. Approve it first.
- [ ] `floor-plan.json`: **required**, measured to match the establishing view (see above)
- [ ] `floor-plan.svg` / `floor-plan.png`: built from the JSON
- [ ] `reverse-angle.png` (the film's shape): from camera C2 on the plan; left and right swap
- [ ] `scale-view.png` (the film's shape): establishing angle with the character standing in it
- [ ] `location-sheet.png`: plan + establishing + reverse + scale view, assembled by the script
- [ ] `color-keys.png` (16:9): same view in each light state, left to right in the order of the states below

## Locked description
> <type of place, size in metres, architecture, every surface's material and colour, light fixtures>

## Layout
> <Far wall: ... Left wall: ... Right wall: ... Near wall (behind the establishing camera): ... Middle of the room: ... Heights: ceiling, sills and window tops, furniture. Mention every object that has a "key" on the floor plan.>

## Sizes
> <each key object: size in cm AND compared to visible parts of the character, e.g. "its top reaches the hem of her shorts", "half the height of her head">

## Cameras on the plan
One row per view, and one per start frame of a `frames` shot set here.

| Camera | Used for | Looks toward |
|---|---|---|
| C1 | establishing.png | far wall |
| C2 | reverse-angle.png | near wall |
| S0_ | start frame of S0_ | |

## Lighting states used
One heading per light state the story needs, and one per light change inside a shot, each with one quoted paragraph: the LIGHTING words for every shot in this set. Each state gives the light and the weather and atmosphere: rain, snow, fog, wet ground, dust, smoke, time of day. For example: "rain streaks the round window; the floorboards by the door are wet". Anchor directions to parts of the set, never to one view's left or right. Write a change to read after a time ("From 3.0 s, ..."); the camera adds the time.

### <State>
> <where the light comes from, its colour and strength, where its patches and shadows fall, what stays dark; the weather and atmosphere>

## Clay materials
Before stage 10, once layout has given this set its colours and greys: one phrase per element, named by its shade or colour and place in the clay, then what it really is. One paragraph per set; leave out the characters and the props they carry. The camera pastes it unchanged into LOCATION for every `blender` shot here.

> <one phrase per element, named by its shade or colour and place in the clay: "the mid-grey floor is worn wide floorboards, dark honey brown; the blue box under the round window is ...">

## Used in shots
- S0_
