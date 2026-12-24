# Omni prompting

Google's advice on writing Omni prompts, item by item, and what story-shorts does about each. Where our own tests found something that works better on our route, our rule stays and the row names the evidence. How to build a shot's prompt step by step is in the camera skill, stage 10; Omni's facts and limits are in [google-flow-omni.md](google-flow-omni.md).

## Contents

- [Sources](#sources)
- [How to read the marks](#how-to-read-the-marks)
- [The items](#the-items)
- [Mapped onto the eight fields](#mapped-onto-the-eight-fields)
- [The camera word map](#the-camera-word-map)
- [The two recipes](#the-two-recipes)

## Sources

Checked 2026-12-07 against the live pages:

- [Gemini API Omni page](https://ai.google.dev/gemini-api/docs/omni), which redirects to `aistudio.google.com/docs/omni`, so the rows call it the AI Studio page. story-shorts calls this API, so its limits are the ones that bind.
- [DeepMind Omni prompt guide](https://deepmind.google/models/gemini-omni/prompt-guide/).
- [Google Cloud: best practices for generating videos](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/video/best-practice), for Gemini Omni and Veo.
- [Google Cloud: edit videos](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/video/edit-videos), for Omni edits on Google Cloud.
- [Google Cloud: video generation prompt guide](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/video/video-gen-prompt-guide), for Gemini Omni Flash and Veo.

Google's pages disagree in places: on the reference image cap, on negatives, on quoting dialogue and on tags. Each row says where, and the two direct conflicts carry their own mark. The Cloud pages describe Google Cloud's API, not the Gemini API that story-shorts calls, and two of them cover Veo too; where they differ from the AI Studio page on a limit, the AI Studio page wins.

## How to read the marks

Each row of the items table carries one mark:

- `follow`: do what Google says.
- `tested difference`: our own tests found something that works better on our route than the generic advice. The row names the evidence; keep our rule.
- `Google conflicts`: two of Google's pages say different things. The row quotes both, then says what we do.
- `untested on our route`: no source covers grey or colour clay as the source video, so the advice has not been tried there. Where Google gives advice we follow it, and the film's first 360p take tests it.

## The items

| Item | Google says | Our field | Mark | What we do |
|---|---|---|---|---|
| Simple edit prompts | AI Studio page: "Simple prompts work best for video editing. Overly descriptive prompts can lead to unintended changes." When editing one aspect, include "Keep everything else the same". DeepMind: "Edit this keeping everything the same." | all eight | **tested difference** | A clay restyle is an edit, but its prompt keeps every part of the tested recipe, so it stays long. Naming the camera move was essential: a swing from behind a character to front-on came back static until the prompt named the move with its times. The restyle sentence's second half already says to keep every shape, movement, the framing and the camera move, so no keep sentence is added. Colour tie-lines ("The red figure is Mira") make it shorter. `story-shorts prompts` blocks a prompt over 1,000 words; the camera skill's built S04 example, with the example film's paragraphs in a 9:16 film, with its portrait-frame sentence, is 581 words (565 at 16:9). A fix on a kept take follows Google: `story-shorts edit` sends one short change and appends "Keep everything else the same." |
| Reference images | AI Studio page: "up to 6 reference images per request (up to 3 images per character for up to 2 characters)". Cloud edit page: "up to two optional reference images", that is 2 for `gemini-omni-1.2-flash` edits. | the request (`attach`) | **Google conflicts** | story-shorts calls the Gemini API, whose page says 6, so `MAX_IMAGES` stays 6 on edits and generations. Google's limit of two characters, up to three images each, is untested on clay, and the attach rule wins: keep every character's sheet first, then closest poses, as the 6-image cap allows (a `frames` shot's frames count too). With three or more characters, take one 360p test first and tell the director if a face or colour drifts. When the sheets alone do not fit, ask the director to restage; `story-shorts prompts` still advises past the limit. |
| Plain words, no tags | AI Studio page: "Do not include control strings (such as `<FIRST_FRAME>`, `<LAST_FRAME>`, `<IMAGE_REF_0>`, or `<VIDEO_REF_0>`) in your text prompts. These tags are deprecated". `@Image1` and `[# Sources ...]` appear only on third-party sites. `story-shorts prompts` warns at a control string for every video model, and at `@Image` and `@Video` for Omni only (HappyWan's guide says its sources disagree on that form). One DeepMind example writes `<video>` and `<image>` for its inputs. | every field | **follow** | Say each reference's role in plain words ("she looks exactly like the reference images of Mira"), never with a tag, as the AI Studio page says. |
| Several shots | AI Studio page: "By default Omni Flash will try to create a video with a few different shots"; for one scene, ask "In a single continuous shot" or "No scene cuts". DeepMind: ask for "one continuous shot" or "oner"; its example ends "One continuous shot, no jump cuts." | SHOT & CAMERA | **follow** | A `frames` shot ends its camera field with "One continuous shot, no jump cuts." A clay restyle is already one shot: its source is one continuous clay take. |
| Timing | AI Studio page: "there is no precise syntax needed", as in "After 3 seconds, a woman enters the scene.", or a timecode such as `[0-5s] A person is walking down a quiet street`. | SHOT & CAMERA, LIGHTING, ACTION | **follow** | In spirit: plain times beside each beat, "between 0.4 s and 2.6 s", "at 2.6 s", "From 3.0 s", taken from layout's report of the clay. |
| Dialogue | Cloud best practices: "use a colon (`:`) after the speaker's action to denote speech and avoid using quotation marks", because quoted words can be rendered as text in the video. Cloud prompt guide: describe the audio in separate sentences. DeepMind's own dialogue example puts its line in quotation marks. | VOICE | **untested on our route** | No test has tried dialogue on a clay restyle, so we follow Google's colon form: one speaker per shot, written `Mira says: <line>` with no quotation marks, the delivery in its own sentence; a thought voiced in the take is `Mira's inner voice is heard as a voice-over while her mouth stays closed. Mira thinks: <line>`. The script keeps its quotes; the prompt drops them. The film's first DLG take checks it at 360p. |
| Audio | AI Studio page: "By default the model will try to generate an appropriate audio track for a video"; to remove what you don't want, "No dialogue" and "No extra sound effects". Cloud prompt guide: "Clearly specify if you want audio." | VOICE, SOUND | **follow** | Always fill SOUND: ambience, one timed effect, and music or "No music." VOICE defaults to "No dialogue, no voice-over." |
| Character descriptions | Cloud best practices: "Copy and paste the entire, unchanged character description into your prompt for every new scene or action." | ACTION | **follow** | Each locked description reaches the prompt through its variable (`{MIRA}`), word for word; `story-shorts prompts` warns when a shot pastes a copy instead. |
| On-screen text | AI Studio page: Omni renders the text a prompt asks for "in a way that is correct and readable"; its examples put the words in quotation marks (a storefront that says: "All you need AI"). | ON-SCREEN TEXT | **follow** | The field stays `none` and titles and captions are added in the edit. When a take must show words, write the exact words in quotes. Quotation marks are kept for words meant to be seen, which is why spoken lines go without them. |
| Camera words | Cloud prompt guide: static, pan, tilt, dolly, truck, pedestal, zoom, crane, aerial, handheld, whip pan, arc, rack focus, dolly zoom. DeepMind: "static", "locked off" or "fixed camera"; "push in", "punch in" or "dolly zoom". | SHOT & CAMERA | **follow** | Name the move in Google's words or ours, from [the camera word map](#the-camera-word-map); our words stay valid. |
| Seed | Cloud best practices: "use the same seed parameter" across scenes; the Cloud edit page offers `generation_config.seed` for `gemini-omni-1.2-flash` edits on Google Cloud. The AI Studio page documents no seed for Omni. | the request | **follow** | None is documented for Omni on the Gemini API, which story-shorts calls, so we do nothing: we follow the AI Studio page's silence. Make 2-3 takes of key shots and choose instead. |
| Negatives | Cloud prompt guide: not recommended, "instructive language or words such as "no" or "don't"", as in "no walls". AI Studio page: negative prompts are not supported, but "you can put your negatives in the regular prompt: e.g., "Do not do X"", and its prompt guide lists "No dialogue", "No embellishments" and "No extra sound effects". | every field | **Google conflicts** | Write positively: describe the state you want ("her hands are empty"), because in testing a negative named the thing and the thing showed up. Use negatives only for sound, in VOICE and SOUND, as in "No dialogue, no voice-over.", "No music", "No extra sound effects", "No overlapping speakers" and "No words". Three shipped negatives are deliberate exceptions and stay as written: the locked style's own negatives, including "No text, no watermark, no logos.", the restyle sentence's "has no materials yet", and the reference roles line "Do not copy their backgrounds, framing or poses". Rewording any of them needs a paid test take. `story-shorts prompts` prints a `block` line at each negative outside VOICE and SOUND (skipping ON-SCREEN TEXT, quoted words, the locked style, the restyle sentence, locked descriptions, a character's `## Moving` and `## Cannot`, and "One continuous shot, no jump cuts.") and at a prompt over 1,000 words, and warns at a beat said in two fields. |
| The `task` parameter | AI Studio page: "Always try natural-language prompting without `task` first"; "Use `task` only as a fallback when prompting alone doesn't select the intended mode." The Cloud edit page's example sends `"task": "edit"`. | the request | **tested difference** | Every clay restyle and every `story-shorts edit` is sent with `task = "edit"`. Without it Omni redraws the shot loosely: 35 restyle takes, nearly all sent without it, had their sets and framing often redrawn (mean edge match with the clay about 0.26), while the one take sent as an edit task came back the right shape (0.28). How well the edit call keeps the clay is not yet measured. |
| Clay as the source video | Nothing: no Google page covers grey or colour proxies as the source video of an edit. | the source video | **untested on our route** | The whole `blender` route rests on it. Omni is meant to keep the clay's shapes, motion, beat timing, framing and camera move; the director's route pilot tests it on the film, and the film's first 360p take also tests the eight-line format and, in a colour film, the colour clay and its tie-lines. |
| Output frame shape on an edit | Nothing: the guide does not cover the output shape of an edit. | SHOT & CAMERA | **untested on our route** | A 9:16 restyle prompt ends its SHOT & CAMERA field with a fixed portrait-frame sentence (`story-shorts prompts` adds it; `story-shorts edit` does not). Its effect on the rate of 640x360 results is not measured; `story-shorts status` counts the calls with and without it. |
| Set references on a restyle | DeepMind: "Want to keep a character, object, or environment consistent? Add a reference". | the request (`attach`) | **tested difference** | None. A set (location) reference makes Omni drift or dissolve toward its view, so `story-shorts shot` never sends one on a restyle (it leaves one out, with a note); the set comes from the clay and the LOCATION line. |
| "Only as a guide for movement" | AI Studio page, in an image-to-video example: "turn this into realistic footage, using the drawing only as a guide for movement". | SHOT & CAMERA | **tested difference** | Never use it. On a clay it gave a free restyle with the characters close to their references, but Omni reframed the shot, swapped the set and dropped a light change: the beats carried and little else. |
| Enlarged input | Nothing: Google does not document it. | SHOT & CAMERA (framing) | **tested difference** | Omni enlarges its input 2-3 %, centred (measured 2.2-2.8 %). Keep key shapes about 4 % in from every edge, and let the editor's smooth cut ease chained joins. |

## Mapped onto the eight fields

| Field | Items that govern it |
|---|---|
| SHOT & CAMERA | Output frame shape on an edit (a 9:16 restyle's field ends with the portrait sentence); Simple edit prompts (the restyle sentence opens a `blender` shot's field, its second half word for word); Camera words; Timing; Several shots (a `frames` shot ends the field with "One continuous shot, no jump cuts."); "Only as a guide for movement"; Enlarged input |
| STYLE | Plain words, no tags; Negatives. The locked style is pasted unchanged through its variable, as a character description is; its own negatives are an exception (see Negatives) |
| LIGHTING | Timing (each light change after its time); Negatives |
| LOCATION | Set references on a restyle (the set comes from the clay and this line); Plain words, no tags; Negatives |
| ACTION | Character descriptions; Reference images (one tie-line per character, naming its references in plain words); Plain words, no tags; Timing; Negatives |
| VOICE | Dialogue; Audio ("No dialogue, no voice-over."); Negatives ("No overlapping speakers", "No words") |
| SOUND | Audio; Negatives ("No music", "No extra sound effects") |
| ON-SCREEN TEXT | On-screen text; Dialogue (quoted words can appear on screen) |

Four items live in the request that `story-shorts shot` sends, not in a field: Reference images (the cap), Seed, The `task` parameter, and Clay as the source video.

## The camera word map

Our words, from the camera skill's Move row, beside Google's for the same move. Either may go in a prompt.

| Ours | Google's | Notes |
|---|---|---|
| `static` | `static` | DeepMind also says "locked off" and "fixed" (the prompt check reads "fixed" only as a camera word: "fixed camera", "fixed wide shot", "camera: fixed", not in a beat such as "her eyes stay fixed") |
| `pan` | `pan` | the camera turns left or right from a fixed place |
| `tilt` | `tilt` | the camera turns up or down from a fixed place |
| `push in` | `dolly in` | DeepMind's guide says "push in" too |
| `pull out` | `dolly out` | |
| `track` | `truck` | sideways; Google's "tracking shot" follows a subject |
| `crane` | `crane` | a straight lift with a level view is Google's `pedestal` |
| `orbit` | `arc` | round the subject |
| `swing round` | `arc` | part of an orbit, as in the S04 example |
| `whip pan` | `whip pan` | made in the edit, not by Omni (the clay has no motion blur): layout blocks a fast pan ending on a clean frame and the editor builds the blur, a recipe not yet tested (editor skill) |
| `rack focus` | `rack focus` | built with depth of field in the clay; in testing the crossover landed about 0.3 s early |
| none | `zoom` | Google's own word: test at 360p first |
| none | `handheld` | Google's own word: test at 360p first |
| none | `dolly zoom` | Google's own word: test at 360p first |
| none | `aerial` | Google's own word: test at 360p first |

## The two recipes

Short forms. The steps, with a built example, are in the camera skill's stage 10 (stage 9 for the frames themselves).

**Restyle (a `blender` shot), in eight parts:**

1. The restyle sentence, word for word, at the start of SHOT & CAMERA (`{RESTYLE}`, the art designer's lock). Its second half is a tested rule and never changes: "by giving every shape its real materials, colours and light, and keep every shape, its position and size, every movement and its timing, the framing and the camera move exactly as in this video." It is why the prompt needs no "Keep everything else the same."
2. The camera move and the key beats, with their times, in SHOT & CAMERA.
3. The set's clay materials variable, pasted unchanged, in LOCATION.
4. One tie-line per character in ACTION: "The red figure is Mira, and she looks exactly like the reference images of Mira:", then her locked description variable.
5. An expression line for each face that carries a beat, tied to the expressions sheet.
6. Each prop and how it is attached, in the same words in every shot.
7. Light, in LIGHTING: the light-state variable, then each change after its time. STYLE holds the locked style, then the shot's mood key. The key and the state are pasted unchanged, and the model's own limits (such as length) still apply.
8. In-shot transitions (a focus pull, a foreground wipe), named in SHOT & CAMERA.

`story-shorts shot` sends it with the clay as the source video, `task = "edit"`, the characters' and props' references, and no set reference. Omni is meant to keep the clay's shapes, motion, beat timing, framing and camera move.

**Frames (a `frames` shot):** the camera line describes the start frame's own size, height and angle, with one shot type and one camera move, and ends with "One continuous shot, no jump cuts." `story-shorts shot` sends the frames first, then the character and prop references, and says each image's role in plain words. Fine hand work gets a start frame only.
