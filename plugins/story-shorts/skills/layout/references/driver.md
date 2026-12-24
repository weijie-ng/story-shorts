# Driver shots

For a `driver`-route shot only. Its blocking is rendered textured and lit (`story-shorts driver`, free), and a video model edits that video into footage. The edit copies the driver closely, faults included, so fix motion, staging, eyelines and set dressing here, where a fix is free; after the paid take it costs another take.

## Contents
- Order
- The library
- Block the shot
- Render the driver
- driver_overrides.json
- check-motion
- Check it yourself
- Hand-off

## Order

1. Block the shot's `.blend` as in stage 9. A driver shot needs no clay.
2. Once per film: `story-shorts driver --init-library`, then dress the library (below).
3. `story-shorts driver <shot> --preview`, and look at it.
4. `story-shorts check-motion <shot>`; fix the blocking and run it again until no must-fix flag is left.
5. `story-shorts driver <shot>` for the full render, then check it yourself.
6. Hand to the reviewer. The user watches the video, and the director runs `story-shorts approve <shot>:driver` (`--face-free` only on the user's own confirmation that it shows no real face and no private text). The camera makes the paid take.

## The library

`03_blender/library/library.blend` holds what every driver shot looks like: the textured sets, the key props and the light states. The blocking says only where things are and when.

`story-shorts driver --init-library` writes a starting one from the location blockouts: each `SET_<location>` with plain materials, an empty `PROPS` collection, and day and night lights and worlds. It refuses to write over a library. Put everything you add into one script, `03_blender/library/dress_library.py`, run as `story-shorts blender run 03_blender/library/dress_library.py 03_blender/library/library.blend`; it replaces what it made by name and saves that file, so `--init-library` plus the script rebuild it. After a location is added or rebuilt, move the old `library.blend` out of the folder, then run both again.

- **Sets are matched by object name.** The shot's object keeps its place and motion and takes the library object's mesh, materials and modifiers, so keep each name and origin as the location blockout has them. An object you add (a door casing, a box behind a door) is drawn in every shot of that location; make it a new object, since a copy of a location object is taken for one the shot left out.
- **Materials.** A material named `for:<object name pattern>` goes on every matching object (the longest pattern wins); give it a fake user, or Blender drops it. An object with no material at all gets its clay colour, or a neutral grey, so give each character its own colour rule in `clay-values.json`: the camera tells the mannequins apart by colour.
- **Light states** are a `LIGHTS_<state>` collection with a world `world_<state>` (its custom property `exposure` sets the exposure). The shot's own lamps are hidden. The state is the one `driver_overrides.json` names, else the shot's `state_in.light` when the library has it, else the only one, else `day` with a warning.
- **Key props.** A prop the story depends on is one detailed, textured model in `PROPS`, shared by every shot, at its true size: ask the director to confirm that size with the user, because a size read off a flat photo can be several per cent out. Texture it from its reference image and compare a render beside that image. Name its top object exactly as the stand-in's top object, both named after the folder `02_references/props/<name>/` (no `_root` suffix), so `check-props` finds its mask; the two origins sit at the same point. The library prop follows the stand-in's position, rotation and render visibility, at its own size. Show and hide it by keying visibility on that top object, never by scaling to zero: scale is not followed.
- **Doors and walls.** Give an opening a casing, put a surface behind a door so it never opens on black, and leave a strip of wall visible on screen between a swinging door and the furniture, over the whole swing. The gap on screen is what reads: a door well clear in depth still looks as if it hits a cabinet when their outlines touch.
- **Surfaces.** Real-scale PBR materials, a small bevel on hard edges and light through the windows. Offset or join coplanar faces, which render as black patches. Use textures and HDRIs that are free to use (CC0, or the user's own), keep them in `03_blender/library/`, and list their sources in your report.
- **Nothing private in it.** No real person's face (a photo on a wall counts) and no private text (a printed name counts): the driver may be put on a public URL for the take. A real person is a plain mannequin here; the likeness comes from the references the camera sends.

## Block the shot

Stage 9 applies, with these differences.

- **Block walks in 3D**, near furniture too, with feet that lift and plant: a sliding stand-in is flagged and reads as sliding in the take.
- **What is held or carried, a prop or a character, is parented (or child-of) to its carrier** while it is, so the check knows what carries it.
- **Thrown and falling things follow a parabola** (9.81 m/s2 at true scale), and nothing at rest starts to move, rise or stand up unless something visibly touches it.
- **The driver draws every frame, 24 a second.** Keys two frames apart or less (blocking on twos) are made linear. A longer segment stays as keyed, so a stepped one freezes and then jumps: give it eased keys unless it is a hold. The camera is left as keyed: give it smooth curves.
- **No light shapes.** A light pool or shadow mass would render as an object; the light state lights the shot. Report a light change inside the shot with its frames, for the camera to word.
- **Joins.** Where this shot continues the one before, start from the poses on the frame where the previous shot's take is actually cut, which may be earlier than its driver's last frame (`driver.json` holds first and last poses), and check on `preview_top.png` that everyone enters from the side the door and the screen direction allow.

## Render the driver

- `story-shorts driver <shot>`: 720p in the film's shape, Cycles, on the GPU when there is one (`--cpu` when it is busy or too small). `--preview` is a quick 360p, low-sample video and sheet in `driver/preview/` that records nothing. `--frames 40-60` renders only those frames, to look at one spot; the video is made once every frame is there.
- The default driver model edits <!-- models:begin clip-length alibaba/happywan -->2 to 45 s<!-- models:end clip-length alibaba/happywan -->. The length is the camera's (`dur`): if the action needs another, ask the director.
- **Resume.** Run the same command again after a failed or cut-off render: finished frames are kept while the `.blend` files, textures, overrides, clay values and render code and settings are unchanged, and a change to any renders them all again. `story-shorts status` shows a render as running, interrupted or failed, and a second run of a running one is refused. Blender ends with its command, so after a session restart run it again before you report the driver as done.
- The full render writes `03_blender/shots/<shot>/driver/`: `<shot>_driver.mp4`, `driver.json`, `measure.json`, `beauty/`, `masks/<name>/` (each character, prop and moving set piece), `props_rgba/` (library props), the contact sheet, and `preview_top.png` and `preview_side.png` with the paths drawn over. It also prints the motion flags; the preview and a partial render do not.
- Never edit the video or its frames. Approval hashes the mp4, so a render that changes any pixel needs the user's yes again.
- Never delete `driver/sent/`: it holds the video each paid take was made from, which `check-clip` and `check-props` compare that take with.

## driver_overrides.json

`03_blender/shots/<shot>/driver_overrides.json` changes the driver without touching the approved `.blend`. Every key is optional and an unknown key is refused. Fix blocking in the build script; use this for the driver alone.

```json
{"light_state": "night", "samples": 48,
 "camera": {"offset": [0.0, -0.2, 0.0], "rotate_deg": [0, 0, 2], "lens": 32},
 "move": {"set_room_cabinet*": {"offset": [0.3, 0.0, 0.0], "yaw_deg": 0, "ramp": [1, 1]}}}
```

`library` names another library file (without `.blend`). `camera` takes either `offset`, `rotate_deg` and `lens`, or `keys`, which replace the whole move: `[{"frame": 1, "loc": [x, y, z], "look": [x, y, z], "lens": 32}]`. `move` shifts (world metres) and turns the objects matching a pattern, eased over the `ramp` frames. A camera change that leaves the camera plan goes to the director.

## check-motion

`story-shorts check-motion <shot>` measures every frame of the blocking in headless Blender and writes `qc/motion/<shot>.json` and `.md`; it exits 1 on a must-fix flag. It needs a library, and it also prints door clearances and each character's and prop's smallest and largest gap to what is under it. It measures again only when the blocking, overrides, clay values, a library or the cast changed. `approve` and the paid take refuse an open must-fix flag.

| Check | Flags (default limit) | `motion_checks` key |
|---|---|---|
| `hover` | a body or prop over 5 mm above its support for 6 frames, held by nothing | `hover_mm` |
| `gravity` | a free flight off 9.81 m/s2 by more than 0.3, or not along one line | `gravity_tol` |
| `slide` | a planted contact part that moves 40 mm | `slide_mm` |
| `contact` | a contact part sunk over 7 mm (20 mm into a rug or bedding) | `contact_mm` |
| `balance` | in a hold, weight over 10 mm outside the planted soles (should-fix only) | `balance_mm` |
| `overlap` | two bodies, or a body and furniture, over 25 mm into each other; not a thing or character and its parent | `overlap_mm` |
| `rest` | a resting prop that moves, rises or stands up with nothing touching it (must-fix) | none |
| `sweep` | a moving door or lid through furniture (must-fix) or within 20 mm | `clearance_mm` |
| `screen_gap` | the same coming within 3% of the frame width of furniture on screen (should-fix only) | `screen_gap_pct` |
| `off_lens` | a head under 35 degrees off the lens (stage 9, staging rules) | `lens_deg` |

All these limits come from one film and are provisional: look at the frames a flag names before you change the blocking. Where the fault is meant (a balloon that floats), ask the camera to add to the shot in `shots.json` `"motion_checks": {"skip": [{"check": "hover", "name": "balloon*", "reason": "it floats on a string"}]}`, or a changed limit such as `"slide_mm": 60`, then run `check-motion` again. A reason is required; without `name` the whole check is left out. A meant contact with no parent (who holds, carries or places whom) is an `overlap` skip with both names, `"name": "a+b"`; a body through furniture or a wall is moved or re-blocked, never declared. For `hover` and `rest`, a thing with another character's left and right hands within 3 cm (parts such as `mira_hand_L`; `arm` and `paw` count too) is held without a parent. Only the user can accept a must-fix at approval (`--override <reason>`).

The check has limits: it does not judge a swing against walls, frames or what the piece touches on frame 1, and a collection instance gets no mask and no motion facts (append, never instance).

## Check it yourself

- [ ] The video at speed, and the contact sheet, against the camera plan
- [ ] `qc/motion/<shot>.md` read: no must-fix left; each should-fix fixed or reported
- [ ] Contacts and paths on the top and side views, which show what the shot camera hides
- [ ] No head toward the lens; exits and paths toward the camera in profile
- [ ] Every door or lid: wall or clear space around its outline on each frame of the swing
- [ ] Key props at the same size and texture as in the other shots
- [ ] No real face or private text anywhere in frame

## Hand-off

Put these in the shot's `handoff.md`; the camera writes the edit prompt from them.

- The video's path, length and light state, and the result of `check-motion` with any flag left open.
- Which colour is which character.
- Each set piece and key prop with its place and size in percent of the frame (a prop's from its mask), and how many there are of each.
- The beats with their times, each character's eyeline target, and any light change.
- What is still wrong in the driver: the take will copy it.
