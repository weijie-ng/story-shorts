# {{title}}: folder map

Claude loads this file in every session in this folder. It says where each file lives, which crew member writes it and what reads it. Check a folder here before you make a new one. Your own notes for Claude go under `## Notes` at the end.

| Path | Stage | Written by | What it holds | Read by |
|---|---|---|---|---|
| `story-shorts.toml` | 0, 1 | director | title, shape (aspect), models, prices, budget cap, check limits (`[checks]`), local ComfyUI address (`[local]`), whether Google's copies of requests are kept (`[privacy]`) | every command |
| `production.md` | all | director | the stage table, approvals, decisions | `status`, `doctor` |
| `.env` | 0 | you | `GEMINI_API_KEY` (and `OPENROUTER_API_KEY` for a film with a `driver` shot, or with a model whose record names OpenRouter, such as HappyWan), never committed | the paid commands, from this folder only |
| `.story-shorts/` | any | the tools | `spend.jsonl`, one line per paid call; `outcomes.jsonl`, what became of each paid result and why a shot kept failing; `claims/`, one record per paid driver job, so no job is paid twice; `faces/`, face measurements of real people (kept out of git); `pictures.json`, which pictures hold an applied `fix-frame`; `reservations.json`, the budget cap's holds, only while a paid command runs; `locks/` and `held_takes/`, which keep parallel runs off each other's records and take or run numbers (safe to ignore) | the cost gate, the cap, `status` and the record writers; never delete the logs, never edit these files by hand, and delete a claim only when a command's message says to |
| `raw/` | 1 | you | your own drawings, photos and notes | the art designer, as inputs to reference jobs |
| `01_story/` | 1, 3, 4, 5, 12, 13 | director; `timing.json` and `captions.json`: editor | `brief.md`, `script.md` (the draft of the story), `narration.json` (the spoken words from stage 4 on), `shot-list.md`, `timing.json`, `captions.json` (optional: captions moved, retimed or hidden) | `check-cuts` reads the first paragraph of `brief.md`; `prompts` and `shot` read its film kind and real people; `narrate` reads `narration.json`; layout reads `timing.json`; `export` reads `captions.json` |
| `02_references/` | 2, 6, 7 | art designer; `approved.json`: `approve` | `style/` (with `colour-script.md`: the colour plan and its keys), `voice/`, `characters/<name>/` (a real person's own photos in its `source/`), `props/<name>/`, `locations/<location>/`, `refs.json` (the jobs and the variables), `approved.json` (approved images of real people and where each came from) | `refs`, `frames`, `prompts`, `check-clip`, `check-faces`, `check-props`, layout |
| `03_blender/` | 7, 8, 9 | layout | `locations/` (location blockouts), `standins/`, `library/` (textured sets, props and lights for driver renders), `shots/<shot>/` (`.blend`, `clay/`, `stills/`, `handoff.md`; for a driver shot, `driver/` and `driver_overrides.json`), `clay-values.json`; a set or stand-in has `<name>-handoff.md` beside its `.blend` | `clay`, `check-clay`, `check-standin`, `driver`, `check-motion`, `check-props`, `shot`, camera, reviewer |
| `04_frames/` | 9 | camera | start and end frames of `frames` shots, and `frames.json` (their jobs) | `frames`, `prompts`, `shot` |
| `05_prompts/` | 5, 10, 11 | camera | `shots.json`, `camera-plan.md` (the camera's reasons and transitions, for the crew: no command reads it), `prompt-template.md` (a guide for the camera; no command reads it), and `S01.md`, `S02.md` and so on, and `G01.md` for each group of shots that share one call (built by `prompts`; its `## Runs` table is kept); a shot's optional `clay_checks` (what the clay must measure) and `mood` (its colour-script key) are in `shots.json`; `gates.json` (what the pilot and animatic approvals cover, written by `approve` and `animatic`) | `prompts`, `shot`, `cut`, `check-clip`, `clay`, `check-clay`, `approve`, `status` |
| `06_generations/` | 11 | camera | the takes (`S01_T01_360p.mp4`; every paid video is checked for shape, length, frame rate and sound, and only a wrong shape is refused); `_raw/` holds untrimmed restyles and paid videos refused for the wrong shape; `_groups/` holds each group's whole video as paid for; `_edits/` records what each `edit` was asked to change | `check-clip`, `cut` |
| `07_edit/` | 4, 10, 12, 13 | editor; `animatic/`: `animatic` | `vo/` (the narration recordings), `animatic/` (the film cut from free pictures), `sfx/` (sound effects: `sfx` writes each with its `.json` record; the user's own files go here too), rough cuts (`roughcut_v1.mp4`), captions, music (`music/music_vN`, with its notes) | `cut`, `check-cuts`, `export`, `approve`, `music` |
| `08_exports/` | 13 | editor | the finished film; empty until stage 13 | `export` |
| `qc/` | 2 to 4, 6 to 13 | every crew member, for tests; the reviewer, for reports | `standins/`, `clips/`, `groups/`, `cuts/`, `frames/` (with `fix/`, the `fix-frame` candidates), `locations/`, `references/`, `clay/`, `motion/`, `faces/`, `props/`, `patch/`, `narration/` (narration drafts), `flaws.json`, `flag-answers.jsonl` | the director and the reviewer; the editor reads `qc/cuts/`; `check-clay` and `approve` read `qc/clay/<shot>.json`, which `clay` writes |
| `tools/` | any | any crew member except the reviewer, whose helper scripts go under `qc/` | helper scripts written for this film; made when first needed | whoever wrote them |

## Source and generated files

- `01_story/narration.json` is the source of the spoken words from stage 4 on; `script.md` is the director's draft, so change a line in `narration.json` and, if the story changed, in `script.md` too. `05_prompts/camera-plan.md` is notes for the crew: where it disagrees with `shots.json`, `shots.json` wins.
- `05_prompts/shots.json` is the source of the shot plan once it exists. `01_story/shot-list.md` is the director's table of the same shots; `story-shorts prompts` warns where the two disagree on ids, order, length, route or location.
- `05_prompts/S01.md`, `S02.md` and the rest, and `G01.md` for each group, are generated from `shots.json` by `story-shorts prompts`. Never edit them by hand: the next run rewrites them (only a shot's `## Takes` table and a group's `## Runs` table are kept).
- A character's rules (`## Locked description`, `## Moving`, `## Cannot`) live only in its `character.md`. A prompt gets them through a variable such as `{MIRA}`, never as pasted text; `prompts` warns about a pasted run.
- Clay (`03_blender/shots/<shot>/clay/`), driver renders (`driver/` beside it), the checks in `qc/` and the cuts in `07_edit/` are generated by commands from the files above. Change the `.blend`, the library or `driver_overrides.json`, never a rendered frame: the next render replaces it.
- To redo an image, run its job again with `--force`. The old image moves to `_old/` in the same folder, named with the time; nothing else is needed and no copy under a new name should be kept. Narration keeps its own history of takes.

## Looks unused, is needed

- `01_story/brief.md`: `check-cuts` reads its first paragraph.
- `.story-shorts/`: the spend and outcome logs, the claims of paid driver jobs, the budget cap's reservations while a paid command runs, and the record writers' lock files. None of these is edited by hand.
- `08_exports/` and `qc/cuts/`: empty until stages 12 and 13 write into them.
- `_template` folders in `02_references/`: copy one to start a character, prop, location, style or voice. Every command skips them.
- `.gitignore`: keeps `.env`, the spend log's lock file, the cap's reservation files, this machine's job records (`claims/`, `held_takes/`), the record writers' lock files (`locks/`), real people's `source/` photos, the face measurements (`.story-shorts/faces/`) and the `qc/` folders whose checks can show a person (`faces/`, `clips/`, `groups/`, `frames/`, `standins/`, `cuts/`, `references/`, `patch/`) out of git. Everything else is yours to commit or ignore.

## Notes

Your own notes for Claude about this film go here.
