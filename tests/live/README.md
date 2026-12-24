# Live tests

Tests in this folder call paid APIs with your own key and your own images. They are skipped unless `STORY_SHORTS_LIVE=1` is set, and they are left out of the sdist.

There is one paid live test: `test_group_takes.py`, the comparison of a grouped take with the same shots made one by one (see below). The storyboard-panel acceptance test went away with the panels. The folder also holds the calibration script for the cut limits, which is free (see the end of this file), and `group_compare.py`, which reads the files a group run leaves and writes the comparison table; it is free.

## Grouped takes against shots made one by one

`test_group_takes.py` runs a group once (`story-shorts shot G01`, at the test resolution), then each of its shots alone (`story-shorts shot S01 --alone`, then `S02`, and the rest; the first sends the group's references and map, the rest chain from the lone take before them), (each `shot` also reviews the takes it makes, so no separate check runs). A chained shot needs the piece before it kept, so the test ticks each lone take before the next, and it takes the lone prices from the group's retake line. Then `group_compare.compare` writes `qc/groups/G01_comparison.md`. It compares, from one check-clip report per shot on each side (the piece, or the first take made alone), the identity flags of the first and the last shot, the continuity flags (`position`, `screen_direction`, `light`, `look`) summed over the shots, how close each cut lands to its plan and the cost, counting retakes. The group check's own flags are separate rows, since a shot made alone has no such report.

It spends money, so it runs only when all of these are set:

- `STORY_SHORTS_LIVE=1`, `OPENROUTER_API_KEY` and `GEMINI_API_KEY`;
- `STORY_SHORTS_LIVE_FILM`, a film folder with one group of 3 or 4 shots (a reference group), every reference and frame made, and `[budget] cap_usd` set;
- `STORY_SHORTS_LIVE_MAX_USD`, optional, default 8. The test makes the group's dry run and takes each shot's lone price from it, adds one review price per shot, and fails before sending when the total estimate is over it.

Run it with `python -m pytest tests/live/test_group_takes.py`. It asserts only that the run happened and the table exists. It never asserts a quality number: the numbers are for a person to read. The caps and limits it sets are provisional until it has been run on at least 3 groups. The steps, who reads what and the decision rules are in `plugins/story-shorts/skills/camera/references/grouped-takes-test.md`. The group check's `light` and `look` flags are an input to the calibration in the next section, which owns those limits.

`tests/test_group_compare.py` tests `group_compare.py` offline, with fake files.

## Calibrating the look and light limits of check-cuts

`check-cuts` flags a brightness step (`light`) or a colour jump (`look`) at a cut inside one scene when no change is planned there. Both compare the second before the cut with the second after it. The brightness limits are `[checks] light_step_medium` (4 L*) and `light_step_high` (8 L*), whose defaults are in `project.DEFAULT_CHECKS`; the colour limit is `PROVISIONAL_LOOK_CHROMA` (10) in `look_light.py`. The brightness limits rest on one film's cuts and the colour limit on reasoning. They are advice: a flag never stops a cut or an export.

The script `calibrate_cut_tone.py` sets real limits. It spends no money and calls no API. The cuts are checked with `story-shorts check-cuts`, which is free.

1. Collect cuts from at least three real films. Each film needs its `shots.json` and its colour script. Run `story-shorts check-cuts <rough cut>` on each. Each run writes `qc/cuts/<cut name>/report.json`, with `dL`, `da`, `db`, `same_scene` and `planned_change` for every cut.
2. The director marks each cut inside one scene in a file `labels.json`: `{"<cut name>": {"S04>S05": "light", "S05>S06": "look", "S06>S07": "ok"}}`. "light" means a viewer sees a jump in brightness that the story did not plan, "look" a jump in colour, "ok" no jump. Label a cut by what the viewer sees. Brightness is set from the "light" and "ok" cuts and colour from the "look" and "ok" cuts, so a brightness mistake does not spoil the colour limit. Only cuts that `check-cuts` can flag count: a cut that the report calls planned (`planned_change`) or between two scenes is skipped and listed, because `check-cuts` never flags it.
3. Run `story-shorts-python tests/live/calibrate_cut_tone.py <qc/cuts folder> labels.json`. For brightness (abs dL) and for colour (chroma, `sqrt(da^2 + db^2)`) it prints the values of the "ok" cuts and of the cuts labelled for that measure, the highest "ok" value, the lowest mistake value and a suggested limit. The limit is the midpoint when the two groups separate. When they overlap it says "no clean limit: n ok above n mistake" and gives the overlap.
4. Put the suggested limits, rounded, in `project.DEFAULT_CHECKS` (`light_step_medium`, with `light_step_high` above it) and in `look_light.py` (the colour limit). Delete "provisional" from the flag texts and from `look_limits` in the report, and drop `PROVISIONAL_` from the constant name. Write the films, the number of cuts and the date in the comment above each, as the other limits in `check_cuts.py` and `check_clip.py` do.
5. Read the cuts the director called a mistake that no limit finds. They show that the measure is too coarse: a whole-frame mean cannot tell a grade change from a change of what fills the frame. A per-region measure is the follow-up.

The review's `look` and `light` categories in `check-clip` get their real error rate only from the calibration of `check-clip` on real takes (#74).
