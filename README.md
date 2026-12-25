# story-shorts

A Claude Code plugin for making a short AI film, vertical (9:16) or widescreen (16:9), by talking to Claude. You say
"let's make a short" and the **director** skill walks you through the story, the look, the narration, the references,
the Blender blocking, the takes and the cut. Four crew agents (art designer, camera, layout, editor) and a reviewer do
the specialist work. The bundled `story-shorts` command does the paid and file-heavy parts: image and video generation
with Gemini (or HappyWan through OpenRouter), headless Blender renders, continuity checks and the rough cut.

## Install

You need:

- [Claude Code](https://claude.com/claude-code)
- [uv](https://docs.astral.sh/uv/getting-started/installation/) (Windows: `winget install astral-sh.uv`; macOS: `brew install uv`; Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`). The `story-shorts` command runs through `uv run`, and the first run installs its Python dependencies.
- [ffmpeg](https://ffmpeg.org/) with `ffprobe` on your PATH (Windows: `winget install Gyan.FFmpeg`; macOS: `brew install ffmpeg`; Linux: `sudo apt install ffmpeg`)
- [Blender](https://www.blender.org/download/) 5.2 or newer (run headless; no add-on needed). On Linux, put `blender` on your PATH or set `[blender] path` in the film's `story-shorts.toml`: there is no standard install folder to look in.
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey)
- An [OpenRouter](https://openrouter.ai/) API key, only for a film that uses HappyWan or has a `driver` shot

This repository is the marketplace. In Claude Code:

```
/plugin marketplace add weijie-ng/story-shorts
/plugin install story-shorts@story-shorts
```

To work from a local clone instead, give `/plugin marketplace add` the clone's folder path in place of
`weijie-ng/story-shorts`.

Install at **user** scope: choose it when `/plugin install` asks, or run
`claude plugin install story-shorts@story-shorts --scope user` in a terminal. Project and local scope enable the
plugin only in the folder you installed from, so it would be off in the film folder that `init` makes inside it.

Then run `/reload-plugins` or start a new session. The plugin puts `story-shorts` on the Bash tool's PATH.

### Optional tools

A stylised film with invented characters needs none of these. None is shipped with the plugin.

| Tool | For | How to get it | Licence |
|---|---|---|---|
| [cloudflared](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/) | `shot --tunnel` on a `driver` shot; not needed if you host the video yourself (`--source-url`) | Windows `winget install Cloudflare.cloudflared`; other systems, the linked page | Apache-2.0 |
| [ComfyUI](https://github.com/Comfy-Org/ComfyUI), which you install and run yourself | `fix-frame`, slow motion in the cut (`speed` below 1) and `sfx` sound effects | the linked page, then the model files below; `story-shorts doctor` names any that are missing | GPL-3.0; each model file has its own licence, so read it where you download it |
| YuNet and SFace face models | `check-faces`: likeness of real people, and looks into the lens | `story-shorts check-faces --setup` | MIT (YuNet), Apache-2.0 (SFace) |
| an MCP server for ComfyUI: [comfy-mcp](https://github.com/Comfy-Org/comfy-mcp) by ComfyUI's makers, or [comfyui-mcp](https://github.com/artokun/comfyui-mcp) | running and debugging your own ComfyUI from the main Claude Code conversation; nothing in this plugin needs one | the linked page; read what it installs into your ComfyUI first | on each page |
| mediapipe and its `face_landmarker.task` | a finer reading of where eyes point; without them only the head's direction is read | install the `mediapipe` package where story-shorts runs; `story-shorts check-faces --setup` fetches the file | Apache-2.0 |

The ComfyUI model files are, under its `models/` folder: for `fix-frame`,
`diffusion_models/qwen_image_2.1_turbo_int8_convrot.safetensors`,
`text_encoders/qwen3vl_8b_int8_convrot.safetensors` and `vae/qwen_image_2.1_vae_bf16.safetensors`; for slow motion,
`frame_interpolation/film_net_fp16.safetensors`; for sound effects, `checkpoints/stable_audio_3_small_sfx.safetensors`
and `text_encoders/t5gemma_b_b_ul2.safetensors` from
[Comfy-Org/stable-audio-3](https://huggingface.co/Comfy-Org/stable-audio-3). Before you sell a film with these sounds,
read the weights' [Stability AI Community License](https://stability.ai/community-license-agreement), which asks
commercial users to register and ends above US$1,000,000 of annual revenue (the text encoder is under the
[Gemma Terms](https://ai.google.dev/gemma/terms)). The insightface face models are not used: they are licensed for
non-commercial research only.

## Your first film

The `story-shorts` command is on the PATH only inside Claude Code (the plugin adds it for Claude's Bash tool); it is not
a command in your own terminal. The same goes for `story-shorts-python`, which runs helper Python in the plugin's
environment. Start Claude Code in the folder where you want the film to live and ask Claude to run `story-shorts init
my-film` (add `--with-example` for a small finished example film, `--title` to set the title); "start a new film" works
too. `init` creates the `my-film` folder inside it.

If the folder you are in already holds your own files and your `.env`, run `story-shorts init .` in it instead. It adds
the template's files and folders around yours, never overwrites or changes a file that exists, and prints what it
skipped. It refuses a folder that already has a `story-shorts.toml`, and `init <other folder>` still refuses a folder
that is not empty. The key is read only from the film folder's own `.env`, never from a parent folder; if it is missing,
the error names the file it looked for.

If you prefer a terminal, `uv tool install ./plugins/story-shorts` from a clone of this repository
(`git clone https://github.com/weijie-ng/story-shorts`) installs the same command for your shell (run `uv tool update-shell` once if the shell can't find it). That copy is for the commands
that don't need the bundled Blender skills: `story-shorts blender run` scripts that import their `bx_*` helpers work
only through the plugin.

**Check where you are first.** The default `blender` route uploads a video for Omni to edit. Google does not offer that in
the European Economic Area, Switzerland or the UK (its Omni skill adds some US states): a film made there uses the
`frames` or `driver` route, and `story-shorts edit` does not work. In the EEA, Switzerland and the UK Google also
refuses images containing minors, and anywhere images of certain recognisable people
([Google's Omni limitations](https://aistudio.google.com/docs/omni#limitations), read 2026-12-25; untried here).

Before the first session, put your Gemini key (from Google AI Studio) in the film folder's `.env`: copy
`.env.example`, which `init` writes, to `.env` (the `.gitignore` of a new film already leaves `.env` out) and fill in:

```
GEMINI_API_KEY=your-key-here
```

Never commit a real key. Then open the `my-film` folder in Claude Code and say "let's make a short". At stage 0 the
director runs `story-shorts doctor` (checks uv, ffmpeg, Blender, the Python packages and the key; run it again when
something on the machine changes; its lines on optional tools are information, apart from `cloudflared` on a film
with a `driver` shot) and, once per film, `story-shorts doctor --live` (small paid calls, one for each route the film uses, though none yet for a `driver` take; about <!-- models:begin doctor-live-cost -->US$0.25<!-- models:end doctor-live-cost --> for every route, that show a changed request before a film
depends on it; a film on HappyWan sends its own model's clip, <!-- models:begin doctor-clip-probe -->a 2 s clip at 480p, about US$0.10, or US$0.14 on Prime<!-- models:end doctor-clip-probe -->, in place of the
Omni one; a film with no `blender` shot skips the restyle call; `--route <!-- models:begin doctor-routes -->restyle|frames|image|tts<!-- models:end doctor-routes -->` probes one route). A
wrong-shape take points at the probe of its own route. Each session starts with
`story-shorts status`, which shows the stage you are at, the paid videos the film holds (takes, untrimmed restyles, refused videos, group runs, billed calls with no video, each with the command that deals with it), the money spent on used, rejected and open results, renders and paid jobs that are not finished, and every `_old/` folder with what it keeps. `story-shorts off-spec <film> <film> ...` pools the Off spec counts of several films' spend logs (free, read-only), because one film makes too few calls to judge a change.

## The stages

Each stage ends only when you say yes. The film's state lives in `production.md` in the film folder.

| # | Stage | # | Stage |
|---|---|---|---|
| 0 | Setup | 7 | Locations |
| 1 | Brief | 8 | Stand-ins |
| 2 | Look and voice lock | 9 | Blocking and clay |
| 3 | Script | 10 | Prompts |
| 4 | Narration | 11 | Takes |
| 5 | Shot list | 12 | Rough cut |
| 6 | References | 13 | Assemble and export |

Each shot takes one of three routes: `blender` (block the shot in 3D, render a lit, value-coded clay pass, restyle it
with Omni), `frames` (generate start and end frames, then a clip) or `driver` (render the blocking with textured sets
and props, then have HappyWan edit that video into footage). `driver` is for photoreal or mixed films, and films with
real people, where a face or a prop must stay the same from shot to shot: the flat clay does not guarantee that. Those
films also record why each shot has its route, and try 2 or 3 shots as a pilot before the full build. Before the paid
takes, `story-shorts animatic` cuts the whole film from free pictures for you to approve. Details are in the
[director skill](plugins/story-shorts/skills/director/SKILL.md).

`story-shorts export` (free) finishes the film: captions burned in, the sound brought to -14 LUFS with a true-peak
limiter (`--loudness N` for another level, `off` to leave it), an optional music bed (`--music`, a track far
shorter than the film repeated with a crossfade; `--music-db N` sets its level) and the 2.39 letterbox. It then warns about black, still or
silent stretches, with their time and shot.

**Real people.** The brief lists them, and each one's `character.md` says `**Type:** real person`. Put their own photos
in `02_references/characters/<name>/source/`, at least two different ones, cropped to that person. A photo is their
identity reference, so no hero portrait is generated for them. `story-shorts check-faces` scores likeness on your
machine; a score is a reason to look, never a verdict, and it is weak for young children. Attached photos go to the
model providers, so use only photos you may send, of people who agreed to be in the film (for a child, a parent or
guardian agrees).

**What git leaves out.** A new film's `.gitignore` leaves out, whatever the brief says, each character's `source/` photos,
the face measurements in `.story-shorts/faces/`, and the `qc/` folders where a check writes scores, stills or sheets that
can show a person: `faces/`, `clips/`, `groups/`, `frames/`, `standins/`, `cuts/`, `references/` and `patch/`. The rest of
the film is not left out. `raw/` (your own drawings, photos and video), the crops and reference images made from a
person's photos, the frames and the takes can show them; `02_references/approved.json` holds photo file names, likeness
scores and the words of an override, but no picture. So keep a film with real people out of a public repository.

A clone therefore lacks the check reports in those folders; the reports in `qc/clay/`, `qc/motion/` and `qc/props/`
stay. `status` and `take keep` there know nothing of the flags in a missing report (`take keep` still refuses a take
whose row records more high flags than have answers), and `check-clip --all` reviews every take again, which costs
money. A film with no real people can keep the reports: add the lines `!qc/clips/` and
`!qc/groups/` to its `.gitignore`, in place of `qc/clips/` and `qc/groups/`. Any left-out path can be kept the same way,
by turning its line into `!` followed by the same line, such as `!02_references/characters/*/source/`: `doctor` and
`migrate` then leave it alone.

For an older film, `story-shorts doctor` names the lines it lacks and the files git already tracks, and
`story-shorts migrate` adds the lines. On a film with no folder to rename, `migrate` changes only `.gitignore`.

The look is stated once and checked everywhere. The locked style gives the base look and its base grade. The director's colour script (`02_references/style/colour-script.md`) plans each change of grade, and each shot names its key in `mood`. Each light state of a location also gives its weather. The camera pastes them into the prompt, and `story-shorts check-clip` and `story-shorts check-cuts` check the take against the same words and images. The limits of the cut flags are provisional until they are set on real cuts.

## The film folder

Every film folder has the same layout. This table is also the film's own `CLAUDE.md`, which Claude loads in every
session there, so check it before making a new folder. `05_prompts/shots.json` is the source of the shot plan, and
`05_prompts/S01.md` and the other prompt files are generated from it: never edit them by hand. From stage 4 on,
`01_story/narration.json` is the source of the spoken words and `script.md` is the director's draft.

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

Some files look unused and are needed: `01_story/brief.md` (`check-cuts` reads its first paragraph), `.story-shorts/` (the spend and outcome logs, the claims of paid driver jobs, the cap's reservations and the `locks/` folder of lock files, all kept by the tools), `08_exports/` and
`qc/cuts/` (empty until stages 12 and 13) and the `_template` folders (copy one to start a character, prop, location,
style or voice). A test image or review render goes under `qc/`, never beside the work. `qc/flaws.json` holds the known flaws logged with `story-shorts flaw`, each with an optional fix type (`--fix`, or `--set-fix N TYPE` on one already logged; a typed fix also replaces the suggestion on that take's kept-reject line); when none is typed, the block shows the fix the take's flags suggest, marked `suggested` (a check-clip or check-group report stores it as `suggested_fix`, and an older report has it worked out on reading; it is advice, never a decision); each fix line also shows its estimated cost, and the cost of each other paid fix after `also`, worked out for free from the clip's length and resolution with the same functions the paid commands quote with (no network; `--dry-run` is the quote); `cut`, `export` and `status` print them for the takes in the cut (a logged flaw is printed only when its shot and take are the clip the cut uses). A paid result that a re-run replaces is never lost: `story-shorts refs --force` and
`frames --force` move the image they replace to `_old/` in its folder, `narrate` does the same for a re-recorded line (`07_edit/vo/_old/`) and for a repeated audition, and a paid review report moves to `_old/` beside it. `story-shorts restore <file>` puts the newest earlier version back for free (`--take <stamp>` picks another; for an approvable file such as a frame or a clay it then says whether the approval holds again or what to run, and never approves for you); `narrate --restore <id>` does it for a narration line, whose words takes.json records. Video takes are never overwritten: take numbers count up. A paid video that is not a take stays in `_raw/` or `_groups/`, and `restore` does not take it: `story-shorts status` lists it. Every record file (`takes.json`, `flaws.json`, `frames.json`, `clay.json`, the Takes and Runs tables) is written under a lock kept in `.story-shorts/locks/`, so agents may run in parallel and no run loses another run's entry. Each paid run holds its take or run number until the video is on disk, so none writes over another's. A paid `shot` or `edit` also holds its shot (a group: every one of its shots) until it ends, so a second paid command on that shot is refused with nothing sent, while other shots run in parallel. A command that waits too long says `could not lock <file> for 60 s`; it means another story-shorts command is stuck.

## What it costs

Nothing paid runs without your yes. Every paid command (`refs`, `frames`, `shot`, `edit`, `narrate`, `music`,
`check-clip`, `check-cuts --listen`, `check-cuts --blind`, `doctor --live`) takes `--dry-run`: it prints the planned calls and "Estimate (not a quote)" and spends
nothing. The director shows you that estimate and runs the real command only after you agree. Prices come from
`story-shorts.toml`; spend is logged in `.story-shorts/spend.jsonl`. `story-shorts` makes Omni video at 360p or 720p, so test shots at 360p
and make the keeper at 720p. A `driver` shot is edited by the `[models] driver` model (HappyWan or HappyWan Prime) whatever
`video` is, and is billed for each second of its driver video at the model's edit price below. After two rejected paid
results on a shot, the next paid call on it is refused until the cause is written down (`story-shorts take cause`).
With `video = "alibaba/happywan"` (or `alibaba/happywan-prime`) under `[models]`, clips run <!-- models:begin clip-length alibaba/happywan -->2 to 45 s<!-- models:end clip-length alibaba/happywan -->, tests are at 480p and keepers at 720p, and the key is `OPENROUTER_API_KEY` in `.env`; Blender shots still restyle on Omni. Video on OpenRouter is not eligible for Zero Data Retention. A failed job that OpenRouter still charged is not in the spend log; check openrouter.ai/activity. Blender work, clay renders and cuts are free, and so is `check-cuts --added-to` (it lists the sounds an effects mix adds to the file it was mixed onto; not one quieter than -36 dBFS below 4 kHz).

Every model story-shorts has a record for, with its limits and estimated prices (a model with no record is read as Omni, and `story-shorts doctor` says so):

<!-- models:begin video-models-table -->
| Video model | Backend | Roles | Clip length | With a start and an end frame | Images in a call | Resolutions | Generation, per second | Edit, per second |
|---|---|---|---|---|---|---|---|---|
| `gemini-omni-1.2-flash` | gemini-omni | frames, restyle | 3 to 15 s | 3 to 10 s | 6 | 360p tests, 720p keepers | US$0.023 at 360p, US$0.07 at 720p | US$0.036 at 360p, US$0.11 at 720p |
| `alibaba/happywan` | openrouter-video | driver, frames | 2 to 45 s | 2 to 45 s | 50 | 480p tests, 720p keepers | US$0.05 at 480p, US$0.10 at 720p | US$0.10 at 480p, US$0.20 at 720p |
| `alibaba/happywan-prime` | openrouter-video | driver, frames | 2 to 45 s | 2 to 45 s | 50 | 480p tests, 720p keepers | US$0.068 at 480p, US$0.14 at 720p | US$0.1088 at 480p, US$0.224 at 720p |
<!-- models:end video-models-table -->

<!-- models:begin image-models-table -->
| Image model | Backend | Reference images | Aspects | US$ per image, by size | Pixel sizes the backend returns |
|---|---|---|---|---|---|
| `gemini-nano-banana-3` | gemini-images | 14 | 1:1, 2:3, 3:2, 3:4, 4:3, 4:5, 5:4, 9:16, 16:9, 21:9 | 1K US$0.0532, 2K US$0.07, 4K US$0.1326, 8K US$0.3598 | 2K 9:16 1530x2720 (unverified) |
| `gemini-nano-banana-2.1` | gemini-images | not known | not known | the flat [prices] image | 2K 9:16 1536x2752, 2K 16:9 2752x1536, 2K 1:1 2048x2048 (measured on 228 images) |
<!-- models:end image-models-table -->

`story-shorts music` asks Google's Lyria (`[models] music`) for an instrumental bed for the export, <!-- models:begin music-price -->US$0.10 a track<!-- models:end music-price --> whatever its length, on the Gemini key (there is no free tier). You may bring your own track instead.

To cap the whole film, set `cap_usd = 25.00` under `[budget]` in `story-shorts.toml` (remove the `#` in front of the example, or add the table if your file has none). Each paid call is then refused
before it is made when it would take the spend past the cap, counting calls that are still running, and `--dry-run`
says whether the run fits. With no cap set, nothing changes. Flow credits (the `gflow` backend) are not counted. The cap counts every call the plugin knows it paid for; an image reply that held no image, or narration audio that the voice backend could not write, was paid for but is not in the spend log. An image that came back but could not be read or saved is in the log ("billed, image not saved").

## Free checks and fixes

The crew runs these for you. All are free and run on your machine, except the narration draft.

| Command | What it does |
|---|---|
| `story-shorts driver <shot>` | renders a `driver` shot's video from its blocking (`--init-library` once per film starts the library of textured sets and props) |
| `story-shorts check-motion <shot>` | finds physics and staging faults in the blocking, such as a hovering prop or a door through furniture; it needs that library |
| `story-shorts animatic` | cuts the film from drivers, clays, frames or labelled cards, for `story-shorts approve animatic` |
| `story-shorts delete-requests` | deletes the requests Google still keeps for takes that are on disk (see What leaves your machine) |
| `story-shorts take` | records each paid result as kept or rejected, and adds a clip made elsewhere as a take |
| `story-shorts check-faces <image or clip>` | likeness of real people against their `source/` photos, and looks into the lens |
| `story-shorts check-props` | a sheet of every key prop in every shot beside its reference, with its size |
| `story-shorts fix-frame` | repaints a masked part of a still with your ComfyUI; an applied fix is kept by later `refs` and `frames` runs |
| `story-shorts patch <take>` | covers part of a still-camera take with a clean plate; the result is a new take |
| `story-shorts sfx "<what is heard>" --seconds N` | makes sound effects with your ComfyUI, for a shot's `edit.sfx`; a sound file of your own is laid the same way |
| `story-shorts narrate --draft` | paid, one review call: alternative versions of the whole narration to pick lines from; `narration.json` is not changed |

`cut` also applies free edits written in a shot's `edit` in `shots.json` (take part of another take, drop a range,
reverse, change speed, hold, dissolve, match the light, lay a sound from a take or a file), and never changes a take. Try these before a
paid retake. A clay or driver render that was cut off keeps its finished drawings while its inputs are unchanged: run the command
again.

## What leaves your machine

A paid command sends its prompt and the pictures and clips it attaches to the model's provider: Google, or OpenRouter
and the model's maker for HappyWan. Photos of real people that a call attaches go with it. story-shorts cannot delete
what OpenRouter or a model's maker keeps.

Omni video goes through Google's Interactions API, which keeps each request, pictures and clips included, for 55 days
on the paid tier (1 day on the free tier) unless it is deleted or your project keeps them for less
([Google's data retention](https://aistudio.google.com/docs/interactions-overview#data-storage-retention), read
2026-12-25). story-shorts deletes the request once its video is on disk and reads from start to end, and the spend is
logged. The file in `06_generations/` is then the only copy. It keeps a request whose video it has not saved whole (a
download that broke off, or no ffmpeg to check it with), so `shot --recover` can fetch it, and a delete that fails says
nothing and leaves the request at Google.

- **To keep the requests,** set `keep_requests = true` under `[privacy]` in `story-shorts.toml`.
- **For requests already stored** (a film made before this, a film that kept them, a delete that failed),
  `story-shorts delete-requests --dry-run`, then without `--dry-run`, deletes those whose video is on disk and whole
  (it needs ffmpeg), and says which it leaves and why. It is free. It asks Google for each one first, so a request it
  calls gone was deleted, has expired or belongs to another key. It knows only the ids the film's own records hold,
  because Google gives no list of them; in AI Studio you can delete an interaction by hand.

- **A `driver` take:** the driver video, the shot's reference images (as smaller JPEGs) and the prompt go to
  OpenRouter and HappyWan's maker. They fetch the video from a public address: with `--tunnel`, a temporary Cloudflare
  quick tunnel from your machine (one random path that serves only that video; anyone with the address can fetch it
  until the command ends), or with `--source-url`, your own host, until you take the file down. It is sent only after
  you confirm it shows no real face and no private text (`story-shorts approve <shot>:driver --face-free`). Afterwards
  `check-clip` sends stills of the take, with character, prop and look pictures, to the review model (`--no-check`
  leaves that out).
- **`narrate --draft`:** the brief, the script, the narration lines and each shot's action go to the review model.
- **`music`:** only the mood (the brief's `Music / sound mood` line, or `--mood`) and the length, in a fixed sentence, go to
  Google; nothing else of the film. The request asks Google not to store it; Google still logs paid requests for a
  limited time to detect policy violations.
- **`check-clip` of an edited take:** stills of the source and of the edit go to the review model.
- **ComfyUI:** frames, and the words of a sound effect, go to the address in `[local] comfy_url`, by default your own
  machine.
- **`check-faces --setup`** downloads three model files, two from GitHub and the iris model from Google's MediaPipe
  storage, and sends nothing about your film.

## Optional: live Blender connection

The plugin works through headless Blender and needs nothing more. If you also want Claude to see and drive a Blender
window you have open, install the official Blender Lab MCP extension in Blender, start its server, and add its
client to Claude Code:

```
claude mcp add blender -- uvx --from "git+https://projects.blender.org/lab/blender_mcp.git#subdirectory=mcp" blender-mcp
```

On Windows, git needs `git config --global core.longpaths true` first, or the clone can fail on long paths.
The plugin does not ship this connection.

## Updating a film made with an earlier version

The film keeps working, with these differences.

Made before 0.20:

- Google's copy of each Omni request is now deleted once its video is saved whole, so the file in `06_generations/` is
  the only copy: back it up. `keep_requests = true` under `[privacy]` in `story-shorts.toml` keeps them. For requests
  already stored, run `story-shorts delete-requests --dry-run`, then without `--dry-run` (free).
- `story-shorts migrate` adds the lines the film's `.gitignore` lacks (`--dry-run` shows them): real people's `source/`
  photos and the `qc/` folders that can show a person now stay out of git. A file git already tracks stays tracked:
  `story-shorts doctor` names those, with the command that takes them out. On a film already on the 0.3 folder names it
  changes only `.gitignore`: it rewrites the film's text files only when it renames a folder.
- `take keep` refuses a take whose row records high `check-clip` flags when the report is missing and they are not all
  answered, as in a clone, which no longer gets `qc/clips/`.
- An edit that was lost before the update has no record, so `shot --recover` saves it the old way: not trimmed back, and
  on a Blender shot noted as a clay restyle. On a driver shot it goes to the driver's own recovery, which cannot
  fetch it.
- A second paid `shot` or `edit` of a shot that is still being paid for is refused at once. Different shots still run
  in parallel.
- `refs` and `frames` keep a local job's picture (`compose`, `lineup`, `floorplan`, `crop`) that holds a `fix-frame
  apply`, where they built it again and lost the fix. `--only <id> --force` rebuilds it. A fix that an earlier run undid
  is still in `qc/frames/fix/`: apply it again.
- `fix-frame` refuses a 16-bit or animated PNG, or one with a transparent colour. An earlier version may have replaced a
  16-bit frame with an 8-bit one: the original is in `_old/`.
- A take that is not at a constant 24 fps is cut at the seconds its `head`, `trim` and `edit` give, so cutting such a
  film again changes those shots. The take no longer needs converting first.
- A take whose sound ended more than 0.1 s before the cut is followed by silence, not by a stretch of its earlier sound.
- `export --music` may ask you to run `cut` again first, and `--music-db N` sets the music's level yourself.
- Run `story-shorts check-faces --setup` again for the iris model, now fetched at a fixed version. One you added by hand
  is used only if it is that same file.

Made before 0.19, also:

- `export` now levels the sound to -14 LUFS with a true-peak limiter, so the same cut usually exports louder than
  before. For the old file, run `story-shorts export --loudness off`: the sound keeps its own level, and music is only
  turned down when it would clip. A `--music` track far shorter than the film repeats with a crossfade either way, and in
  a film with no narration and silent takes it is no longer lowered 18 dB (10 dB under laid effects), at any
  `--loudness`. Earlier
  exports stay in `08_exports/`.
- Sound effects mixed onto an export by hand now go in the cut, or they come out much quieter against the film than
  they were. Give each an `edit.sfx` entry in `shots.json`: the sound as `file`, the same dB as `gain_db` (the cut is at
  the level the old export had; 3 dB less for a mono file, which the old mix laid 3 dB lower) and, as `at_s`, the time you laid it at less the shot's `start` in the cut's `.edl.json`.
  Then `cut` and `export`. To keep a hand mix at its old levels instead, export with `--loudness off` and mix onto that.

Made before 0.18, also:

- A negative in an Omni shot's prompt, or an Omni prompt over 1,000 words, now stops it: `prompts` exits 1 and a paid
  `shot` refuses. Reword it, or pass `--allow-prompt-warnings` to send it as it is.
- A paid `shot`, or a `frames` job, that names a prop with a locked description and a `hero.png` but sends no picture of
  it is refused. Attach the prop, or pass `--allow-missing-refs`.
- A paid `shot` warns until you approve an animatic, and `prompts` warns of a shot with characters and no `eyeline`.
- `cut` and `export` convert colour exactly and tag the file bt709, so its brightness matches the takes (before, it
  came out a little darker). A take with no colour tags is read as bt709.
- `check-cuts` flags an unplanned light step inside a scene from 4 L* (medium) and 8 (high), where it flagged from 12,
  and `export` warns of one from 8. The limits are provisional, from one film: `[checks]` in `story-shorts.toml`
  sets them, and `"tone"` in a shot's `edit` closes a step for free.
- Captions follow the speech and pauses of each narration recording, where they were spread over the whole file by
  character count, so a new export moves them.
- A clay rendered again needs your approval once more, even when nothing in it changed. On a shot with `clay_checks`,
  a head that faces the lens for a second now stops that approval, unless the shot's `to_camera` names the character.
- `init` never rewrites a `.gitignore`, so add these lines to the film's: `.story-shorts/claims/`,
  `.story-shorts/held_takes/` and `.story-shorts/locks/`.

## Other options

- `backend = "gflow"` in `story-shorts.toml` drives Google Flow through the third-party `gflow` tool instead of the
  API. It is unofficial and not tested in CI; most people should stay on the default `api`.
- Films made with story-shorts 0.1 can be moved to the new stage table; the director skill has the steps.
- Films made with story-shorts 0.2 can be moved to the 0.3 folder names with `story-shorts migrate` (`--dry-run`
  shows what it would do first); the director skill has the steps. On a film of any version it also adds the
  `.gitignore` lines the film lacks, at the end of the file, and changes nothing else when there is no folder to rename.

## Contributing

A figure about a model (a price, a clip length, a size) is typed once, in its record in `plugins/story-shorts/src/story_shorts/model_table.py`. The docs show it between `<!-- models:begin ... -->` markers: after changing a record, run `uv run --project plugins/story-shorts python -m story_shorts.model_docs --write` to rewrite them. A test fails when a block differs from the table.

Run the tests from the repository root (no paid API is called; tests that need ffmpeg or Blender skip without them):

```
uv run --project plugins/story-shorts pytest -q
```

Check the plugin and the marketplace with `claude plugin validate plugins/story-shorts` and
`claude plugin validate .`.

The plugin's files must contain no one's personal content: a test denies a list of words and covers everything
under `plugins/story-shorts/`, plus this README. Put your own words (names, details of your films) one per line in
`tests/personal-words.txt`; git ignores that file, so the list stays on your machine.

## Credits

The vendored Blender skills (MIT, scenario-labs and EL4CTEO), the adapted storycraft skill (MIT, Matthew Blode) and the hook
wrapper (MIT, from the superpowers plugin) are credited with their licences in
[plugins/story-shorts/CREDITS.md](plugins/story-shorts/CREDITS.md). The composition skill's sources (timtsung,
iart-ai) and the transitions skill's (calesthio) are credited in
[skills/composition/CREDITS.md](plugins/story-shorts/skills/composition/CREDITS.md) and
[skills/transitions/CREDITS.md](plugins/story-shorts/skills/transitions/CREDITS.md).
