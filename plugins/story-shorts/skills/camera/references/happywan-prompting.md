# HappyWan prompting

How to write a HappyWan prompt, item by item, and what story-shorts does about each. It applies to `frames` shots when `[models] video` in `story-shorts.toml` is `"alibaba/happywan"` or `"alibaba/happywan-prime"`; a `blender` shot on such a film restyles on Omni and keeps [omni-prompting.md](omni-prompting.md). A `driver` shot's prompt goes to HappyWan's video edit on any film and follows the skeleton in [video-edit-routes.md](video-edit-routes.md#prompt-skeleton-for-a-driver-shot). Omni's rules (the eight fields, positive wording, no tags, [omni-prompting.md](omni-prompting.md)) do not carry over wholesale; HappyWan's limits and API are in [happywan-facts.md](happywan-facts.md). None of this has been tried on our clay or frames yet, so treat every row as a starting point.

## Contents

- [Sources](#sources)
- [How to read the marks](#how-to-read-the-marks)
- [The items](#the-items)
- [Anti-patterns](#anti-patterns)
- [Where the sources disagree](#where-the-sources-disagree)
- [What to test first](#what-to-test-first)
- [What stays the same as Omni](#what-stays-the-same-as-omni)

## Sources

Read 2026-12-09:

- [Martini prompting guide](https://www.martini.film/models/happy-wan/prompting-guide), called Martini below.
- [varg awesome-happywan-prompts](https://github.com/vargHQ/awesome-happywan-prompts), called varg.
- [Morphic guide](https://morphic.com/resources/how-to/happy-wan-guide), called Morphic.
- [eachlabs guide](https://www.eachlabs.ai/blog/happywan-prompting-guide), called eachlabs.
- [Runware prompting guide](https://runware.ai/docs/models/alibaba-happywan/guides/prompting), called Runware.
- [Alibaba Model Studio text-to-video prompt page](https://www.alibabacloud.com/help/en/model-studio/text-to-video-prompt), called the Alibaba page. It was last updated Oct 11, 2026 and covers Wan 2.x to 3.0, not HappyWan.
- [OpenRouter video guide](https://openrouter.ai/docs/guides/overview/multimodal/video-generation) and [API reference](https://openrouter.ai/docs/api_reference/videos), called OpenRouter.

Read 2026-12-10, for grouped takes:

- [ComfyUI wiki](https://comfyui-wiki.com/en/news/2026-12-08-happywan), called ComfyUI wiki, and [Runware multi-shot sequences](https://runware.ai/docs/models/alibaba-happywan/guides/multi-shot-sequences), also called Runware: timed segments for each shot in one request.
- [kie.ai](https://kie.ai/blog/what-is-happywan), called kie.ai: identity drift in the last 10 s with many references.
- [DEV post on faces changing mid-video](https://dev.to/lyric_li_3ece3678d9e199cb/why-happywan-ai-changes-faces-mid-video-and-how-to-fix-identity-drift-2c57), called DEV: drift after a cut or a sharp light change.
- [XiaoHu.AI](https://xiaohu.ai/en/article/happy-wan/), called XiaoHu.AI: positions across cuts not stable.
- [ImagineArt](https://www.imagine.art/insights/what-is-happywan), called ImagineArt: no seed setting.
- [Medium, 45 seconds in one pass](https://medium.com/@subhamkumar754489/alibaba-made-a-45-second-ai-video-in-one-pass-thats-not-the-hard-part-6cddc7d28bbe), called Medium: no independent test of consistency across 45 s.
- [invideo](https://invideo.io/faq/is-it-better-to-generate-ai-video-in-short-chunks-or/), called invideo: consistency drops past 3 to 4 shots.

All of these describe; none measured.

Read 2026-12-25:

- [Alibaba's HappyWan prompt guide](https://www.alibabacloud.com/help/en/model-studio/happywan-video-generation-prompt-guide), last updated 2026-12-11, called Alibaba HappyWan guide: the model maker's own page.
- [scenario-happywan-films](https://github.com/scenario-labs/skills/tree/208936255772598e9e64f83a5f6873ea882c474f/skills/scenario-happywan-films), called Scenario: a few films on Scenario's service, one run each, judged at one frame a second.

Martini and varg measured. Martini ran 41 takes, mostly 2 per version, and calls them "what we saw, not guarantees"; varg re-ran its prompts once. Morphic, eachlabs and Runware describe without measuring. The Alibaba page predates HappyWan; the Alibaba HappyWan guide describes without measuring. A row that rests on eachlabs alone is second-hand. All measured results come from providers other than OpenRouter's (fal, Martini's own, Runware, Scenario), so every row is a starting point.

## How to read the marks

Each row of the two tables carries one mark and a Source column naming its sources:

- `measured`: a source ran takes and counted. The row names the count.
- `described`: a source says it without measuring, or two or more sources agree.
- `second-hand`: only eachlabs (quoting Alibaba), or only one vendor page.
- `sources disagree`: the row quotes both sides, then says what we do.
- `untested on our route`: nobody covers a clay or frame input from our pipeline. The film's first test take checks it.

## The items

| Item | Sources say | Source | Mark | What we do |
|---|---|---|---|---|
| Structure: short clip | Formula: references, subject, scene, action. Plain sentences in a crew's order: format and setting, subject, action and props, dialogue, camera and light, audio. | eachlabs, Morphic, Runware | **described** | Write one short paragraph that names each layer. No adjective piles. |
| Structure: long clip | Overview, reference map (what each supplies, what to ignore), overall setup (place, wardrobe, light, music, bans), then the shots: the maker's order, and eachlabs'. Martini's own: tone, cast, timed beats, references line, exclude line. Neither was run against the other. | Alibaba HappyWan guide, eachlabs, Martini | **sources disagree** | Use Martini's order. |
| Structure: form | Prose, a labelled brief and compact tags were all delivered line by line and in cut order. Only time ranges steered the seconds. 41 takes. | Martini | **measured** | Keep our eight labelled lines, which are a labelled brief, and put the times in. |
| Binding references: number | Name each reference by number and say what it supplies, in upload order. Images and videos are numbered separately. | Martini, Morphic, varg, Alibaba page | **measured** | Open with a mapping sentence: "Image 1 is Mira ...". |
| Binding references: name form | "Image 1" (Alibaba page, and Alibaba's HappyWan API reference), "@Image1" (Alibaba HappyWan guide, Martini, eachlabs), "@Image 1" (varg), "image 1" (Morphic). Those that were tried worked, each in its own test; none was run head to head. | Alibaba page, Alibaba HappyWan guide, Martini, eachlabs, varg, Morphic | **sources disagree** | Use "Image 1", with no @ (our plain-words rule). The first take decides; record the result in the film (see What to test first). |
| Binding references: fence | Say what each reference supplies and what to ignore: "character appearance only; ignore its grey background and panels". | varg, eachlabs | **described** | Give each reference one fence. It is the positive twin of Omni's "Do not copy their backgrounds" line. |
| Binding references: what a kind carries | Images carry subjects, scenes, outfits, props, poses, composition and style. Videos carry actions, expressions, blocking, camera, cuts, rhythm and sound. Audio carries voice, dialogue, effects and music. | Alibaba HappyWan guide, eachlabs | **described** | Never describe in words what the asset already shows. |
| Binding references: one per | One reference per person and per location. A 3-view sheet per character, matched across cuts (few takes). Make the reference look the way the scene should, since the wall took their shape. 40 object references held in one 45 s take, listed in camera order, odd details left out. | Martini, varg | **measured** | Our character sheet is that sheet. Draw references in the film's style. Use object montages only for prop shots. |
| Binding references: text against | On editing: "Stay true to the image; don't describe anything that contradicts it", and the same for the source video. OpenRouter gives no guidance. | Alibaba HappyWan guide, OpenRouter (no guidance) | **described** | Say what the image shows, or say what to change. |
| Single take | "One continuous take, no cuts". Write the camera as a path from start to end, not as cuts. A long take with one beat reads slow; use three beats. | varg, Morphic | **described** | Use path wording for one-shot clips. |
| Multi-shot: time ranges | "0-7s:" ranges. Cuts landed within about 0.5 s in 2 takes each (6.9, 11.8, 16.5, 23.9, 36.9 for 7, 12, 17, 24, 37). Without times a flashback came 1.2 to 4.2 s early. The Alibaba page writes "Shot 1 [0-3 s]" and its examples leave gaps; the maker's HappyWan guide and eachlabs say no gaps (eachlabs: whole seconds). | Martini, Alibaba page, Alibaba HappyWan guide, eachlabs | **sources disagree** | Use Martini's form with no gaps. |
| Multi-shot: layout | A 45 s take: six beats (0-7, 7-12, 12-17, 17-24, 24-37, 37-45), one quoted line a beat, six shots, two places, five lines held. Each place is described once, where it first appears. Lines and cut times held; cast and props at that length did not in Scenario's films (Grouped take: drift). | Martini, Scenario | **measured** | Plan a take of 30 s or less (provisional, Scenario's films), and check every figure and prop to the end of a longer one. |
| Grouped take: when to group | Characters and props stay consistent across cuts in one call, and one call keeps the look, grade and light across its cuts. One practitioner says consistency drops past 3 to 4 shots in one call. | ComfyUI wiki, Runware, invideo | **second-hand** | Group consecutive `frames` shots of one scene when continuity across the cuts matters most, at most 4 shots to start with (provisional, set by the live test). Keep a hero beat, a hard effect or a likely retake alone. See [grouped-takes-test.md](grouped-takes-test.md). |
| Grouped take: what goes once and what goes in each range | Overview, reference map, overall setup, then each shot as a time range, restating who is in it. | Martini, Runware, eachlabs | **described** | Write the map, the setup and any field that reads the same in every shot once, at the top; write a field that differs, and each shot's camera and action, in that shot's range. `story-shorts prompts` builds it; the form is in [grouped-takes.md](grouped-takes.md). |
| Grouped take: drift | No figure missing or doubled in eight takes of 20 s or one of 30 s; both takes of 45 s lost track of things: openings vanished and came back, puppets changed places, copies of one character appeared (Scenario, a small sample). The rest are reports, none measured. Identity drifts in the last 10 s with many references (kie.ai). A face drifts after a cut or a sharp light change when the later shot does not restate the character (DEV). A character's position or facing does not always hold across a cut (XiaoHu.AI). There is no seed setting, so a retake is a new draw (ImagineArt). | Scenario, kie.ai, DEV, XiaoHu.AI, ImagineArt | **measured** | Name every character in every shot of a group. Check the last shot's identity as strictly as the first. The group check reads positions and screen direction across each cut. |
| Grouped take: one call against one by one | No test compares one 45 s call with the same shots made one by one. | Medium | **untested on our route** | The live test makes the same shots both ways and compares identity early and late, cut error, continuity across the cuts and cost with retakes. Until then every cap is provisional. |
| Camera: shot and move | One shot type plus one move per shot; name the start and end of a move. | Morphic, Runware | **described** | Our camera plan already says this. Our [camera word map](omni-prompting.md#the-camera-word-map) stays valid: "camera pushes in" and "static camera" appear in OpenRouter's examples. |
| Camera: lens | One lens per shot and a locked screen direction across cuts (35 mm to 85 mm, a "180 lock"), in one long example. An orbit limit (under 45 degrees) is in no source. | varg | **described** | Use lens words for multi-shot clips only. A take that needs an orbit gets a 480p test. |
| Camera: facing and travel | Facing is not read from the action: a one-eyed robot followed through six doors kept its eye to the camera and went through each one backwards (1 film); with the front named and the facing written in every beat, it held (1 take of 10 s). Alibaba: give each figure's position and facing, write a movement as start, path, end, new facing, and name the action that turns it. | Scenario, Alibaba HappyWan guide | **described** | In ACTION, say which way each figure faces and travels, in positive words, and what turns it: "Pip flies away from the camera toward the door, its eye on the door." |
| Dialogue: quote | Quote the line and name the speaker: 13 of 15 takes came out word for word. This is the opposite of our Omni rule (colon form, no quotes, because quoted words may be drawn on screen). | Martini, varg | **untested on our route** | Write `Mira says: "..."` on HappyWan. The first take checks that no subtitle appears. |
| Dialogue: unwritten | With no line written the model invents one (seen once). | Alibaba page, varg | **measured** | Write every line, or "No dialogue." |
| Dialogue: lip sync | The Alibaba page says it is not reliable (an older model). Martini checked the words, not the mouth shapes. | Alibaba page, Martini | **sources disagree** | Trust the words and treat the mouth as unmeasured. The reviewer's check stays. |
| Audio: effects | Ambience and effects as a source plus an action ("a soft thud of his boot"). eachlabs adds symbols (corner brackets, braces); plain quotes worked for Martini and varg. | varg, Morphic, eachlabs | **described** | Use plain words, no symbols. |
| Audio: stop | "No background music" stops a score; "No dialogue" stops lines. A voice reference is re-voiced and its timing is lost (6 takes). | Alibaba page, Martini, varg, eachlabs | **measured** | End the audio with music or "No music." Narration stays recorded and laid over the cut (stage 10), so send no voice reference. |
| Audio: default | OpenRouter's catalog lists `generate_audio` as true; Morphic's UI default is off. | OpenRouter, Morphic | **sources disagree** | The guide says what the prompt does; the backend sends audio on unless the shot is muted in `shots.json`, and every video is checked for a track when sound is wanted. |
| Negatives: one final line | A separate last line of plain sentences ("No other people in the training room. No audience. No extras.") emptied the room 4 of 4. 6 of 11 takes without it had an audience. 2 of the 4 emptied takes were worded positively ("every other chair is empty"), so positive wording also worked. | Martini | **measured** | Write positively first. Add one final exclusion line only for a failure already seen, each item naming a thing that went wrong. This differs from our Omni rule (negatives for sound only) until a take of ours shows otherwise. |
| Negatives: where | Clip-wide bans go in the overall setup (Alibaba's guide, eachlabs) and per-moment bans inside the shot, since a top "no cuts" contradicts a later cut (eachlabs). The guide's own examples: no subtitles, BGM, cuts, camera movement, slow motion, watermarks, logos, dialogue, narration or singing. | Alibaba HappyWan guide, Alibaba page, eachlabs | **described** | Keep the locked style's own negatives ("No text, no watermark, no logos.") as the base. |
| On-screen text | The Alibaba page says text "renders approximately" (an older model). OpenRouter's example "Sign stays readable" and Martini's and varg's slides came out fine. | Alibaba page, OpenRouter, Martini, varg | **sources disagree** | Keep ON-SCREEN TEXT as none; titles go in the edit. A take that must show words quotes them and gets a 480p test. |
| Draft cheap | Test at 5 s and 480p first, then run the keeper. | Martini, Morphic | **described** | Test at 480p and keep at 720p. This guide names the idea only. |
| Clay or frame input | A clay render as a video reference is documented: a coarse one gives action, camera and layout, a fine one can be re-rendered, and the prompt says which image each figure is (Alibaba's guide). One 35 s Scenario film followed its blockout shot for shot with no stand-in visible; its prompt listed each stand-in, said they never appear and that the video wins over the words. That is the reference task, not the edit. A frame input restyle: nothing found. | Alibaba HappyWan guide, Scenario, OpenRouter (no guidance) | **untested on our route** | story-shorts sends no clay to HappyWan: a blender-route shot runs on Omni (see Edit and extend in [happywan-facts.md](happywan-facts.md#edit-and-extend)). The first `frames` test take checks the frame input. |

## A group's prompt

The form of a group's prompt is the same on every model that can cut within a take, so it is in [grouped-takes.md](grouped-takes.md). This file keeps only what HappyWan's sources say about it: the rows above.

## Anti-patterns

| Pattern | What goes wrong | Fix | Source | Mark |
|---|---|---|---|---|
| References with no name | The model guesses which image is which. | Name every reference by number. | Morphic | **described** |
| A reference's background or framing | The set or the panels are copied into the shot. | Fence the reference: character only. | varg, eachlabs | **described** |
| Text against a reference | The words and the asset pull apart; the maker says to describe nothing that contradicts it. | Say what the image shows, or what to change. | Alibaba HappyWan guide | **described** |
| Frames sent with references | `frame_images` wins and the request becomes image to video, so the references are probably dropped. A first frame may also set the clip's own shape. | A `frames` shot sends frames or references, never both; keep the shape check. | OpenRouter, Morphic | **described** |
| Drift of characters or props | A name, a prop or a colour changes between shots. | Use the same name every time, lock the details, say what caused a change, anchor people to fixed objects, start each shot where the last ended. | Alibaba HappyWan guide, eachlabs | **described** |
| Crowded beats | Rushed motion and lost lines. | Allow about 2-3 words a second (our number, untested) and one speaker a beat. | Alibaba HappyWan guide, eachlabs | **described** |
| A long take with one beat | The clip reads slow. | Use three beats. | Morphic | **described** |
| "No cuts" at the top, a cut below | The two lines fight. | Keep clip-wide bans in the setup and write the cuts as times. | eachlabs | **second-hand** |
| Filler words ("8K", "hyper-realistic") | They fight stylized work. | Let the locked style paragraph carry the look. | Alibaba HappyWan guide, eachlabs | **described** |
| Real people by name | Rejected or inconsistent. | Write no full or public name; use the character's variable and bind it to its reference images. | Alibaba page | **described** |
| Sound off for dialogue | The lines are never spoken. | Send audio on; the backend always does. | Morphic | **described** |
| Long reference clips repeat frames | 24.6% and 24.9% of frames repeated in 2 of 3 reference-image clips, 0% for text only. | Re-run or interpolate. | varg | **measured** |
| Overacting | Faces and gestures go broad. | Say the exact gesture, with "slight" or "gradually". | eachlabs | **second-hand** |
| An unpinned shape | A prompt that gives none has come back 16:9. | Always send the aspect; keep the film's shape check. | Runware | **described** |

## Where the sources disagree

1. Cuts in a clip. The Alibaba page's older failure table says one clip is one shot, yet the same page documents a multi-shot formula, and Martini and varg measured cuts on HappyWan. We write cuts as timed ranges, and we now send a run of shots as one grouped take when the model's record says it can cut. Without times the drift was up to about 4 s early (19.7 s against 23.9 s), not the 3 s often quoted. How many shots one call holds is open: the live test decides the caps.
2. Lip sync. The Alibaba page says it is not reliable; Martini matched the words in 13 of 15 takes but never checked mouth shapes. We trust the words and leave the mouth to the reviewer.
3. Reference name form. Four spellings, each fine in its own test. We write "Image 1" and let the first take decide.
4. Audio default. OpenRouter's catalog says on; Morphic's UI says off. The backend sends audio on every time.
5. Time-range form and gaps. "Shot 1 [0-3 s]" with gaps (Alibaba page) against "0-7s:" with none (Martini, eachlabs). The maker's HappyWan guide writes "Shot 1 (0:00–0:10)" and says no gaps. We use Martini's form with no gaps, the only one measured on HappyWan.
6. Dialogue symbols. eachlabs credits Alibaba with corner brackets and braces; Martini and varg used plain quotes and it worked. We use plain quotes.
7. Prompt length. Alibaba's API reference states 25,000 characters and cuts off the rest; OpenRouter documents no limit; varg and Runware state the same 25,000 on their own APIs, and Runware says a short prompt with every layer named steers better. The check warns above 25,000; keep the prompt short because it steers better.
8. Exact on-screen text. The Alibaba page says "approximately"; examples from OpenRouter, Martini and varg read fine. We keep titles in the edit and test any shown words at 480p.

## What to test first

The film's first HappyWan take is a 480p test. Check each of these, then note each result in the take's row of `05_prompts/<shot>.md` and report it to the director, who logs a dated line under `## Decisions` in `production.md` and tells the user (the user can report it upstream so the guide's mark can change). Later shots of the film follow the logged result, not this table:

- [ ] the reference name form ("Image 1")
- [ ] quoted dialogue shows no subtitle
- [ ] one final exclusion line empties a seen failure
- [ ] the clip's shape with a first frame
- [ ] character drift with one sheet
- [ ] whether a frame input works at all
- [ ] the same 3 to 4 shots made as a group and one by one, compared (the written steps are in [grouped-takes-test.md](grouped-takes-test.md))

## What stays the same as Omni

- The locked style, the shot's mood key, the light state, and the character and prop variables pasted unchanged (HappyWan has no tag syntax either). The model's own limits (such as length) still apply.
- The SOUND line is always filled (`story-shorts prompts` warns on an empty one for every model).
- Narration is recorded and laid over the cut.
- A door that opens in the shot: its swing, hinge side and threshold from `floor-plan.json`, as in the camera skill's Every prompt.
- The clip check stays. A planned cut raises a `jump` flag at its time, and the reviewer reads a `frames` prompt against this guide.
