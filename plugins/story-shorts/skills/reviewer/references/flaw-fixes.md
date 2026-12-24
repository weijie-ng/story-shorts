# Suggested fix for each flag kind

A check writes each flag with a kind. The Known flaws block shows the fix its kind suggests (the `suggested` mark). A take gets the most demanding fix among its high flags (among all its flags when none is high), because a dearer fix also covers a cheaper one's flaw. From least to most demanding: `accept`, `trim`, `hand fix`, `edit`, `retake`, `blocking`. A low flag is `accept`. The suggestion is advice and a starting point: the user's own `--fix` always wins, and a go-ahead never accepts a flaw.

`blocking` is a change in the shot's clay or driver: where each character and prop stands, its path or where it looks. The change is free; the take made from it is a paid retake. A kind marked so suggests it on a `blender` or `driver` shot, where another take from the same blocking would repeat the flaw, and `retake` on a `frames` shot.

`collateral` (an edit changed something it was not asked to) has no suggestion: keep the source take, ask for a narrower edit, or retake.

A flaw within 0.5 s of a take's head or tail is a `trim` for a kind marked edge. A flaw with a time range (a `lens_look`) is a `trim` only when it touches one end and lasts at most half the take. A kind marked "when high" has the second fix when its flag is high. A `length` flag that gives a time means the take runs past its plan, so the stretch after it is trimmed off; one with no time (a short take) is a retake.

The table below is the code's table (`flaw_fixes.FIX_FOR_KIND`); a test keeps the two equal.

<!-- flaw-fixes:start -->
| Kind | Suggested fix |
|---|---|
| `identity` | edit |
| `anatomy` | edit |
| `look` | edit |
| `light` | edit (`hand fix` between two shots of a cut: the free tone match, `"tone"` in shots.json) |
| `scale` | edit |
| `prop_design` | edit |
| `object_permanence` | retake |
| `logic_physics` | retake |
| `set_continuity` | retake |
| `prompt` | retake |
| `rules` | retake |
| `position` | retake |
| `screen_direction` | retake |
| `other` | none: the reviewer chooses |
| `eyeline` | retake (`blocking` on a blender or driver shot) |
| `lens_look` | retake (`blocking` on a blender or driver shot) (edge: `trim` near the head or tail) |
| `collateral` | none: the reviewer chooses |
| `layout` | retake (`blocking` on a blender or driver shot) |
| `timing` | retake |
| `motion` | retake (`blocking` on a blender or driver shot) |
| `shape` | retake |
| `fps` | retake |
| `length` | retake (`trim` when the flag gives a time: the take runs long) |
| `frozen` | retake (edge: `trim` near the head or tail) |
| `jump` | retake (edge: `trim` near the head or tail) |
| `dissolve` | edit |
| `pop` | edit |
| `snap` | edit |
| `tone` | edit |
| `audio` | hand fix |
| `likeness` | edit |
| `sound` | hand fix |
| `story` | none: the reviewer chooses |
<!-- flaw-fixes:end -->
