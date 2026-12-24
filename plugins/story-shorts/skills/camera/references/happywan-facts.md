# HappyWan

What HappyWan can do through OpenRouter, what story-shorts offers of it, and what to plan around. Values come from OpenRouter's model catalog and API reference, read 2026-12-09, and, where named, from Alibaba's own API reference, read 2026-12-25 and untried here; prices and limits change, so check the pages before quoting a number. What to write in a prompt, item by item, is in [happywan-prompting.md](happywan-prompting.md). Omni's facts are in [google-flow-omni.md](google-flow-omni.md).

## Contents

- [Facts](#facts)
- [Frames and references](#frames-and-references)
- [Grouped takes](#grouped-takes)
- [Edit and extend](#edit-and-extend)
- [Not documented](#not-documented)

## Facts

| Item | Value | Source |
|---|---|---|
| Model | `"alibaba/happywan"`, and `"alibaba/happywan-prime"` (the fast one, same abilities), set as `[models] video` in `story-shorts.toml`. One provider, Alibaba Cloud Int. Not eligible for zero data retention; not in EU in-region routing. The blender route keeps running on Omni; a `driver` shot's edit runs on HappyWan | catalog, model page |
| Clip length | <!-- models:begin clip-length alibaba/happywan -->2 to 45 s<!-- models:end clip-length alibaba/happywan -->, whole seconds, 24 fps | catalog, model page |
| Resolution | 480p tests and 720p keepers are offered. 1080p, and 4K on Prime (US$0.51 per output second and US$0.31 per input second, read 2026-12-25), exist on OpenRouter and are not offered, because the cut is made at 720p. There is no 360p | catalog |
| Aspect ratios | 16:9, 4:3, 1:1, 3:4, 9:16, 21:9. A generation sends `aspect_ratio`, never `size`; an edit sends neither. OpenRouter does not promise the returned shape, so check it | catalog, API reference |
| Tasks | generate, edit, extend. Frame roles: `first_frame` and `last_frame` | catalog |
| Inputs | text, image, video, audio. An image goes as an https URL or a base64 data URL. A video or audio file must be a public https URL on HappyWan; private and localhost URLs are refused | API reference |
| Reference limits | up to <!-- models:begin max-images alibaba/happywan -->50<!-- models:end max-images alibaba/happywan --> images, 10 videos and 10 audio clips (the model page). OpenRouter documents no counts or file limits; Alibaba states the same counts and at most 30 MB an image (240 to 8000 px a side), 200 MB a video and 15 MB an audio file. story-shorts offers images only, up to <!-- models:begin max-images alibaba/happywan -->50<!-- models:end max-images alibaba/happywan -->, and refuses a set (location) reference until one live test shows it holds | model page, Alibaba API reference |
| Frames and references | `frame_images` takes precedence over `input_references`, so references are probably dropped. A `frames` shot sends its frames or its references, never both; frames win | API guide |
| Prompt length | 25,000 characters by Alibaba, the model's maker, which cuts off the rest; OpenRouter documents no limit | Alibaba API reference, API reference |
| Audio | `generate_audio` is true in the catalog and can default to false elsewhere, so story-shorts always sends it, on unless the shot is muted in `shots.json` (then off) | catalog, API guide |
| Seed | supported, not guaranteed to repeat | catalog |
| Price | per second of output, by resolution. Standard: <!-- models:begin price-list alibaba/happywan -->0.05 (480p), 0.10 (720p)<!-- models:end price-list alibaba/happywan -->, 0.20 (1080p) US dollars. Prime: <!-- models:begin price-list alibaba/happywan-prime -->0.068 (480p), 0.14 (720p)<!-- models:end price-list alibaba/happywan-prime -->, 0.28 (1080p). Input video is billed too, on edit and extend: standard 0.05, 0.10, 0.20; Prime 0.0408, 0.084, 0.168 per second. <!-- models:begin max-clip-cost -->a 45 s clip at 720p costs US$4.50 on HappyWan and US$6.30 on HappyWan Prime<!-- models:end max-clip-cost -->. Extend also bills the last 15 s of its source (Martini only) | catalog, Martini |
| Time | p50 about 255 s on OpenRouter's page. A 45 s take on Prime took 10 to 12 minutes and standard took longer (varg). An edit of a driver video waited about 10 minutes at the median, 6 to 17 (31 takes of one film, provisional). Poll every 10 to 30 s | model page, varg, one film |
| Submit and poll | `POST /api/v1/videos` answers 202 with an `id` and an absolute `polling_url`; use it as returned. `GET /api/v1/videos/{id}` reports pending, in_progress, completed, failed, cancelled or expired. `GET /api/v1/videos/{id}/content?index=0` gives the mp4; it answers 404 before completed, and the stored copy ends at `expires_at` (later 410). `usage.cost` can be null | API reference |
| Billing | a failed job is usually not billed, but a job blocked in moderation can still be. A 503 on submit may have started a job, so never resubmit blindly. A hold is placed at submit, so a 402 can come with enough balance when a reference video is sent | API reference |
| Auth | `OPENROUTER_API_KEY` as a Bearer header, the same on submit, poll and download | API reference |

## Frames and references

Read 2026-12-09. A `frames` shot gives HappyWan its frames or its references. When both are sent, OpenRouter treats the request as image to video and the references are probably dropped. The camera chooses one per shot: frames when the shot must start and end on set pictures, references when the characters matter more than the first picture. The first-frame input may also set the clip's shape (Morphic), so the shape check stays. The matching anti-pattern row is in [happywan-prompting.md](happywan-prompting.md#anti-patterns).

## Grouped takes

Several shots can be one call when a model's record says it can cut within a take. The record lives in `model_table.py`; behaviour comes from it, never from a model's name. The group prompt's form and the live test's steps are not model facts: they are in [grouped-takes.md](grouped-takes.md) and [grouped-takes-test.md](grouped-takes-test.md). The test sets every value below marked provisional.

| Field | Value | Where |
|---|---|---|
| `cuts_in_take` | true for both HappyWan models, false for Omni | `model_table.py` |
| `group_max_shots` | 4, provisional (`PROVISIONAL_GROUP_SHOTS`): more shots warn | `model_table.py` |
| `group_min_shot_s` | 3, provisional (`PROVISIONAL_GROUP_MIN_SHOT_S`): a shorter shot warns | `model_table.py` |
| `group_max_s` | 0 until the live test sets it: a longer group warns | `model_table.py` |
| `cut_tol_s` | 0.5 s, provisional: a cut this far off its plan is reported | `model_table.py` |
| `cut_search_s` | 1 s, provisional: the split looks this far either side of a planned cut | `model_table.py` |
| the cut finder | `PROVISIONAL_CUT_MIN_STEP` (8.0 grey levels) and `PROVISIONAL_CUT_RATIO` (3.0): the smallest frame change that counts as a cut, and its ratio to the change around it | `group_take.py` |
| light and colour jump at a cut | `[checks] light_step_medium` and `light_step_high`, and `look_light.PROVISIONAL_LOOK_CHROMA`; these belong to the look and light checks, and their calibration owns the numbers | `story-shorts.toml`, `look_light.py` |
| longest group | the record's `max_s` (<!-- models:begin max-length alibaba/happywan -->45 s<!-- models:end max-length alibaba/happywan -->); with a start and an end frame, `max_two_frames_s` | `model_table.py` |

- **Price.** The price is per second of output, so one call and several calls of the same seconds cost the same.
- **Retake.** A retake is where they differ. A bad shot inside a group costs the whole call to redo the group: <!-- models:begin max-clip-cost -->a 45 s clip at 720p costs US$4.50 on HappyWan and US$6.30 on HappyWan Prime<!-- models:end max-clip-cost -->. Alone it costs only its own seconds.
- **Time.** A 45 s take took 10 to 12 minutes in the first reports. Start it in the background.
- **Seed.** A retake is a new draw: the catalog lists a seed, but it is not guaranteed to repeat.
- **Inputs.** A group sends frames or references, never both. A start frame fixes only the first shot, and an end frame only the last. The shots between rest on the references and the words.

## Edit and extend

Read 2026-12-09; the edit rows measured on one film since. OpenRouter documents both: `task` set to edit or extend, with the source as one `video_url`, or the `previous_job_id` of a completed job. story-shorts sends the edit for one thing, a `driver` shot (`story-shorts shot`): its approved textured render is the `video_url`, and the shot's references go as base64 data URLs. It sends no extend, a clay restyle on HappyWan is unproven, so a blender-route shot keeps running on Omni, and `story-shorts edit` of a take runs on Omni too.

| Item | Edit of a driver video |
|---|---|
| Request | `model`, `task` edit, `prompt`, `resolution`, `generate_audio`, `input_references` (the video first, then the images). No `duration`, `aspect_ratio` or `size`: each answers HTTP 400 |
| Source video | a public https URL (a data URL answers HTTP 400), <!-- models:begin clip-length alibaba/happywan -->2 to 45 s<!-- models:end clip-length alibaba/happywan -->. It must stay up until the job is over. `--tunnel` serves it from this machine through a Cloudflare quick tunnel (needs cloudflared, no account; one random path, closed when the command ends); `--source-url` names a copy the user hosts. Free file hosts answer with web pages or keep copies, so they are not used |
| Result | follows the source's shape and length, about 3 frames (0.125 s) short of it |
| Price | per second of source video, input and output together: <!-- models:begin edit-price alibaba/happywan -->US$0.10 per second at 480p and US$0.20 at 720p<!-- models:end edit-price alibaba/happywan -->; Prime <!-- models:begin edit-price alibaba/happywan-prime -->US$0.1088 per second at 480p and US$0.224 at 720p<!-- models:end edit-price alibaba/happywan-prime --> |
| Before the call | the driver is approved, unchanged since, and marked face-free by the user; the command prints what leaves the machine |
| A stopped run | the job goes on and is billed. `story-shorts shot <id> --recover --res <480p or 720p>` fetches it by the record in `.story-shorts/claims/`, with no new charge; the same record refuses a second submit |

Which jobs this edit fits, what it tends to get wrong and how to write its prompt are in [video-edit-routes.md](video-edit-routes.md).

Extend adds <!-- models:begin clip-length alibaba/happywan -->2 to 45 s<!-- models:end clip-length alibaba/happywan --> and returns only the new part. `reference_task_type` is a passthrough field on OpenRouter; Alibaba's values are `auto` (the default), `reference`, `edit` (with `ratio` adaptive and `duration` -1) and `extend`.

## Not documented

Read 2026-12-09. OpenRouter gives no answer on these (the file limits, the longest prompt and the `reference_task_type` values are Alibaba's, above):

- whether the returned shape matches `aspect_ratio`
- the provider slug `reference_task_type` is passed under
- whether `extend` and `previous_job_id` work for HappyWan
- video-specific rate limits

Every measured prompting result comes from other providers (fal, Martini's own, Runware), so none of it is proven on OpenRouter's endpoint.

Sources: [OpenRouter video guide](https://openrouter.ai/docs/guides/overview/multimodal/video-generation) · [OpenRouter videos API reference](https://openrouter.ai/docs/api_reference/videos) · [OpenRouter video model catalog](https://openrouter.ai/api/v1/videos/models) · [HappyWan model page](https://openrouter.ai/alibaba/happywan) · [Martini](https://www.martini.film/models/happy-wan/prompting-guide) · [varg](https://github.com/vargHQ/awesome-happywan-prompts) · [Morphic](https://morphic.com/resources/how-to/happy-wan-guide) · [Runware](https://runware.ai/docs/models/alibaba-happywan/guides/prompting) · [Alibaba API reference](https://www.alibabacloud.com/help/en/model-studio/happywan-video-generation-api-reference)
