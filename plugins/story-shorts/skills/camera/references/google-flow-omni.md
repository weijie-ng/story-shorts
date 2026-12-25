# Google Flow · Omni

What Omni can do, what a restyle of clay keeps and loses, and what to plan around. `story-shorts prompts` builds each shot's prompt from `05_prompts/shots.json`; how to write the fields is in the camera skill, stage 10. What to write in a prompt, item by item, is in [omni-prompting.md](omni-prompting.md).

## Contents

- [Facts](#facts)
- [Restyling clay (the blender route)](#restyling-clay-the-blender-route)
- [Frames and continuity between clips (the frames route)](#frames-and-continuity-between-clips-the-frames-route)
- [Edits: a fix on a kept take](#edits-a-fix-on-a-kept-take)
- [Audio](#audio)
- [Text on screen](#text-on-screen)
- [Style and consistency](#style-and-consistency)
- [Working method](#working-method)
- [The gflow backend](#the-gflow-backend)

## Facts

| Item | Value |
|---|---|
| Model | Omni Flash, `gemini-omni-1.2-flash` by default (`[models] video` in `story-shorts.toml`), through the Gemini API's Interactions API with a Gemini API key, paid only. The same model runs in the Flow web app |
| Clip length | <!-- models:begin clip-length gemini-omni-1.2-flash -->3 to 15 s<!-- models:end clip-length gemini-omni-1.2-flash --> on the Gemini API; <!-- models:begin two-frame-length gemini-omni-1.2-flash -->3 to 10 s<!-- models:end two-frame-length gemini-omni-1.2-flash --> with both a start and an end frame. In Flow: 3–10 s free, 3–15 s on a paid plan |
| Input length | an edit's source clip must be whole seconds (within 0.1 s): a 14.5 s input got HTTP 400. `story-shorts clay` pads the clay to whole seconds and records its real length |
| Output length | not always what was asked: a clip has come back at double length, the extra part showing something else. `story-shorts shot` cuts a clay restyle to the clay's real length and flags one that came back short |
| Modes | Text→Video · Frames→Video (a start frame, or start and end) · Ingredients→Video (reference images) · video edit (a source clip, an instruction and up to <!-- models:begin max-images gemini-omni-1.2-flash -->6<!-- models:end max-images gemini-omni-1.2-flash --> reference images) · Extend (Flow; the Gemini API has it too, turns of 3 to 10 seconds up to 30 seconds in all; `story-shorts` does not send it). Google says reference videos work best for likeness, in new generations only, and its Omni skill also claims camera and motion style: `story-shorts` sends none, and nobody here has tried one |
| Reference images | up to <!-- models:begin max-images gemini-omni-1.2-flash -->6<!-- models:end max-images gemini-omni-1.2-flash --> per call; `story-shorts` counts the frames toward the limit and sends every image as an RGB JPEG (quality 92), every reference scaled to fit 1536 px (start and end frames go whole) |
| Resolution | 360p tests · 720p keepers, the two `story-shorts` sends. The Gemini API also offers 1080p and 4K, both upscaled, at about US$0.104 and US$0.209 a second of generation (Google's Omni and pricing pages, read 2026-12-25; untried here). Flow's upscale for Omni stops at 720p |
| Aspect ratio | landscape (16:9) and portrait (9:16). The film's `aspect` sets every generation; an edit should take the clip's shape and usually does: 3 of 7 clay restyles from a 9:16 clay came back 640x360 and were refused |
| Audio | always generated, from the prompt, for a generation and a clay restyle (the clay is silent). For an edit of a take with sound, see [video-edit-routes.md](video-edit-routes.md#omni-editing-a-take) |
| Regions and people | Google's statements (its Omni page's [Limitations](https://aistudio.google.com/docs/omni#limitations) and its Omni skill, read 2026-12-25), untried here. In the European Economic Area (EEA), Switzerland and the UK (the skill adds some US states) an uploaded video cannot be edited. `story-shorts` uploads every clip it edits, so a `blender` restyle and `story-shorts edit` do not work there, on an Omni-made take too: plan `frames` or `driver` shots. By the skill, the sign is a quick reply with no video and 0 output tokens. In the EEA, Switzerland and the UK, images containing minors cannot be uploaded or edited (Google does not say whether drawn children count). Images of certain recognisable people are not supported anywhere |
| Cost, Gemini API | a generation about <!-- models:begin gen-price gemini-omni-1.2-flash -->US$0.023 per second at 360p and US$0.07 at 720p<!-- models:end gen-price gemini-omni-1.2-flash -->; an edit (a clay restyle or `story-shorts edit`) about <!-- models:begin edit-price gemini-omni-1.2-flash -->US$0.036 per second at 360p and US$0.11 at 720p (720p provisional)<!-- models:end edit-price gemini-omni-1.2-flash --> (the `[prices]` in `story-shorts.toml`). The bill comes from the API's token counts (about US$0.15–0.18 for a 5 s restyle at 360p), so check the spend after the first call |
| Cost, Flow | about 1 credit per second at 360p; 720p about 3 times as much; 50 free credits a day |
| Uploads, Flow | video up to 60 s and 1 GB (.mov, .mp4, .avi, .wmv), trimmed to 30 s for editing; images up to 20 MB. The first upload on an account asks you to confirm you hold the rights: that statement is the user's to make |
| Edits, Flow | a segment up to 10 s (15 s paid), up to 3 refinement turns |
| Voice, Flow | a preset voice, customised by prompt; Google documents no voice-file upload |

**Not documented by Google:** the maximum number of reference images in the Flow web app, the best resolution for a reference image, and voice-sample specs. Prices and limits change: check the pages below before quoting a number to the user.

Sources: [Gemini API Omni docs](https://aistudio.google.com/docs/omni) · [Gemini API pricing](https://aistudio.google.com/docs/pricing) · [DeepMind Omni prompt guide](https://deepmind.google/models/gemini-omni/prompt-guide/) · [Google Cloud video best practices](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/video/best-practice) · [Google Cloud edit videos](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/video/edit-videos) · [Google Cloud video prompt guide](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/video/video-gen-prompt-guide) · [Flow models & features](https://support.google.com/flow/answer/16352836?hl=en) · [Edit videos in Flow](https://support.google.com/flow/answer/16935718?hl=en) · [Nereo Omni guide](https://www.nereo.io/blog/google-flow-omni) · [Roo Omni prompting guide](https://roo.beehiiv.com/p/google-omni-prompting-guide-every-technique-that-actually-works) · [Google's Omni skill](https://github.com/google-gemini/gemini-skills/tree/main/skills/gemini-omni-flash-api)

## Restyling clay (the blender route)

`story-shorts shot` sends a `blender` shot as a video edit: the approved clay mp4, uploaded with the Files API and sent as an edit task with only the type and the resolution in the response format (its shape and length should come from the clay, and usually do), the shot's `attach` references (characters first, never a `locations/` image, at most 6) and the prompt exactly as `story-shorts prompts` built it, with no other text. It cuts the result to the clay's real length and keeps the untrimmed result in `06_generations/_raw/`. A result that is not the film's shape is paid for and kept in `_raw/`, and no take is logged. Omni has no other way to take motion: prompt wording alone gave long hanging legs or an upright stride, three times over, where a restyle of blocked motion kept every hop and its timing.

**What carried, in testing:** this rests on a few early test clips, sent with the older inline edit call that the API has since stopped accepting. No record was kept of how many shots. Read it as a first impression, not a measurement; see the field results below.

- every shape, its position and size, the motion and the beat timing, and the framing;
- the camera move, but only when the prompt named it: a swing from behind a character to front-on came back static until the move was named with its beats;
- the characters on-model through the clip, with their sheets attached and a "looks exactly like the reference" line each; a face's expression, with the expressions sheet attached and the expression named;
- a rack focus, built with depth of field in the clay: the crossover landed about 0.3 s early.

**What came through weaker or changed:**
- **Light changes.** A dimming of the whole set came back much weaker than it was blocked. Layout blocks light changes as big shapes; the prompt asks for them plainly and strongly.
- **Prop attachment.** A carried prop moved from a character's mouth to its paws. Keep the attachment thick and visible in the clay and say it in the same words in every shot.
- **Anything the clay doesn't draw clearly** comes back as Omni's own generic idea: a glow around a small far building turned it into a big near house, and a rolled bundle became a heart.
- **Fur, fibres and noise.** A character rendered as a noisy fur blob arrived late and small, as if Omni hadn't read it as a character; a solid, simple, dark shape with black eyes read.
- **A full-frame foreground wipe:** its timing carried, but Omni redrew the occluder with a flared shape and peak cover reached 82%, so a hard cover is finished in the edit.
- **Walks.** A body that rocks and bobs reads to Omni as walking legs: a round doll that rocked from side to side came back as a tall biped. Walks go on the `frames` route.

**What failed:**
- **Restyling a finished render** instead of flat clay: with references it came back almost unchanged; without them, the characters were redrawn.
- **"Use this video only as a guide for movement"** (wording from Google's examples): a full restyle with the characters close to their references, but Omni reframed the shot, swapped the set and dropped a light change. It keeps the beats and little else.
- **Clay without a named camera move:** the camera stayed still while the character turned on the spot.

References trade restyle for fidelity: on a finished render they held the old look, while on flat clay, which has no look to hold, they are what keeps the characters on-model.

**Field results (December 2026, one 16-shot film):**
- 35 restyle takes, nearly all sent without the edit task. The mean edge match with the clay was about 0.26, a medium layout flag. Sets and framing were often redrawn, and one restyle was kept in the film.
- One take sent as an edit task, with the clay uploaded, came back the right shape with an edge match of 0.28.
- How well a correct edit call keeps the clay is therefore not yet measured. That is why the director pilots the route on one shot before building the rest (director skill, after stage 6), and leaves it for the `frames` route when restyles keep getting layout flags.

**Output shape.** The edit request cannot fix the shape: the API refuses `aspect_ratio` and `duration` on an edit task, and square or tall references did not prevent a 640x360 result (2 of 4 calls on one shot, then 1 of 3 earlier; the wrong videos were otherwise correct restyles). All of these were at 360p; 720p is not yet measured. What we do: the portrait sentence (9:16 films, restyle only, never `story-shorts edit`), one budgeted retry per keeper, and the off-spec rate per task, model and resolution in `story-shorts status` (every paid result's spend line records what was asked and what came back; it counts the calls that returned a result; compare the counts across films, because one film is too few). If Google documents a supported way to set the shape of an edit's output, send it in `OmniAPI.edit` (the `response_format` or `video_config` in `backends/omni_api.py`), keep the 16:9 case working, and note the date here.

## Frames and continuity between clips (the frames route)

Omni makes every clip on its own: it never sees the clip before it. References keep characters and sets similar, but nothing carries over: camera position, the state of the set, the light, sizes and where things are can all jump at a cut, and clips that start and end on near-still frames play like a slideshow. A shot can even swap the lit, open room of the shots before it for a dark, empty one.

- **Chain `frames` shots inside a scene.** A chained shot starts from the last frame shown of the kept take of the shot before it (`"chain": true` in `shots.json`), with its designed end frame as the target where it has one, so the cut joins on the same image. On the Gemini API a Frames shot also carries reference images: `story-shorts shot` sends the frames first, then the character and prop references (up to <!-- models:begin restyle-max-images -->6<!-- models:end restyle-max-images --> images in all, set references left out because the frames fix the set), and says each image's role in plain words. Flow's Frames mode can't take reference images.
- **The end frame must show the same set as the start frame.** If it shows a different-looking place, Omni dissolves one set into the other instead of moving the camera. Make end frames by editing the reference the previous shot was built from, or by cropping it, and change only what the shot changes.
- **Check designed frames against the establishing image for every fixed part of the set.** An image edit can drop a small set piece a character sits in front of, such as a floor hatch or a lamp. Omni knows the set from the prompt, so it shows the piece mid-shot and removes it again: an object that appears and vanishes.
- **Frames→Video finishes its motion early, then holds the end frame.** Trim each take where its motion stops (for example at 4.05 s) and write `trim 4.05s` in the keeper's notes: the next chained shot starts from that exact frame.
- **Give the end frame a resting pose.** A character frozen mid-jump floats up into that pose and hangs in the air until the clip ends.
- **A walk from an on-model start frame works:** the character seen from behind (which hides the legs), a static camera (a moving one loops the backdrop), the references sent with the frame. In one test the character stayed on the sheet for 10 s; a first frame with the body drawn too long needed one redo.
- **Describe the state you want, not the one to avoid.** A negative ("no flap on the collar") tends to produce the thing it names; write "the collar lies flat against her neck".
- **Fine hand work morphs.** Threading a string, folding a map or tying a knot morphs when forced between two designed frames. Give such actions a start frame only, or cut them down to one simple motion (pull the knot tight).
- **Cut hard only where the place changes,** and let the sound carry over the cut.
- **Check every take** with `story-shorts check-clip <shot>` before keeping it. Its review reads stills taken every half second, because a video input misreads small details, such as whether eyes are open or closed.

## Edits: a fix on a kept take

`story-shorts edit S04 T04 "<instruction>" --ref characters/<name>/character-sheet` sends the take to Omni on the Gemini API with a short instruction ending "Keep everything else the same.", plus up to <!-- models:begin restyle-max-images -->6<!-- models:end restyle-max-images --> reference images. It keeps the motion and timing and changes only the one detail. The take is uploaded and sent as an edit task, as a clay restyle is, so the result should have the take's shape and length, and usually does; a result that is not the film's shape is paid for, kept in `06_generations/_raw/` and not logged.

- **Read [video-edit-routes.md](video-edit-routes.md) first:** whether an edit is the right fix, how to word one narrow change and what edits tend to get wrong. `check-clip` of the edited take compares it with its source and lists what else changed.
- **Send the references** of every character in the frame, and the prop: the edit then keeps them on-model. A `locations/` reference is refused, because a set image makes Omni drift toward its view.
- **Whole seconds only.** A `blender` take cut to a length that isn't whole seconds can't be sent as it is: edit its untrimmed restyle from `06_generations/_raw/` with `--src`, and give the result a `trim` at the clay's real length.
- **The result's resolution comes from the request, not the source** (the API gets only the type and the resolution). A 360p source with `--res 720p` is accepted; how well the 720p result holds the edited detail is not yet measured.
- **Check the result like any take.** It can still change small things, such as a glow turning warmer.
- **Words only at a readable size.** A label only a few pixels high, as in a wide shot, gets enlarged or written somewhere else, even when the instruction says to keep its size. Use edits on details that are big in frame.
- An edit costs about 1.5 times a generation per second at the result's resolution (`edit_360p_per_s`, `edit_720p_per_s`).

## Audio

- Omni generates dialogue, voice-over, ambience, music and sound effects from the one prompt ([Roo](https://roo.beehiiv.com/p/google-omni-prompting-guide-every-technique-that-actually-works)). If you leave sound out of the prompt, it still invents some, so always fill the SOUND line.
- It fades each clip's sound in over about 0.75 s. The editor's smooth cut carries the outgoing sound over the join.
- A voice is only as consistent as its description. Paste the locked voice word for word every time; even then, consistency isn't guaranteed. A narrated film records its narration once, outside Omni, and lays it over the cut, so its takes carry no voice (`narration-styles.md` in the `story-shorts:director` skill).
- Budget about 2–3 spoken words per second of clip. One speaker per shot, written `Mira says: <line>` with no quotation marks (quoted words can appear on screen), and the delivery in its own sentence. This is Google's colon form, untested on clay ([omni-prompting.md](omni-prompting.md)).

## Text on screen

Omni adds text only when the prompt asks for it ([Roo](https://roo.beehiiv.com/p/google-omni-prompting-guide-every-technique-that-actually-works)). Keep `ON-SCREEN TEXT: none` and add titles and captions in the edit, where you control every letter. Reference images carry no text or labels either, because text on a reference can show up in the video (`STANDARDS.md` in the art-designer skill).

## Style and consistency

- Paste the locked style (`02_references/style/style.md`) and the motion feel into every prompt; `shots.json`'s `defaults` does this. Attach `style-frame.png` to a `frames` shot when its look drifts.
- Reference images steer identity but don't lock it. "Keep the character identical" helps without fully solving it ([Roo](https://roo.beehiiv.com/p/google-omni-prompting-guide-every-technique-that-actually-works)). Google's model page reports better multi-reference identity in 1.2 than 1.1 ([Gemini Omni, DeepMind](https://deepmind.google/models/gemini-omni/)).
- Without a character's references Omni follows the words alone and exaggerates them: a described shape comes out stronger than the design. Every frame and every take gets the characters' sheets and closest poses.
- It enlarges every input frame or clip 2.2–2.8 %, centred: designed frames 2.6–2.8 %, frames taken from a clip and video edits 2.2 %. A chained shot opens a little closer than the shot before it ended, and an edited take chained onward jumps about 4.5 %. Keep key shapes about 4 % in from every edge, and let the editor's smooth cut ease chained joins.
- A restyle of motion blocked first is the strongest control of both look and motion; Google's own animated short was made by animating rough motion and restyling it (`award-winning-shorts.md` in the `story-shorts:director` skill). In this pipeline that is the `blender` route.
- Same prompt, different result: make 2–3 takes of key shots and choose.

## Working method

1. Run every paid command with `--dry-run` first, inside the approved cap.
2. Test at 360p. It costs a third of 720p, so iterate on prompts there.
3. Make the keeper at 720p: run the winning prompt again with `--res 720p`. `story-shorts` sends nothing above 720p and has no upscale step.
4. Fix a detail with an edit, not a reroll: one change per edit, with the references.
5. Keep each shot's final prompt and its take log in `05_prompts/S01.md` and so on.

## The gflow backend

`story-shorts shot S05 --backend gflow` (or `backend = "gflow"` in `story-shorts.toml`) runs a shot in the Flow web app through gflow on Docker and spends Flow credits instead of US$. It is optional and unofficial. It needs Docker, the gflow image and `[gflow] output_dir` in `story-shorts.toml`.

- **`frames` shots only.** Flow can't take a source video, so `story-shorts shot` refuses a `blender` shot on gflow; the ways out are the `api` backend or `"route": "frames"`. Video edits need the `api` backend too.
- **No references on a Frames shot:** Flow's Frames mode can't take them, so the command sends only the frames and prints a note. Check characters harder against the sheet; the `api` backend is the fix for drift.
- **Never accept Flow's upload-rights prompt.** It is the user's legal statement. Stop and ask the user to accept it themselves in the browser.
- **Keep the Flow Agent switch off** in Flow's prompt box. With it on, gflow fails.
- **One call per take.** With a count above 1, Flow makes every take but gflow downloads only the first, so `--count N` makes N separate calls.
- **Pace the calls.** `[gflow] gap_s` (90 s by default) keeps calls apart. Even with pacing, a long run of submits trips Google's "unusual activity" refusal (HTTP 403), so plan about 10–12 takes per session, then a long break.
- **Stop at the first refusal.** The command stops by itself. Don't retry: wait several hours, not one.
- **One generation at a time.** Only one Chrome runs per Flow profile. If you stop a run midway, check that no gflow container is still running (`docker ps`) before you start another: a leftover container can start a take nobody asked for.
- **Upload each frame once.** gflow uploads a fresh copy of every frame on every call unless given the frame's media id, which fills the Flow project's library with duplicates; `story-shorts shot` reuses each frame's id for later takes. Ingredient images can't be reused this way: gflow uploads them again.
- **Credits:** about 1 credit per second at 360p. If gflow misses a take, save it from Flow's page with the original-size download, never a paid option.
