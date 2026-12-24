# Set continuity: the set against itself

`check-clip` and `check-cuts` catch sudden changes. A set piece that slides during a pan, a floor that widens a little each half second, or a door that opens the other way in another shot raises no flag, so the reviewer compares the set with itself. Do it for every take and every cut, flags or none.

## Contents

[Every take](#every-take-stage-11) · [A camera move](#a-camera-move) · [A blender take beside its clay](#a-blender-take-beside-its-clay) · [Every scene in a cut](#every-scene-in-a-cut-stages-12-and-13) · [Every join](#every-join-stages-12-and-13) · [Look and light across a scene](#look-and-light-across-a-scene) · [Across a cut inside a take](#across-a-cut-inside-a-take) · [Doors, windows and furniture](#doors-windows-and-furniture) · [Reporting](#reporting)

## Every take (stage 11)

`check-clip` writes `qc/clips/<shot>_<take>_ends.png` (free): the first, middle and last frame side by side, each labelled with its time, and a fourth tile, a 50/50 blend of the first and last frame. The report lists it as `ends`. Read it for every take, before the stills.

- **Still camera** (no move in the camera plan): the set does not move at all. In the blend tile, the floor, walls, doorways and set pieces show one sharp image with no double edge; only the characters and props that move by themselves may double. A double edge on the set, or a floor, wall or doorway that is wider, narrower or bent in the last tile than in the first, is a set change, however small each half-second step was.
- **Camera move:** see below.

Read the first tile against the last by their edges: the floor's left and right edges where they meet the walls, the far wall's top and bottom, each doorway and window frame, each set piece's position against the one beside it. Enlarge any region that looks different (the crop recipe is in SKILL.md).

## A camera move

While the camera moves, everything shifts, so a shift is not the test. Static set pieces keep their order and their spacing relative to each other:
- Pieces at about the same depth keep the same gaps between them, still to still.
- A nearer piece moves farther across the frame than a farther one, in the same direction, and may pass in front of it: that is parallax and correct, not a flaw.
- A piece that slides against its neighbours at the same depth, moves the opposite way across the frame from the rest of the set, or changes size without the camera nearing it is a set change.
- A snap: a row of set pieces changes layout in one frame, under any camera move (a truck, a dolly, a zoom, an arc). Two stills 0.5 s apart read it as the move. Every `snap` candidate the report lists (`local.snap_regions`, `local.aligned_snap_regions`) is stepped through at full frame rate; a snap is reported, not flagged, and on real takes most are a figure moving across a band.
- A tone jump: the exposure or colour of the whole frame changes in one frame. A still 0.5 s apart reads it as a light change. Every `tone` time in the report is stepped through at full frame rate.

Make a strip of the set through the whole move, a still every 0.5 s, cropped to the set band (make `qc/clips/crops/` first). Here the move runs from 0.4 s to 2.6 s; every 12th frame of a 24 fps take, so the stills fall at about 0.4, 0.9, 1.4, 1.9 and 2.4 s. For another move, set `-ss` to its start, `-t` to its length and the tile count to about two per second of the move, plus one:

```
ffmpeg -v error -y -ss 0.4 -t 2.2 -i 06_generations/S04_T02_360p.mp4 -vf "select='not(mod(n\,12))',crop=iw:ih*0.5:0:ih*0.25,scale=320:-2,tile=5x1" -frames:v 1 qc/clips/crops/S04_T02_move_strip.png
```

Name each static piece in the first still, then give its position (x as a fraction of the frame width, from the strip) in each later still. Positions should change smoothly in one direction, and the gaps between pieces at one depth should stay.

## A blender take beside its clay

The clay holds every piece where it belongs at every time, so on a `blender` take pair take and clay, not only at the plan's beats and both ends: every 0.5 s through the whole move, and at each flagged time. One row per time, take left, clay right:

```
ffmpeg -v error -y -ss 0.4 -t 2.2 -i 06_generations/S05_T01_360p.mp4 -ss 0.4 -t 2.2 -i 03_blender/shots/S05/clay/S05_clay.mp4 -filter_complex "[0:v]select='not(mod(n\,12))',scale=-2:240[a];[1:v]select='not(mod(n\,12))',scale=-2:240[b];[a][b]hstack,tile=1x5" -frames:v 1 qc/clips/crops/S05_T01_vs_clay_move.png
```

In each row compare the position, size and order of every set piece (not the characters only). A set piece in a different place from the clay in a row is a finding: report it with that row's time. If the take is right and the clay is wrong, the fix is a clay change by layout.

A `driver` take is paired the same way, with `03_blender/shots/<shot>/driver/<shot>_driver.mp4` as the second input.

## Every scene in a cut (stages 12 and 13)

`check-cuts` writes `qc/cuts/<cut>/scene_<scene>.png` for each scene with two or more shots in the cut: one labelled row per shot, in cut order, each its first, middle and last frame, with the location's `establishing.png` as the first tile when it exists. `<scene>` is the shot's `scene` in `shots.json` and the folder under `02_references/locations/`. Read every sheet:

1. Open the location's `floor-plan.json` and `location.md` `## Layout`: the walls, each door (wall, position, `swing`, `hinge`), windows and furniture, with their positions.
2. For each row, find each of those in the tiles and compare it with the plan and with the establishing tile, then with the other rows. The rows are not neighbours in the cut: compare S03 with S09 as well as S03 with S04.
3. Enlarge any tile that looks different (a crop, as in SKILL.md) and put the two shots' crops side by side.
4. Write one `Scene <name> (<shots>):` line per sheet in the cut verdict (see Reporting), even when nothing differs. A scene seen in only one shot has no sheet; its set is checked in that take's ends image.

`check-cuts` writes no sheets for an export (it has no edit list). At stage 13, read the sheets of the rough cut the export was built from, `qc/cuts/roughcut_vN/scene_<scene>.png`; if a shot was retaken or re-cut since, run `story-shorts cut` and `check-cuts` on the new rough cut first.

A sheet holds at most 8 shots: a longer scene goes on in `scene_<scene>_p2.png` and so on. Read every page, and compare across pages too.

## Every join (stages 12 and 13)

`check-cuts` writes `qc/cuts/<cut>/join_<A>_<B>.png` for every cut: four stills of the last second of shot A, four of the first second of shot B, what each declares (`state_out`, `state_in`) and what differs. Read every sheet, the ones with nothing declared different too, because a declaration can be wrong or missing:

1. For each character and story prop: where it is at the end of A, where at the start of B, and how it got there. It must have stayed, been seen to move, or left and come in by a way that agrees (the screen side, the door). Check its condition too: which hand holds it, a lid or drawer open or shut, wet, torn, dirty or bandaged. Nothing heals, dries or closes by itself, and B does not redo what A finished (a few frames of overlap on a cut on action are fine).
2. The door open or shut, the light and the room, the same way.
3. A `not explained:` line is a finding to confirm on the stills; a `planned:` one must still read to a viewer who has no `state_reason`.
4. Write the `Join:` line. Something that appears, vanishes, jumps to another place or changes state with nothing showing how is a **must-fix**; name the free fix first (a trim before it leaves the frame, a change of blocking so that the next shot starts where this one ends, footage reused to show the move).

An export has no join sheets: read those of the rough cut it was built from.

## Look and light across a scene

Read the same scene sheets for the look and the light. For each row, compare the grade, the light state and the weather with the other rows and with the establishing tile.

1. The base look and the key are the same in every shot of the scene, unless the colour script plans a change at a shot of it.
2. The light state and the weather are as the location's `location.md` states them for each shot's `lighting`.
3. Read the light step `check-cuts` prints at every cut and its `look` and `light` flags. A flag is a jump inside a scene that no colour-script change or light change plans. The cut's `report.json` gives a planned change as `planned_change`. The limits are provisional: a flag is a reason to look, not a verdict. A `light` step is closed free with the `"tone"` line the flag names.
4. Write one `Look and light <scene> (<shots>):` line per sheet (see Reporting).

## Across a cut inside a take

A grouped take is one video with hard cuts inside it, split into one piece per shot. Read the group's stills with the pieces' own. The video model drifts most late in a take and just after a cut, so read each cut on its two sides.

1. **Identity, early and late.** Put the first shot's still of each character beside the last shot's still, and both against the model sheet: face, hair, costume and proportions. A change late in the take is a flaw even when the shot before it shows the same change.
2. **Position.** Where each character and prop stands in the last frame before the cut and in the first frame after it. A move across the cut must be one the text plans.
3. **Screen direction.** Which way each character faces and which side of the frame each enters from. A character who moves across a cut keeps screen direction unless the text plans a change.
4. **Look and light.** The grade, the light and the weather on both sides, against the STYLE, mood key and LIGHTING of each shot. A change that the group's own text plans is not a flaw.
5. Confirm each flag from the group check on enlarged stills at the cut time, two frames before and two after. Write what you read on the `Group:` line of the verdict.

## Doors, windows and furniture

Check against one fact, the plan, not against each other:
- **Door:** which wall it is in, its position along that wall, its width, the side of the hinge and the swing. Hinge and swing are seen from inside the room, facing the door's wall: `"hinge": "left"` means the leaf is hinged on the left of the opening, `"swing": "in"` that it opens into the room. In each shot where the door is open or opening, say which edge the leaf is hinged on and which side of the wall it stands. A shot that looks at the door from outside the room sees the plan's left hinge on the right of the frame.
- **Window and furniture:** the wall, the position along it, the size, and the order of one piece against the next.
- **A door with neither `swing` nor `hinge`** in the plan cannot be checked against the plan (`story-shorts refs` printed a note for it). Ask the director for the art designer to decide and record both, taking them from the kept shot that shows the door most clearly, then check every other shot of the location against that.

## Reporting

- A set change you can see on the ends image, a strip or a pair is **confirmed**: a **must-fix** whatever its size, reported with its time or its shots (for example, "the wardrobe is 0.08 of the frame width nearer the window at 2.4 s than at 0.4 s", "the door opens outward in S09 and inward in S03; the plan says in, hinge left"). A cut with one is `fix`. An `unconfirmed` one is one you cannot see on an enlarged view.
- The scene line of the cut verdict names the scene, its shots, then each door's hinge and swing and each piece's position against the plan, and any shot found different: `Scene attic (S03,S05,S09): door hinge left, swings in in all three, matches the plan; wardrobe in the same place`.
- Name the cheapest fix. A take: a retake with the set's order and positions written into the prompt (camera, a new take), a trim to before the change starts (camera), or a clay change (layout, free; on a `driver` shot a change to the blocking or the library, then a new driver render). A door: a retake of the shot that differs, with the swing written into its prompt from the plan (camera); the art designer's record when the plan has none.
- Log a must-fix left on a kept take with `story-shorts flaw <shot> <take> "<what, with its time>"`.
- Parallax that keeps the order and spacing is dismissed, with the strip's path as the reason.
