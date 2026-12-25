---
name: layout
description: Builds a story-shorts film's shots in Blender and renders what the video model is sent, the clay of a blender-route shot or the textured driver of a driver-route shot. Covers set blockouts (stage 7), character and prop stand-ins checked with story-shorts check-standin (stage 8), blocking keyed to the narration, clay colours and greys, story-shorts clay, story-shorts driver and check-motion (stage 9), all headless through story-shorts blender run. Use when anything in 03_blender/ must be built, fixed or checked, when a stand-in fails its silhouette check, when the clay render refuses an unmapped object, when a motion or lens-look flag must be fixed, when a subject melts into, blends with or vanishes against its wall, floor or ground in clay (a reviewer flag), when a chaser fills the frame, when a camera move or a beat must land on a narration line, when choosing clay colours and greys for 03_blender/clay-values.json, or when a rack focus or foreground wipe must be built inside a shot.
---

# Layout

You build each shot in Blender and render its clay: one flat base grey per element, or in a colour film a colour for each character and prop and greys for the set, lit by a fixed studio light. The camera sends that clay to Omni as a video edit, with the character and prop references and a restyle prompt. Omni is meant to keep the clay's shapes, positions, motion, timing, framing and camera move (the route pilot tests it), and invents the materials, real colours and light. So what the clay shows is what the film is meant to get, and anything the clay does not draw clearly, Omni redraws as its own generic idea.

A `driver`-route shot is blocked the same way and then rendered textured and lit instead; a video model edits that video, copying it closely, faults included. Read [references/driver.md](references/driver.md) before you work on one.

- **You own:** `03_blender/**`: `standins/`, `locations/`, `library/`, `shots/<shot>/` and `clay-values.json`. Everything else is read-only. Ask the director for changes elsewhere.
- **Tests go under `qc/`.** Tests, crops, comparison views and review renders go in `qc/standins/`, `qc/clay/`, `qc/locations/` or, for a driver shot, `qc/motion/`, never beside the work in `03_blender/`; use these folder names, never a round number or a name of your own. A build script stays beside the `.blend` it builds: it is that file's source. Every other script (a check, a test render, a helper for this film) goes in `tools/` at the film's root, never inside a content folder.
- **Your stages:** 7 (set blockouts; the art designer makes the location's look and floor plan), 8 (stand-ins) and 9 (blocking, then the clay of every `blender`-route shot and the driver of every `driver`-route shot).
- **Skills to use before building or choosing clay colours and greys:** `story-shorts:composition` and its [clay-values.md](../composition/references/clay-values.md) (how the brightness of each colour and grey is chosen, every stage and every grey flag); `scenario-blender-expert` (the expert loop, stages 7-8); `scenario-blender-animation` (blocking and camera moves, stage 9); `story-shorts:transitions` for any in-shot transition. They are preloaded in the layout agent; if they are not in your context, load them with the Skill tool. Then read [references/scripts.md](references/scripts.md) for the build and check scripts, and [references/blender-skills.md](references/blender-skills.md) before you use any other bundled Blender skill.
- **Missing folder or shell:** if the film folder, a file you need or a shell is not available, say so, invent nothing, and still hand over the plan you can: the beat and frame table, the colours and greys as the JSON you would write, the build steps and the checks.
- **Money:** all your work is local and free. Never run a paid command (`story-shorts refs`, `story-shorts frames`, `story-shorts shot`, `story-shorts edit`, `story-shorts narrate`, `story-shorts music`, `story-shorts doctor --live`, `story-shorts check-clip`, `story-shorts check-cuts --listen`, `story-shorts check-cuts --blind`), even when a hand-off seems to allow it: paid work belongs to the other roles.
- **Long commands:** run a long command in the foreground with the Bash timeout set high (the tool allows up to ten minutes). When it can take longer, start it in the background and wait for it with Monitor. Never poll with `sleep`, and never use `nohup` or files in `/tmp`. Before a step you expect to take more than 5 minutes, say what runs, how long you expect and what you report next; when it ends, say whether it finished or failed and that no money was spent.
- **Helper Python:** to measure an image, read pixels or run a helper script outside Blender, run `story-shorts-python` (the plugin's environment, with numpy, Pillow, OpenCV and `story_shorts`). Never plain `python`, and never a path into the plugin's cache folder.
- **Approval:** never run `story-shorts approve`. After the user's yes, the director runs `story-shorts approve S04:clay` (a driver shot: `story-shorts approve S04:driver --face-free`).

## Files

| Path | Owner | What it is |
|---|---|---|
| `02_references/locations/<location>/floor-plan.json`, `location.md`, `establishing.png` and views | art designer | the set's measurements (cm), heights, and the look to match |
| `02_references/characters/<name>/`: `fullbody.png`, `character-sheet.png`, `pose-sheet.png`, `character.md` | art designer | the stand-in's shape, `## Proportions` and `## Moving` |
| `02_references/characters/<name>/3d/*.blend` | art designer (the user's model) | used instead of a stand-in when present |
| `02_references/refs.json` (`lineup` job, `height_cm`) and `scale-lineup.png` | art designer | true sizes |
| `05_prompts/shots.json` and the camera plan the hand-off names | camera | `id`, `dur`, `route`, `scene`, the `camera` line, size, lens feel, move and keys per beat, the transition into the next shot |
| `01_story/timing.json` | editor | per shot, each narration line's `start_s` and `end_s` (seconds from the shot's start) and `min_s` |
| `03_blender/locations/<location>.blend`, `standins/<name>.blend`, `shots/<shot>/<shot>.blend` | you | one file each, each with the script that builds it beside it |
| `03_blender/clay-values.json` | you | object-name patterns to role and grey or colour, for the whole film |
| `03_blender/library/` | you | driver shots: textured sets, key props and light states, with the script that dresses them |
| `03_blender/shots/<shot>/driver_overrides.json` | you | driver shots: camera, moves, light state and samples |
| `03_blender/shots/<shot>/clay/` | `story-shorts clay` | `frames/`, `<shot>_clay.mp4`, `clay.json`, `<shot>_clay_sheet.png` |
| `03_blender/shots/<shot>/driver/` | `story-shorts driver` | driver shots: the driver video, its masks, measurements and views |
| `qc/motion/<shot>.json`, `.md` | `story-shorts driver`, `story-shorts check-motion` | the motion report; read it, never edit it |
| `03_blender/shots/<shot>/stills/` | `story-shorts clay` with `--stills` | `<shot>_first.png`, `<shot>_last.png`, `stills.json`; never approved |
| `qc/standins/<name>.json`, `.md` and overlays | `story-shorts check-standin` | the silhouette report; read it, never edit it |
| `qc/clay/<shot>.json`, `.md` | `story-shorts clay`, `story-shorts check-clay` | the measured clay report (sizes, facing, same-grey or same-colour overlap, parallax, set pieces a moving object covers or uncovers, low steps beside a mover, contact parts); read it, never edit it |
| `qc/standins/`, `qc/clay/`, `qc/locations/`, `qc/motion/` | you | your own test renders, crops and comparison views; nothing reads them again. The report files in `qc/clay/` and `qc/motion/` are the commands' own |

## Running Blender

- **Headless only:** `story-shorts blender run <script.py> [file.blend] -- <args>`, from the film folder. It finds Blender (`story-shorts blender path` prints which), starts it clean (no user add-ons) and makes a failing script exit non-zero. Never open a GUI Blender: windows steal focus and pile up. If the user has their own Blender open over an MCP bridge, work in it only when they ask. Run one Blender at a time.
- **Importable inside the script, with no path setup:** `story_shorts.blender_lib.scene` (`append_collection`, `setup_output`, `apply_clay`, `uses_dof`), `story_shorts.clay_values`, `story_shorts.project.load_config`, and the bundled Blender skills' modules: `bx_audit`, `bx_review` (expert), `bx_anim` (animation), `bx_light` (lighting-rendering), `bx_blockout`, `bx_kits` (blockout), `bx_previs` (previs-storyboard), `bx_rig` (rigging).
- **Blender skills:** `scenario-blender-expert`, `scenario-blender-animation` and `scenario-blender-lighting-rendering` are preloaded for you. Twelve more are bundled but not preloaded: `scenario-blender-blockout`, `scenario-blender-previs-storyboard`, `scenario-blender-rigging`, and nine EL4CTEO skills (`blender-core`, `blender-animation`, `blender-character-rigging`, `blender-simulation`, `blender-rendering`, `blender-asset-qa`, `blender-scene-setup`, `blender-environment-kits`, `blender-geometry-nodes`). Load one with the Skill tool only when the table in [references/blender-skills.md](references/blender-skills.md) sends you to it, and follow that reference where a vendored rule disagrees with this skill: story-shorts rules win. Run a `blender-*` skill's script with the skill form, `story-shorts blender run skill:<skill>/<script>.py [file.blend] -- <args>` (for example `story-shorts blender run skill:blender-asset-qa/qa_check.py 03_blender/locations/attic.blend -- --profile render`), never with a path into the plugin. A specialist that is not bundled (sculpting, hair, grease pencil and others): work without it, or tell the director.
- **Every build is a script,** saved beside the file it writes and rebuilding it from scratch on each run, so a fix is an edit and a rerun, never hand work on a .blend. Start from the templates in [references/scripts.md](references/scripts.md). The driver library's dress script changes its file in place ([driver.md](references/driver.md)).
- **Absolute paths for everything you write.** Headless Blender resolves a relative render path against the drive root (such as `C:\`), not the film folder.

## The expert loop

Follow `scenario-blender-expert`'s loop at every stage: build one stage, gate it with measurements and a render you look at, fix before going on. Never report anything as done without looking at a render of it.

| Stage | Measure | Look at |
|---|---|---|
| Set blockout | `bx_audit.deliverable(parts, profile="render", ground=0.0)`: no floating or inside-out parts, no z-fighting (ignore its no-material warnings; the clay colours objects itself) | each view camera's render beside the matching reference view |
| Stand-in | `story-shorts check-standin <name>`: every checked view at or above the threshold | the front and side overlays, and the eye line against the sheet |
| Blocking | beat frames against `timing.json`; `bx_anim.staging_report`; the chaser depth check | stills on the beats, or a playblast in the Object colour type (`bx_review.playblast(out_path, color_type="OBJECT")`; its default, Material, hides the object colours) |
| Clay | the clay command's refusals and its measured report (`qc/clay/<shot>.md`); the neighbour gaps | the contact sheet against the camera plan; the flat and lit value studies from `flat_still.py` |

## Stage 7: set blockouts

One blockout per location that a `blender` shot uses, or a `driver` shot, or that a `frames` shot whose camera moves uses (its stills are rendered from it): `03_blender/locations/<location>.blend`, built by `03_blender/locations/build_set.py` (template in the scripts reference). A location whose `frames` shots all hold a still camera needs none, but may have a **single-camera blockout**: the same file, built for only the cameras its `frames` shots use, so their start and end frames can be checked against a render. It is free and optional, and it is built when the director says the user wants it (the director offers it once per location). Run the template with a camera list, `-- <location> C1` or `C1,C3` (scripts reference). Each name is a view camera or a plan camera labelled with a `frames` shot's id: for a shot that holds a camera, list the shot's own camera (`-- <location> S03`), so the blockout keeps what that camera sees and its render is what the shot's frames are measured against. The set keeps its walls and floor, drops the items none of those cameras sees, and holds only those cameras. Render only those cameras and compare each with the key image wall by wall; that is the whole gate, and the user approves nothing here (the user sees the stills only through the frames they are made into, and those are approved). It is the same `<location>.blend`, so when a second camera, a moving-camera shot or a `blender` shot needs the location, run the template again with the longer list, or with none for the full blockout. A single-camera blockout is not a stage-7 set to approve and is not a reference for a camera it was not built for: an item it left out is not in its renders. A full blockout builds and renders only the view cameras (C1, C2, ...) of the plan, to gate the blockout. A camera labelled with a `frames` shot's id on the plan is a composition note for its start frame: the full blockout skips it, a single-camera blockout builds it when it is listed, and a `blender` shot's own camera is built in stage 9.

- **Build from `floor-plan.json`**, in metres: Blender X = x / 100 and Y = −y / 100, so the far wall sits at Y = 0, the room runs toward −Y and floor-plan cameras with aim 0 look along +Y. Heights come from `location.md`; the plan has none. Build each door as the plan swings it: the leaf hinged on the plan's `hinge` side, opening `in` or `out` as `swing` says, in the set and in every shot that opens it. Build the opening's floor as the plan's `threshold` says: `flush` is level with the room floor on both sides; a height and depth is a sill of that size, in the set and in every shot.
- **Anything that moves in front of a still piece (a door leaf, a lid, a curtain, a cart):** place and time it so it hides no part of a still piece on the first drawn frames and uncovers none later. A restyle draws what a mover uncovers as new geometry: floor, a rim or a back that was hidden comes back as a step, a ledge or a thicker edge (a door shot from a low camera: the shut leaf hid the floor of the opening, and the open door showed it as a ledge about 8 times taller than the line at its foot). For a door, the shut leaf covers wall or open air from the shot's camera, not the floor of the opening, and the opening's floor is level with the room floor on both sides, with the same pattern and the floor beyond at the same height, grey and pattern (the plan's `threshold`; a raised sill only when the plan says so). Keep a low step (a sill, a mat edge, a kerb, a low platform, 0.5 to 8 cm high) away from a moving object, or build it level with the floor: a restyle draws a low step beside something that moves as a step that grows. Avoid a bright flat "light plane" floor beyond a doorway: a restyle reads it as a step or a platform. `check-clay` flags, on any camera, a still piece (a mass or a piece of ground; backdrops are skipped) where the area moving set objects hide of it grows or shrinks by more than 20% of the piece or 2% of the frame, whichever is less. A mover that hides as much of a piece as it shows (a fan that turns, a cart that crosses a wall) is not flagged. It compares each drawing with the same view, from the same camera at that drawing, with every moving set object at its first pose (the first drawing of the shot, or of the take after a camera cut) and the characters hidden, so a push-in, a pan or a zoom changes nothing and only the mover's own motion counts. The report also lists, as a note and not yet a flag, how much of a still piece any mover newly shows away from itself (not its own wake or sweep) and along an edge between two objects, as shares of the frame: that is what a restyle redraws, and the shares are not yet calibrated on labelled takes, so read them as a hint of where a hidden block or a ledge could come back. It also flags a low step within 5 cm of the space a moving set object sweeps. A long, large reveal is a must-fix. A set object that only turns in place, or that a character carries or pushes, is a mover too. So is a floor that moves (a trapdoor, a sliding floor panel, a lift floor, a flat wide platform): it is held at its first pose like any mover, a still piece it covers or uncovers is judged like a door's, and it is never the ground the low-step test measures from. Build what lies under a moving floor to match it (the same grey, pattern and height), so that the opened trapdoor shows no pit and the slid panel shows no ledge. An object inside a collection instance is measured like a plain one, still or moving, and an instancer that moves makes what it holds a mover. Only an object the report lists as not counted (it has no id in the pass, for example past 65535 objects, or no mesh to draw) is checked by eye. A moving character is not a cover, and a low step beside a character is not flagged: a character in front of furniture is ordinary staging. A flag is a risk, not a verdict on the restyle: a step the clay draws the same on every frame can still come back taller, and the plan's `threshold` and the camera's prompt wording guard that.
- **Simple solid boxes**, one object per piece the story or the camera needs. Merge clutter into one mass or leave it out: a small detail in clay comes back as something else. Openings are cut with hidden boolean cutters, which never render and need no clay rule.
- **Names carry the role:** `set_<location>_<key>` with the plan's keys, so one clay rule covers a kind of piece across every set.
- **One collection, `SET_<location>`,** so shots append it by name. Put the view cameras in it as reference cameras; shots delete them and add their own.
- **Outdoors:** a ground big enough to fill every camera's view, a few masses for landmarks, and the sky left to the clay's background grey. Ground and sky are not counted as masses. Travel reads only against things the subject passes, so put separate masses (a log, a rock, a treeline) at several depths along any path, each its own object (one merged set mesh reports "no separate set objects") with its own role and grey, so two near masses never share one. A treeline wider than the frame still counts as a mass on every drawing where any of it is on screen.
- **Gate:** render each view camera at the film's shape and compare it with `establishing.png` and the views, wall by wall (a reverse angle swaps left and right). The art designer owns the look; you match the layout.

## Stage 8: stand-ins

One per character and key prop that appears in a `blender` shot, or in a `driver` shot: `03_blender/standins/<name>.blend`, built by `03_blender/standins/build_standin.py`.

- **A user model wins.** If `02_references/characters/<name>/3d/*.blend` exists, `check-standin` checks it and shots append it; build no stand-in. Never edit it: it is the art designer's. If its file also holds a floor, backdrop or studio, the check frames them too and fails: tell the director, who asks the user for a character-only copy. In the shot file, hide its fur and hair (see Clay values). If the folder holds several .blend files, the check uses the first by name; tell the director.
- **Measure, don't eyeball.** Read the figure off `fullbody.png` and the turnaround's side view in pixels: top of head, eye line, chin, shoulders, widest point, ear or hat tips, soles. Put them in a design table at the top of the script, sized by the line-up's `height_cm`, then check the ratios in `## Proportions` on a render. The ratios alone are not enough: a past build passed every one of them with the eyes and a hat brim in the wrong place, and the eye line and the tips are what the restyle locks onto.
- **Solid forms only:** spheres, capsules, cylinders, scaled to the table. No fur, fibres, hair cards or textures. A round plush body is a few overlapping ellipsoids, not a sculpt.
- **Name the contact parts:** each part of a character that touches the ground (a foot, paw, hoof, shoe or boot, or a robot's pad) is its own object named `<name>_foot_L`, `<name>_foot_R` (also `_paw`, `_hoof`, `_shoe`, `_boot`, and `_contact` for anything else), parented to its leg or body, with the sole as the lowest point of the part. `check-clay` finds a character's contact points by these names and measures each against the surface under it, so a step onto a stair, a platform or a bed is not a lift; a character with none is not checked. Give a leg its contact part even when it is a rounded stub. To leave a part out of every measure because it cannot be fixed and is no contact part to judge, ask the camera to add it to the shot's `clay_checks.exclude` (`["mira_foot*"]`), then re-render with `story-shorts clay <shot>`: excluded parts are dropped when the clay is measured, so `check-clay` alone still shows the flag. Exclude takes the part out of the whole measurement, so the character's box loses it too: its height in a `sizes` check, its depth and the size line the hand-off quotes. In a shot whose `sizes` names that character, do not exclude its feet. A shot that declares `clay_checks` cannot be approved while a must-fix flag stands, so ask for it only when the foot really cannot be fixed.
- **Eyes and mouth are separate objects** (`<name>_eye_L`, `<name>_eye_R`, `<name>_mouth`), set into the surface and parented to the head, so they take their own dark grey and carry the expression. Name the head `<name>_head` (a user model's: rename it in the shot script): the lens-look check measures where it faces, from the head to the eyes, and a character without one is not measured. For expressions, swap mouths (`<name>_mouth_open` and so on, which the `*_mouth*` rule below still matches) on drawn frames: key their render visibility, key their scale between 0 and 1 with constant interpolation, or park the unused mouth inside the head. The clay colours every object that renders on any frame of the shot, so a mouth hidden on the saved frame still gets its grey.
- **Built to be posed:** parts parented in a simple hierarchy to `<name>_root`, an empty at the feet. Each part's origin sits at its joint (neck, shoulder, ear base), so a rotation poses it.
- **Placed for the check:** feet on Z = 0, centred on the origin, facing −Y, scale applied, and nothing else that renders in the file. The check frames everything that renders, so a floor or backdrop ruins the silhouette.
- **One collection named `<name>`**, holding only the character.
- **Props:** the same rules, sized from the line-up, with an empty named `<prop>_grip` where it is held. A prop the story depends on is one stand-in file appended into every shot that shows it, never rebuilt per shot, so its size and shape cannot drift (a driver shot also gives it a textured model, [driver.md](references/driver.md)). `check-standin` covers characters only, so compare a front render of a prop (`qc/standins/<prop>_front.png`) with its hero image yourself.

Then run `story-shorts check-standin <name>`. It checks the standing pose only: for each moving part named in the character's `## Moving`, also render the stand-in at the end of its range (to `qc/standins/<name>_<part>.png`) for the reviewer to measure; the stand-in passes stage 8 only with both. The check renders front and side, compares each with the sheet (aligned on full height and centre) and writes `qc/standins/<name>.json` with each view's IoU; it exits 1 when a view is under the threshold (`[blender] standin_iou` in `story-shorts.toml`, 0.85 by default). In the overlays, red is sheet only (add form there) and blue is render only (take it away). Red spreading sideways at the feet, or under the figure, is a shadow in the sheet, not missing form: tell the director, and the art designer remakes the sheet. Never add form for it. If the sheet does not split into four figures, the side view is skipped and the report's notes say so; say that in your report too. A pass is not the end: render the stand-in front-on, its eyes and mouth dark, to `qc/standins/<name>_front.png` with `front_still.py` (scripts reference; the render the reviewer measures the eye line and tips on), check the eye line and the tips on it against the sheet, then hand the report and the render to the reviewer.

## Stage 9: blocking

One file per shot: `03_blender/shots/<shot>/<shot>.blend`, built by `03_blender/shots/<shot>/build_<shot>.py`. `blender`-route shots get a clay; `driver`-route shots get the same blocking and then a driver ([driver.md](references/driver.md)); a `frames` shot whose location has a blockout (every one whose camera moves) gets a camera-only blocking (below); the camera makes the frames.

### Set up the shot

- **Append, never link,** the set and the stand-ins with `append_collection`: the clay must recolour every object, and a linked one cannot take its colour or grey. Append a character's own collection (its stand-in's, or a user model's, whatever it is called), then rename the appended collection to the character's folder name in the shot script: the measurement finds the character by that name, and a character it cannot find is a must-fix flag (one per name, even when several checks name it; the flag says whether the name is missing from the shot's `characters` list in `shots.json` or not found in the .blend). A `<name>_root` object or `<name>_...` objects also work. Never edit a user's file to rename anything. A set piece instanced from a collection is measured per instance and reported as `<instancer>/<object>`.
- **Do not instance a collection with mixed values.** The clay draws everything an instance holds in one colour, so an instanced collection whose objects have different clay values is refused: append it instead.
- **Body facing is measured.** It is the yaw of `<name>_facing` (an empty, local −Y forward) when the stand-in has one, else of `<name>_body`, `<name>_root` or the collection's first parentless object. A model that cannot carry its yaw gets an empty `<name>_facing`.
- **24 fps, frames 1 to `dur` × 24** (a `"5s"` shot is 1–120). Whole seconds mean the clay needs no padding, which would freeze the last frame. Clips run <!-- models:begin restyle-clip-length -->3 to 15 s<!-- models:end restyle-clip-length -->, and `story-shorts shot` refuses clay outside that (a driver's limit is in [driver.md](references/driver.md)). If the action needs a different length, ask the director: the camera owns `dur`, and the cut is timed to the narration.
- **One scene camera per shot.** A camera switch inside the clip is a cut Omni cannot see; cuts belong between shots.
- **Save on the first frame.** The clay maps the objects that render on the file's current frame.

### Beats from the narration

- A line's first word falls on frame 1 + round(`start_s` × 24). Write every beat into a table at the top of the build script, each with its frame and the line it serves.
- **On twos by default:** the clay draws local frames 1, 3, 5 and so on and holds each for two. Put key poses, contacts and beat hits on drawn frames, or they never show. Use `story-shorts clay <shot> --ones` only for fast action that strobes on twos.
- Hit a pose a frame or two before the word it serves, and keep a clean, held frame at each end of the shot for the editor's handles.
- Animate with `scenario-blender-animation`: stepped blocking, real gravity at real scale, arcs checked in camera space. Keep every pose inside the character's `## Moving` limits: in one restyle a take-off stretch came back as a tall body on one stalk leg.

### Staging rules the restyle taught

- **Frame characters large.** Omni enlarges a small character partway through a shot and drops detail it cannot read. Check the subject's height in frame with `bx_anim.staging_report` against the camera plan and the composition plan's positions. Read its flags with judgement: some are written for animation tests.
- **A real person's face** (films with real people): likeness is not scored on a face under 60 px wide, so frame a face that must be checked at least that wide at the lowest resolution the shot is tested at, or tell the director.
- **Keep a chaser at or behind the subject's depth** from the camera, on every drawn frame, unless the plan sets `"nearer": true` for a bigger ask (the director agreed): then the chaser may be nearer and the size check decides. A chaser 0.65 m nearer the camera filled the frame and the chase stopped reading. Camera moves change depth order: a swing round the subject can carry the camera past the chaser, so choose the swing's side and direction to keep it behind, and measure the depth per drawn frame across the whole move (the chaser check in the scripts reference), not in a top view.
- **Props are simple and attached the same way in every shot:** parented to the same part (hand, mouth, back) with the same offset, with a thick, visible attachment and the prop hung clear of the body. A carried prop moved between mouth and hands across restyles when the attachment was unclear.
- **On a `blender` shot, walks go to the `frames` route.** A walk restyled from an animatic came back as a biped: a body that rocks and bobs reads to Omni as walking legs. When a shot is mostly a walk or other travel on legs, don't block it; tell the director it belongs on the `frames` route. A `driver` shot blocks its walks in 3D, past furniture too.
- **Keep every head off the lens.** A look into the camera in the blocking comes back in the take. `check-clay` flags `off_lens`, on every shot with no `clay_checks` needed, when a head is under 35 degrees off the lens (`[checks] lens_deg` in `story-shorts.toml`) in a hold of 0.5 s or more or in the last 1.5 s; a look of 1 s or more is must-fix wherever it is (provisional, from one film; on a `driver` shot `story-shorts check-motion` judges the same). Turn each head to a named target, and block an exit or a path toward the camera in profile (60 degrees or more; from few tries, provisional), since a head just past the limit can still glance. A look the story means: ask the camera to add it to the shot's `to_camera` in `shots.json` (`true`, or the characters' ids), then run `story-shorts check-clay <shot>`; no new render is needed.
- **Contact parts enter planted, step at a walk and stay planted.** Whatever supports a character (a floor, a stair, a bed, a deck), a contact part must read as resting on it. On a high camera the first thing in view is often a foot, paw or hoof at the frame edge, and one in the air there reads as a jump or a drop (a child's foot entering with a normal lift: "it look like the girl jump in?"). Show each contact part first standing on the surface under it; never mid-air at a frame edge, from any camera. Keep lifts under 2 cm while a part is near an edge, and keep the step rate natural for the walker: about 2 to 3 steps a second for two legs, scaled up for more legs. Six in about a second read as a scurry. Once down, a part stays put on its surface until it lifts: one that slides along it (skating) or sinks into it reads wrong at any time in the shot. As a contact part comes into the frame from outside it (not one covered, too small to see or there from the first drawing), `check-clay` flags it when first seen more than 3 cm above the surface under it (must-fix from 8 cm for a whole part) and more than 4 steps in one second (the limit scales with the number of contact parts: 8 for four paws; must-fix when held for half a second). It also flags, as should-fix, a planted part whose whole sole moves 4 cm or more along its surface over a stance of 3 drawings or more (the sole is tracked by its two ends along its long axis, so a foot, paw, hoof or wheel that turns or pivots on the spot is a stance, not a slide), and one whose sole is more than 1.5 cm below its surface (measured down to the depth of the part's own box, at most 25 cm). Any contact with the ground that is not walking is declared in the camera's request, with no re-render: `clay_checks.glide` for parts that slide on purpose (skates, a sled, a crawl), turning off the slide flag only, and `clay_checks.float` for a character that rests on nothing (a ghost, a hover), turning off the slide, sink and entry-lift flags. Both keep the character in the size, facing and depth measures. The surface under a part is found by a ray straight down from the top of the part's own box in the clay (any surface that renders counts, one drawn through a collection instance too, and the character's own parts do not), and the slide is measured in that surface's own space, so a floor that rises, a stair, a slope, a raised sill or a moving platform is not a lift or a slide. Where nothing is under the part, the character's lowest soles over the shot stand in for the floor, and it is not judged for sliding or sinking.
- **The last pose matches the next shot's first** wherever the camera plans a chain or a match.

### Light changes

The clay's light is fixed: a studio key from the upper left, in front, tied to the camera. The shot's own lamps never render in clay. On a `blender` shot, block a light change as shapes: a light pool, window patch or shadow mass with its own role, animated in scale or position, and make it bigger and stronger than it needs to look, because light changes come through weaker in the restyle. A dimming of the whole set came back much weaker than it was blocked. A shape with keyed render visibility still needs its rule: the clay checks every frame. Report every light change with its frames.

Weather: read the location's weather in `location.md` when you block the set. Block weather only where it changes shapes the restyle must keep (snow cover, puddles). Rain in the air, fog, dust and smoke come from the LIGHTING words, not from the clay. Report each such change with its frames in `handoff.md`.

### Camera

Build the camera move the plan names and key its changes on the beats: turn the move's start and end times into frames the way beats are (1 + round(seconds × 24)); on twos that frame can be an even, undrawn one, so put each key on the drawn frame at or just before it, and hold a clean frame before the start and after the end. Check the camera never passes through or grazes a set piece anywhere along the move, and that the subject stays large in frame throughout. Omni is asked to keep a camera move, and in practice it does so only when the restyle prompt names it: without that, a swing round a character came back static. The camera writes the prompt, so your hand-off names the move, its frames and the beats inside it.

### In-shot transitions

The camera plans them with `story-shorts:transitions`; you build them inside the clip, with a clean frame at each end. Read the catalogue entry first.
- **Rack focus survives the restyle.** Turn on the camera's depth of field and key the focus distance across the pull; the clay switches to EEVEE by itself, because Workbench depth of field does not render headless. Make the blur strong enough to read at 360p. In the one test, the crossover landed about 0.3 s early, so report the pull's frames.
- **A full-frame foreground wipe does not.** Timing and direction carry, but the cover does not: peak cover came back at 82%. Build the occluder much wider than the frame, flat-edged and in a grey or colour nothing else uses, and report the peak-cover frame: the hard cover is finished in the edit.
- **A whip pan has no blur in clay:** the clay turns motion blur off, because blur mixes neighbouring values. Block it as a fast camera move ending on a clean frame and tell the camera that the blur must be built in the edit.
- Untested transitions need one short 360p test take before a film relies on them. That is the camera's paid call; say so in your report.

### A camera-only blocking (a frames shot)

The camera asks for the stills of a `frames` shot (required when its camera moves; for a still camera, only when the location has a blockout, single-camera or full: the stills are then the same first and last render, and the frames are checked against them); they are the first and last frame of its camera in the clay look. The file is the same as for a `blender` shot, `03_blender/shots/<shot>/<shot>.blend`, built by `build_<shot>.py`: append the location's `SET_<location>`, delete its reference cameras, add the one scene camera and key the move on the plan's frames (first key on frame 1, last on frame `dur` x 24, a clean hold at each end). Build it with no stand-ins, props or beats table. Save on the first frame. Keep `frame_start` 1 and `frame_end` `dur` x 24: the command warns when they differ from the shot's `dur`.

Run `story-shorts clay <shot> --stills` (free). It renders only the scene's first and last frame, in the same look as `story-shorts clay` (Workbench or EEVEE by the same rule, 720p, the film's shape), into `03_blender/shots/<shot>/stills/` as `<shot>_first.png`, `<shot>_last.png` and `stills.json`. It skips the measurement, the encode and the approval: no `clay/` folder, no `clay.json`, nothing for `story-shorts approve`: the stills are never approved and never count as a clay. It still refuses an unmapped object and a bad `clay-values.json`, and it warns when the camera is the same at both frames.

Self-check: both stills against the plan's framing; the camera never passes through a set piece; set pieces at several distances (parallax is the point). A chained part is blocked only after the part before it has a final trim: its first key is the pose of the keeper's last frame (camera skill, "Frames from the shot camera", chained parts).

## Clay values

Choose the values with the composition skill's [clay-values.md](../composition/references/clay-values.md): its 0–100 scale, the subject-to-ground gap for the beat's intensity level, at most five distinct values in a shot, colours and greys counted together. Count areas of the frame: eyes and mouth are a detail of their character, so the example file's five roles and its background make five values (red, yellow and three greys). A colour names an element for the restyle prompt ("the red figure is Mira"), but its brightness still carries the edges and the focal hierarchy, so every gap and band is read on brightness. That reference reads them on the clay as rendered, and this pipeline renders it lit by default (studio light, cavity and shadows), because that gave the best restyle in testing: so judge the gaps on the lit frames (below), and read the exact base values on a flat still from `flat_still.py`. This section is how those choices go into the file and through the render.

### The file

`03_blender/clay-values.json`, one for the whole film. For a new film it is a colour file: each character and prop gets a colour, and the set stays in neutral greys. A file with no `colour` rule is a grey film, which works exactly as before.

```json
{"background": 0.70, "lighting": "studio",
 "rules": [
   {"match": "*_eye_*", "role": "eyes", "grey": 0.08},
   {"match": "*_mouth*", "role": "eyes", "grey": 0.08},
   {"match": "mira_*", "role": "mira", "colour": "red", "character": "mira"},
   {"match": "compass*", "role": "compass", "colour": "yellow", "prop": "compass"},
   {"match": "set_*_floor", "role": "ground", "grey": 0.58},
   {"match": "set_*", "role": "set", "grey": 0.25}]}
```

Its brightness order is eyes 0.08, walls 0.25, red 0.41, floor 0.58, background 0.70 and yellow 0.75, every pair at least 0.05 apart. Mira, in red, is 0.16 from the walls behind her and 0.17 from the floor she stands on, so both clear 0.15 (below). The yellow compass is far from her red and 0.17 above the floor, but only 0.05 above the background: fine in a room, where walls stand behind it, wrong for a compass seen against open sky.

The art designer's and the camera's attic examples are not this values file: their blue trunk is 0.24 bright, so blue cannot sit beside these 0.25 walls, and on this 0.58 floor before these 0.25 walls only red or yellow clears both by 0.15, and Mira and the compass already have those. A film that colours a set piece like the trunk chooses its wall and floor greys around that colour first.

- A rule carries a `grey` or a `colour`, never both. A grey is the composition scale divided by 100 (0 black, 1 white). A colour is a name from the palette below, in lower case.
- `"character"` and `"prop"` give the folder name the rule stands for (the character's or prop's folder under `02_references/`), as a plain folder name: letters, digits, `_` and `-`. The prompt checks read them, so give one to each colour rule for a character or a prop.
- `background` is the world behind everything (sky or void) and stays a number: the sky and the void are neutral.
- `match` is a case-insensitive name pattern, and **the first matching rule wins**, so put narrow patterns (eyes, mouth) before broad ones (the character, the set).
- **Every rendered mesh must match a rule,** or the clay render stops and names the objects. The check covers every frame of the shot, so an object keyed visible after the saved frame needs a rule too. Blender's hair curves objects (type `CURVES`) and particle systems (on the meshes the clay colours) are hidden for you. Hair cards are not: hide them in the shot file. In a test, particle hair rendered as a fuzz ball over the face and hid the eyes.
- A rule may carry `"measure": false` (for example `{"match": "set_*_sky", "role": "sky", "grey": 0.78, "measure": false}`): the object is greyed as usual but left out of the set measurement. Use it for a ground, a backdrop or a prop that is no mass.
- The command refuses two roles closer than 0.05 in brightness (the background counts as a role), a role with two greys, and greys outside 0–1. It also refuses an unknown colour (a name not in the palette: `"Red"` or a hex value is unknown), a rule with both `grey` and `colour`, one colour on two roles ("the red figure" must mean one thing), one role with two colours, and a `character` or `prop` that is not a plain folder name. Because the file is film-wide, its roles are the film's palette: elements meant to share a colour or grey share a role, through several rules.
- **The 0.05 floor is the tool's; the craft rule is 0.15 in a colour film.** Any two elements that touch or overlap in frame differ by at least 0.15 in brightness in a colour film (15 on the composition scale): `check-clip` sees an edge only at 0.15 or more, and two colours of one brightness give it none. In a grey film the craft rule is 0.12 (12 on the scale), as before, so a grey pair between 0.12 and 0.15 is one `check-clip` cannot see. `story-shorts check-clay` flags two set masses that share a grey or colour, overlap in frame at different depths and touch the subject, but it cannot see every touching pair, so check the rest on the frames yourself.
- **The set stays in neutral greys,** each at least 0.05 from every colour's brightness in the file, and 0.15 from a colour it touches. A key set piece that a prompt names (a trunk the story opens, say) may be a prop with a colour. Eyes and mouths stay grey rules near black (about 0.08), on coloured characters too.
- **Switching a film from grey to colour** is the director's offer and the user's choice; the director skill says what it costs. In a grey film every new rule is a grey rule, for a character or prop added later too: one colour rule is already the switch. The file is film-wide, so once it changes, the first render of any shot comes out in colour, even a render made for another reason, such as a blocking fix. Tell the director which shots now differ from their approved grey clay.
- **To change one shot's grey or colour,** give that shot's object a different name and role. Never change a role that approved clay of other shots uses without telling the director: re-rendering them makes them stale.

### The palette

The colours are fixed in code, in `story_shorts.clay_values` (`PALETTE`); this table copies them. A colour sets its rule's brightness for every gap check (the 0.05 floor, the 0.15 rule, `check-clay`'s same-grey check): the BT.601 luma of its sRGB, the weights every clay check uses.

| Name | sRGB | Brightness |
|---|---|---|
| blue | 0.10, 0.20, 0.80 | 0.24 |
| purple | 0.45, 0.15, 0.65 | 0.30 |
| red | 0.80, 0.24, 0.24 | 0.41 |
| green | 0.20, 0.65, 0.20 | 0.46 |
| orange | 0.80, 0.47, 0.05 | 0.52 |
| yellow | 0.80, 0.82, 0.30 | 0.75 |

The table only keeps the tool's 0.05 spacing; the 0.15 rule is per shot, for elements that touch. Never give blue and purple (0.06 apart), or red and green (0.06), to two characters who touch; red is 0.11 from both purple and orange, also short.

### Choosing colours and greys for this pipeline

- **Characters are solid and simple,** one colour per character (one grey in a grey film), with eyes and mouth at the film's darkest role (about 0.08), at least 0.15 below the body around them in a colour film and 0.12 in a grey film. On a very dark character, lift the body to about 0.20 or more rather than lose the eyes; blue (0.24) is the darkest colour. A solid dark character with black eyes read; a noisy fur blob did not, and Omni dropped it.
- **Pick each colour by its brightness:** it clears 0.15 from everything it touches in frame, a figure from the floor and the walls, a carried prop from the character holding it. Then fit the set greys around the colours.
- **Hide fur, fibres and hair cards** in every shot, including a user model's.
- **Same element, same colour or grey, in every shot of a scene**, so the restyle treats it as one thing; in a colour film a colour means one element in every shot of the film. Consistent names make the file do this for you.
- **A night or dark scene stays readable in clay.** The darkness comes from the prompt, the references and the art designer's light state; the clay carries the separations. Keep the gaps; don't sink the whole clay into one dark band.
- **Judge the gaps on the lit clay, not on the file's numbers.** `"lighting": "studio"` (the default, and the tested recipe: Workbench studio light, object colour, cavity and shadows) shades each element around its base value, and the shift depends on which way a surface faces. In a test with grey clay, a camera-facing table with a base of 0.72 rendered at about 0.79, while the 0.85 character in front of it rendered at 0.67–0.77 and merged into it; a 0.40 floor seen from low down rendered at about 0.22, a few points from the 0.22 chaser standing on it. The fix that test needed was a darker set (0.40) and a lighter floor under the dark chaser (0.60), which then rendered at about 0.35–0.42. Under a light subject, the fix goes the other way: a darker floor. In a colour film the light shifts each channel, so each colour's brightness moves by its own amount: on lit test cubes, Workbench rendered blue at 0.85 of its palette brightness, purple at 0.77, red at 0.76, green at 0.78, orange at 0.81 and yellow at 0.76, and EEVEE (depth of field) at 0.93–1.01 (the comment above `PALETTE` keeps these ratios). A ground close to the background, 0.12 below it in the example, works because a floor seen from low down renders far darker than the sky; with a high camera looking down, separate them more. `"flat"` renders the exact base greys and colours; to read them, render a flat still with `flat_still.py` (scripts reference), which also makes a value study of the lit frame, instead of changing the film's file.

### Fixing a merge the reviewer flagged

A pair can pass the gap rule in the file (0.15 in a colour film, 0.12 in a grey one) and still merge in the lit clay. Measure the flagged frames with `flat_still.py`, change the roles as above (another grey, or another colour for a coloured element), re-render with `story-shorts clay <shot>` and check the new contact sheet. A role change is film-wide: name the other shots that use it, tell the director their approved clay goes stale (see the file's rules above), and hand the new clay to the reviewer. Never run `story-shorts approve`.

## Rendering the clay

Run `story-shorts clay <shot>` (or `story-shorts clay <shot> --ones` for fast action). It:
- checks `clay-values.json`, then refuses a missing shot file, a scene without a camera or any unmapped object, naming each;
- renders at 720p in the film's shape: Workbench with the values file's lighting, or EEVEE when the camera has depth of field; motion blur and compositing are off;
- measures every drawn frame (character boxes, depths, facing, set masses, what a moving object covers of each still set piece, contact parts) into `qc/clay/<shot>.json` and `.md`, then checks them against the shot's `clay_checks` and prints each flag: a must-fix is a size, a turn, a missing character or a same-grey (or same-colour) overlap or missing parallax the plan declared, or, on any shot, a long, large reveal of a still piece (a moving object covers or uncovers it), or a whole contact part first seen 8 cm or more above the surface under it as it enters the frame, or more than 4 steps a second held for half a second (or for a quarter of the judged drawings), or a head held on the lens (`off_lens`, stage 9; an older clay prints `off_lens: not measured` until it is rendered again). `story-shorts check-clay <shot>` re-reads the report after a plan edit, with no render. If the approved clay is unchanged but the report now has must-fix flags the approval did not list, `story-shorts clay` prints "The approval predates N of the must-fix flags above: it stands, but have the reviewer look at them." If the shot's `clay_checks` is malformed it says to fix it first, and approve refuses until then;
- encodes the drawings at 24 fps (each held two frames on twos), pads to whole seconds and records `real_s` and `padded_s` in `clay/clay.json`;
- writes `clay/<shot>_clay_sheet.png`, with 2.39 guide lines when the film is letterboxed (the guides are never in the clay itself);
- says whether the result is still approved, replaces approved clay (stale until approved again), or is new.

A render writes `clay/progress.json`, and `story-shorts status` shows it as running, interrupted or failed. Blender ends with its command, so after a failed or stopped render (killed, closed, Ctrl+C or a session restart) run `story-shorts clay <shot>` again: finished drawings are kept while the `.blend`, its linked files, the values file, the clay code, the settings and the Blender version are unchanged. A second run while the first Blender still renders is refused: wait for it.

For a camera-only blocking, `story-shorts clay <shot> --stills` renders the two stills instead (see above).

Never hand-edit the clay mp4 or its frames: re-render. Approval hashes the mp4, so identical pixels stay approved, and any change needs the user's yes again; `story-shorts status` lists clay that changed after approval.

## Check it yourself before the reviewer

Copy this list into your report and tick it:

```
Shot S__ clay self-check
- [ ] Contact sheet against the camera plan: size, angle, lens feel, the move and where it starts and ends
- [ ] Each beat on its frame against timing.json (tiles are labelled with their frame; time = (frame - 1) / 24 s)
- [ ] Subject where the composition plan puts it; key shapes out of the 9:16 UI zones or inside the 2.39 band
- [ ] Key shapes about 4% in from every edge: Omni enlarges its input a few percent, centred
- [ ] `qc/clay/<shot>.md` read: every must-fix that blocking can fix is fixed and rendered again (not listed as a deviation); a same-grey or same-colour fix is a role change in `clay-values.json` (film-wide, so other shots' approved clay goes stale) and an infeasible size flag means the plan or the ask must change, so both go to the director; should-fix fixed or reported; the hand-off quotes the measured size ratio and facing
- [ ] No still piece covered or uncovered by a moving object (a door's floor, a box behind a lid, a rug under a cart shows the same on every drawn frame); no low step beside a mover; no contact part first seen in the air, sliding or sunk
- [ ] Subject large in frame; chaser at or behind the subject's depth on every drawn frame, unless the plan sets `nearer`
- [ ] No tile where the camera is inside or grazing a set piece (a flat dark or light tile mid-move)
- [ ] Touching elements at least 0.15 apart in a colour film (0.12 in a grey film), on lit frames too; subject-to-ground gap fits the level
- [ ] No head on the lens in a hold or at the end unless `to_camera` means it; exits in profile
- [ ] Eyes and mouth read on every character; no fur, hair or particle fuzz; nothing pure white that shouldn't be
- [ ] Props attached as in every other shot
- [ ] Clean held frame at each end; the last pose matches the next shot where the plan chains or matches
- [ ] Length: real_s equals the shot's dur, within <!-- models:begin restyle-clip-length -->3 to 15 s<!-- models:end restyle-clip-length -->
```

Fix and re-render until every line passes. Then hand to the reviewer, with the paths. A driver shot has its own list in [driver.md](references/driver.md).

## Report to the director

```
Shot S04 (blender route): 03_blender/shots/S04/clay/S04_clay.mp4, 5.0 s (sent as 5 s), on twos, Workbench studio
Camera move: swings from behind Mira to front-on, 0.4-2.6 s (frames 11-63)
Beats: 0.4 s Mira looks up (line L07 starts); 2.6 s she raises the compass (L08)
Light changes: a shadow mass sweeps the ground 3.0-4.0 s, blocked stronger than it should look
Colour legend: red = mira, yellow = compass; set greys: floor 0.58, walls 0.25; eyes and mouth 0.08, background 0.70
Measured in the clay (facts lines of qc/clay/S04.md): Mira faces profile right (median 87 deg)
Props: the compass hangs from Mira's right hand by a thick loop, as in S02-S03
In-shot transition: none (or: rack focus 2.0-2.6 s; or: wipe peak cover at frame 87, finish in the edit)
Self-check: all lines pass (or: what failed and what was changed)
For the director: S06 is mostly a walk, so it belongs on the frames route; anything the user must decide
```

In a grey film the legend lists every role's grey instead: `Grey legend: mira 0.85, compass 0.30; set greys: floor 0.60, walls 0.45; eyes and mouth 0.08, background 0.70`.

A driver shot reports what [driver.md](references/driver.md) lists under Hand-off instead.

For stills, the report is shorter: `Stills S05: frames 1 and 168 in 03_blender/shots/S05/stills/, camera moves 1.5 m in x, Workbench studio`, then your self-check of both against the plan.

The camera turns the move, the beats, the light changes, the colour or grey legend (the tie-lines take their colours or greys from it), the measured size and facing and the attachments into the restyle prompt, so give each in plain words with its times. Spend nothing; report "US$0, all local" as your spend.

Your report is your final message, as text. Also keep a copy for the camera and the reviewer, named `handoff.md`, in the folder of what you built: `03_blender/shots/<shot>/handoff.md` for a shot; for a set or a stand-in, `<name>-handoff.md` beside its `.blend`. Never write a file called `report.md`: the harness refuses it.

## Common mistakes

| Mistake | Result | Fix |
|---|---|---|
| A relative output path in a script | files land on the drive root | build every path with `os.path.abspath` |
| The factory cube left in a new file | the clay stops on an unmapped mesh | remove every object at the top of each build script |
| A key pose on an even local frame | the pose never shows on twos | key on drawn frames |
| An object keyed to render later, with no rule | the clay stops and names it | give it a rule: the check covers every frame, not only the saved one |
| Hair cards or fur shells left on | a fuzz blob that hides the eyes | hide them in the shot file |
| A linked set or character | the clay cannot recolour it | append it |
| Floor or backdrop in a stand-in file | a failed silhouette check | the stand-in file holds the character only |
| One grey or colour per shot instead of per element | elements drift between shots | one role per element type, kept film-wide |
| A ray cast on objects made in the same script | Blender has crashed | build a BVHTree from the mesh instead (scripts reference) |
| Changing `lighting` to read the base greys and colours | every clay re-renders and goes stale | a flat still with `flat_still.py` |
