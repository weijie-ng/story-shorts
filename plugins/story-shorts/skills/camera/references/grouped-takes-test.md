# The grouped-take live test

How to measure grouped takes before trusting them. It applies to any video model whose record says it can cut within a take (`cuts_in_take`); HappyWan is the first. It is paid, so it never runs in the normal test suite and never runs by itself. Every number below is a starting point, labelled provisional, until this test has been run on real takes.

The group prompt it runs is described in [grouped-takes.md](grouped-takes.md). The values it sets, for HappyWan, are in [happywan-facts.md](happywan-facts.md#grouped-takes), and that model's sourced prompt rules are in [happywan-prompting.md](happywan-prompting.md).

## What it compares

The same shots (3 up to the record's `group_max_shots`) made two ways, from the same references and frames:

- **Grouped:** one call, `story-shorts shot G01`.
- **One by one:** each member alone, in order. The first shot as the group sends it (a reference group's references and map, or a frame group's start frame), the rest chained from the lone take before them. This is today's way.

It compares four things. Both ways are counted from the same kind of report: the check-clip report of one take of each shot (the piece, or the first take made alone), so a shot retaken alone counts once and no flag counts twice:

- identity flags of the first shot (early) and of the last shot (late);
- continuity flags (`position`, `screen_direction`, `light` and `look`), summed over the shots' reports;
- how close each cut lands to its plan, in seconds (grouped only);
- cost, counting retakes.

The group check's own flags (its continuity flags, and its identity flags inside the first and the last piece) are separate rows. A shot made alone has no such report, so they are never added to the grouped column.

## Setup

- A film folder with one group of 3 shots, or up to `group_max_shots`, in one scene, a reference group (the cast comes from references), and every reference and frame made.
- The keys: `OPENROUTER_API_KEY` and `GEMINI_API_KEY` in the environment.
- The budget cap set for the film, and `STORY_SHORTS_LIVE_MAX_USD` set (default 8). The test adds each lone take's review to the lone prices and fails before sending when the estimate is over it.
- `STORY_SHORTS_LIVE=1` and `STORY_SHORTS_LIVE_FILM` set to the film folder. Without all of these the test is skipped.

## Run order

1. `story-shorts shot G01 --dry-run`. Read the estimate and the retake line.
2. `story-shorts shot G01`, at the record's `test_res`. This is the group's test run, R01.
3. Each member alone, in order: `story-shorts shot S01 --alone`, then `story-shorts shot S02 --alone`, then the rest. In a reference group the first member sends the group's references and its reference map, as the group does, so the two arms start from the same images and words. A later member that is chained starts from the kept take of the shot before it, which is that shot's lone take (the group's piece is not the one ticked), so tick the Kept column of each lone take before the next; a later member with no chain frame sends the group's references and map. The lone prices come from the group's retake line in step 1, because a lone dry run of a chained shot is refused until then.
4. No separate check: `story-shorts shot` reviews each take it makes, so the pieces, the group and each lone take already have reports. (`check-clip --all` would also review every other pending take in the film.) Check a take with `story-shorts check-clip S01` only when its review failed.
5. `tests/live/group_compare.py` writes `qc/groups/G01_comparison.md`. The live test calls it. The test asserts only that the run happened and the table exists, never a quality number.

Run it at the record's test resolution (`test_res`). Repeat for at least 3 groups before changing any cap.

## Who reads what

- The reviewer reads `qc/groups/G01_R01.md` and each piece's report, fills the `Group:` line of the verdict, and reads the comparison table. A flag is confirmed on stills before it counts.
- The director reads the reviewer's line and decides, then logs the result under `## Decisions` in `production.md`.

## Decision rules

Each is a starting point (provisional), to be replaced as the data comes in.

- **Raise `group_max_shots` by one** only when, over at least 3 groups at the current cap, the late-piece identity flags are no more than for the same shots made alone, every cut is within the record's `cut_tol_s` of its plan, and the group check raised no high `position` or `screen_direction` flag.
- **Lower it** when two of three groups show a late identity flag that the alone takes did not.
- **Set `group_max_s`** to the longest group, in seconds, whose last piece held its characters as well as the same shot made alone. Leave it 0 while no group has been tested past a few shots: the model's `max_s` (or `max_two_frames_s`) then bounds a group, and `story-shorts prompts` warns past `group_max_s` once it is set. Lower it when the last piece of a long group drifts and the alone take did not.
- **Set `cut_tol_s`, `cut_search_s` and `PROVISIONAL_CUT_MIN_STEP`** from the measured cut errors and from the false finds: cuts found where none was planned.
- **Check the light and colour limits** (`[checks] light_step_medium` and `light_step_high` of `story-shorts.toml`, and `look_light.PROVISIONAL_LOOK_CHROMA`, which belong to the look and light checks) against the group check's `light` and `look` flags and what the reviewer judged real. Report the result to the look and light calibration in `tests/live/README.md`, which owns those numbers. This test sets none of them.
- **Cost.** Count the retakes. A group is cheaper only when its retakes are fewer than the one-by-one retakes by about the cost of its longer redo. Quote both costs from `story-shorts shot S03 --dry-run`.

## Where the results go

Under `## Decisions` in the film's `production.md`, then into `model_table.py` (the record) and the facts file. Delete "provisional" from a value only after this test has been run for it, and write the films and the date next to it.
