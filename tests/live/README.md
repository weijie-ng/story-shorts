# Live tests

Tests in this folder call paid APIs with your own key and your own images. They are skipped unless `STORY_SHORTS_LIVE=1` is set, and they are left out of the sdist.

There are no paid live tests at the moment. The storyboard-panel acceptance test went away with the panels. The folder also holds the calibration script for the cut limits, which is free (see the end of this file).

## Calibrating the look and light limits of check-cuts

`check-cuts` flags a brightness jump (`light`) or a colour jump (`look`) at a cut inside one scene when no change is planned there. The two limits are `PROVISIONAL_LIGHT_DL` (12 L*) and `PROVISIONAL_LOOK_CHROMA` (10) in `look_light.py`. They were set from reasoning, not from real cuts. Whole-frame means move several L* units between two angles of one lit room, so the limits sit well above that. They are advice: a flag is `medium` and never changes a verdict by itself.

The script `calibrate_cut_tone.py` sets real limits. It spends no money and calls no API. The cuts are checked with `story-shorts check-cuts`, which is free.

1. Collect cuts from at least three real films. Each film needs its `shots.json` and its colour script. Run `story-shorts check-cuts <rough cut>` on each. Each run writes `qc/cuts/<cut name>/report.json`, with `dL`, `da`, `db`, `same_scene` and `planned_change` for every cut.
2. The director marks each cut inside one scene in a file `labels.json`: `{"<cut name>": {"S04>S05": "light", "S05>S06": "look", "S06>S07": "ok"}}`. "light" means a viewer sees a jump in brightness that the story did not plan, "look" a jump in colour, "ok" no jump. Label a cut by what the viewer sees. Brightness is set from the "light" and "ok" cuts and colour from the "look" and "ok" cuts, so a brightness mistake does not spoil the colour limit. Only cuts that `check-cuts` can flag count: a cut that the report calls planned (`planned_change`) or between two scenes is skipped and listed, because `check-cuts` never flags it.
3. Run `story-shorts-python tests/live/calibrate_cut_tone.py <qc/cuts folder> labels.json`. For brightness (abs dL) and for colour (chroma, `sqrt(da^2 + db^2)`) it prints the values of the "ok" cuts and of the cuts labelled for that measure, the highest "ok" value, the lowest mistake value and a suggested limit. The limit is the midpoint when the two groups separate. When they overlap it says "no clean limit: n ok above n mistake" and gives the overlap.
4. Replace the two constants with the suggested limits, rounded. Delete "provisional" from the flag texts and from `look_limits` in the report. Drop `PROVISIONAL_` from the constant names. Write the films, the number of cuts and the date in the comment above the constants, as the other limits in `check_cuts.py` and `check_clip.py` do.
5. Read the cuts the director called a mistake that no limit finds. They show that the measure is too coarse: a whole-frame mean cannot tell a grade change from a change of what fills the frame. A per-region measure is the follow-up.

The review's `look` and `light` categories in `check-clip` get their real error rate only from the calibration of `check-clip` on real takes (#74).
