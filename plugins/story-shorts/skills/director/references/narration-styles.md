# Narration styles

Decide who tells the story before you write a line. That choice decides what the camera shows, which characters need voices, how each clip is prompted, and whether stage 4 records a narration.

Record the choice in `01_story/brief.md` (Narration), the lines in `01_story/script.md`, the narrated lines in `01_story/narration.json`, and the voice in `02_references/voice/narrator.md` (template in `02_references/voice/_template/`) or the speaking character's `character.md`.

Example lines below all use the repo's worked example: Mira finds a glowing compass in her grandfather's attic, and it points at the dark lighthouse.

## Contents

- 1. Approach: what the audience hears
- 2. Point of view: whose story it is
- 3. Narrator formats
- 4. Writing narration that works with pictures
- 5. Making the voice
- 6. Prompting voices inside a take (Omni)
- 7. Matching narration to style and cast
- Sources

## 1. Approach: what the audience hears

| Approach | What you hear | Use it when | In AI video |
|---|---|---|---|
| **Wordless** | Music and sound effects, maybe gasps and laughs | The action reads on its own. Emotion matters more than plot. You want any language to work | No lip-sync to fix and no voice to keep consistent. Most of the Oscar-winning shorts we checked are wordless ([award-winning shorts](award-winning-shorts.md)). Every clip gets `No dialogue, no voice-over.` |
| **Narrated** | A voice over the pictures | The story needs backstory, inner thoughts or time jumps that pictures can't show quickly. A storybook tone | Recorded once in one voice (stage 4) and laid over the cut, so it stays consistent (section 5) |
| **Dialogue** | Characters speak on screen | Conflict between characters, comedy, banter | Needs lip-sync, one speaker per shot, and a voice that stays the same across clips |
| **Narrated + dialogue** | A narrator frames, characters say a few key lines | A storybook with a cast | *The Gruffalo* and *Room on the Broom* both work this way: a narrator over a voiced cast |

A useful default for AI shorts is **wordless or narrated, with at most a few spoken lines**. Each on-screen line is one more thing that can go wrong in a clip.

Storycraft names the same decision by the narration's job instead: essential, atmospheric or wordless. The director skill's stage 1 maps the two sets of words onto each other and onto stage 4.

## 2. Point of view: whose story it is

| POV | Sounds like | Strengths | Risks |
|---|---|---|---|
| **First person, protagonist** | "I wasn't supposed to go up there. Grandpa's attic was off-limits." | Intimate. The audience lives inside one head | The narrator only knows what they saw. A past-tense survivor kills suspense, so use present tense for danger. The narrator's voice must match the character's on-screen voice |
| **First person, witness** | "I left the compass where only Mira would look." (the grandfather) | Keeps the hero a little mysterious. Builds in a frame and a reveal | The witness needs a reason to be telling it |
| **Second person** | "You climb the ladder. The trunk is already open." | Pulls the viewer in. Strong for POV, horror and games | Feels preachy for advice ([FluxNote](https://fluxnote.io/guides/youtube-shorts-storytelling-format-2026)). Pair it with POV camera shots or it sounds odd |
| **Third person, limited** | "Mira knew the trunk was locked. So why was it glowing?" | Follows one character's feelings with the freedom to cut away. The most flexible default | None big. It just needs a clear lead |
| **Third person, omniscient** | "Out on the cliff, the lighthouse had been dark for forty years. Tonight it would wake." | Fairy-tale authority. Can foreshadow and see everyone | Can tell too much. Let the pictures land the big moments |
| **Objective (no narrator)** | Only what the camera sees and hears | Pure cinema. Universal | Every story point must be visible |

**What the data says:** not much. FluxNote says first-person "I did X" beats second-person advice for storytime videos. OpusClip reports third person in 77.8% of viral TikToks in its own sample ([faceless playbook](https://www.opus.pro/blog/faceless-creator-playbook-2026)). Neither is a controlled test, and they measure different things. Choose for the story, then test both on your channel.

## 3. Narrator formats

| Format | POV / tense | Sounds like | Fits | Short to study |
|---|---|---|---|---|
| **Storybook / bedtime** | Third omniscient, past | "Up in the attic, where the rain always tapped, a girl named Mira found a light." | Fables, holiday, kids, cozy | *Lost and Found* (Jim Broadbent), *The Gruffalo* (Helena Bonham Carter), *Room on the Broom* (Simon Pegg) |
| **Deadpan literary narrator** | First or third, past | Calm, dry voice against strange images | Whimsy, satire, odd worlds | *The Lost Thing* (Tim Minchin), *The Man Who Planted Trees* (Christopher Plummer) |
| **Character memoir voice-over** | First, past | "That was the summer the lighthouse came back on." | Coming of age, emotional reveals | |
| **Inner monologue** | First, present | "Don't touch it. Don't touch it. …I'm touching it." | Comedy, suspense, a character alone | |
| **Nature documentary** | Third, present, hushed | "The young explorer approaches the trunk with great caution." | Comedy with animals or kids; contrast between grand voice and small stakes | |
| **Letter or diary** | First or second, read aloud | "Mira, if you've found this, the light is yours to keep." | Endings, reveals, family stories | |
| **Rhyming verse** | Third, past | "Up through the hatch where the old ladder creaks, / Mira went looking for what the house keeps." | Kids, read-aloud, holiday | *The Gruffalo* and *Room on the Broom* are adapted from verse picture books |
| **Storytime / confession** | First, past told as present | "Okay so I'm in my grandpa's attic, right, and the trunk starts glowing." | Reddit-style and personal-essay channels | Faceless storytime niche ([FluxNote](https://fluxnote.io/guides/storytime-youtube-channel-no-face-2026)) |
| **Essay voice-over** | Varies | Reflective commentary over images | Ideas, poetry, abstract visuals | *Total Pixel Space* (Runway AI Film Festival 2025 Grand Prix, voice-over led) |
| **Title cards / on-screen text** | Any | Words on screen, no voice | Silent-film tone, wordless films that need a line or two | *If Anything Happens I Love You* (its key words are a written message) |

**Tense.** Past tense gives storybook distance and reflection. Present tense gives urgency. A past-tense frame with a present-tense climax works well in voice-over.

## 4. Writing narration that works with pictures

1. **Don't say what we can see.** "Mira opened the trunk" over a shot of Mira opening the trunk wastes the line. Say what the picture can't show: thoughts, stakes, history, time passing. "Grandpa had locked it the year Grandma died."
2. **Narrate less than you think.** Let the turning point and the payoff play without words. Music and sound carry them, then one closing line lands.
3. **One sentence per clip.** Break lines at shot boundaries so each clip can be regenerated on its own.
4. **Budget the words.** About 2–3 words per second ([veo3ai voiceover guide](https://www.veo3ai.io/blog/veo-3-text-to-speech-voiceover-guide-2026)). Storybook pace is nearer 2, storytime nearer 3. An 8-second clip holds about 15–20 words. A narrated 60-second short is about 120–150 words once you leave room for silence. Overlong lines get rushed or cut off.
5. **Read it aloud against a timer** before you generate anything, every line in order: a line that is fine alone can sound odd after the one before it.
6. **Hook with the voice too.** In a faceless short, the first line does the job a face would ([FluxNote](https://fluxnote.io/guides/youtube-shorts-storytelling-format-2026)). Open on the strange or the dangerous, not on "Once upon a time".
7. **Choose the register, then compare whole versions.** How the narrator speaks (plain, warm, wry, rhyming) is the brief's **Narration register** line. Write 2 or 3 complete versions of the whole narration and let the user pick or mix; for a young children's film, make one rhyme. Never twist the word order to make a rhyme work.

## 5. Making the voice

| Option | How | Good for | Watch for |
|---|---|---|---|
| **A. Recorded narration** | Stage 4: the lines go in `01_story/narration.json`, `story-shorts narrate` records each one in the locked voice, and `story-shorts timing` turns the recordings into each shot's shortest length. The cut lays each line over its shot | Any narration, in any length of film | Takes are made with no voice (`No dialogue, no voice-over.`) so they don't fight the narration; their ambience stays and is lowered under each line |
| **B. Inside the take** | Omni speaks the line in the clip, from the shot's prompt | On-screen dialogue (`DLG`), and a character's sounds | The voice can change between clips. Omni uses preset voices steered by the prompt, with no voice upload (the camera skill's `google-flow-omni.md`). Matching descriptions "do not guarantee identity" ([Magic Hour](https://magichour.ai/blog/how-to-prompt-for-speaking-in-veo-3)) |
| **C. Wordless** | No voice. Music and sound effects in the edit | Wordless films | Ask for ambience only in each take |

**Recommended:** use **A** for narration and **B** only for lines a character says on screen.

Why A works: the narration is fixed before any picture exists, so its timing sets each shot's length, the Blender blocking lands its beats on the words, and a retake never changes the voice. One voice, chosen by audition, reads every line, and a line is re-recorded only when its words change.

## 6. Prompting voices inside a take (Omni)

These are for voices Omni makes inside a clip (option B). A shot that only carries recorded narration says `No dialogue, no voice-over.` in its prompt.

Lock every voice as a quoted paragraph (in `narrator.md` or `character.md`) and paste it word for word into every prompt. Keeping the description identical is the main consistency tool ([veo3ai](https://www.veo3ai.io/blog/veo-3-text-to-speech-voiceover-guide-2026)).

**Off-screen narrator inside the take (`VO`)**, only for a film that doesn't record its narration
```
VOICE: Voice-over from an off-screen narrator; no one on screen speaks.
The narrator says: <line>
Delivery: <tone, pace>. <locked narrator voice>.
```
In the shot itself, keep talking faces out: a wide shot, the character from behind, hands, an object, or a face with the mouth closed. An on-screen face invites the model to lip-sync the narrator onto it. Check every take for an accidental talking face.

**On-screen dialogue (`DLG`)**
```
VOICE: <Character>, facing the camera, says: <line>
Delivery: <tone, pace, emotion>. <locked character voice>.
```
Write the line with a colon and **no quotation marks**, and the delivery in its own sentence. Google advises this because quoted words can be drawn as text in the video ([Google Cloud best practices](https://docs.cloud.google.com/gemini-enterprise-agent-platform/models/video/best-practice)). Use one speaker per shot and add "no overlapping speakers" ([Magic Hour](https://magichour.ai/blog/how-to-prompt-for-speaking-in-veo-3), [veo3ai native audio](https://veo3ai.io/blog/veo-3-native-audio-prompt-guide-2026)).

**Inner monologue (`THOUGHT`)**
```
VOICE: <Character>'s inner voice is heard as a voice-over while her mouth stays closed. <Character> thinks: <line>
```
None of the guides we read documents this, so test it at 360p. If the mouth still moves, record it as narration (option A).

**Non-word sounds (`SOUND`):** `Mira gasps softly.` `A dog growls low, off-screen.` Describe them in the character file so they stay the same.

**Mix, in the prompt's SOUND line**
- Voice first: "voice forward and clear".
- Music under it: "very soft background music, low volume, no melody competing with the voice". Use "no music" if you'll add the score in the edit.
- One main sound effect and one ambient bed per clip. Time the effect to the action: "Add a soft thud exactly when the lid drops" ([veo3ai native audio](https://veo3ai.io/blog/veo-3-native-audio-prompt-guide-2026)).

**Text:** Omni adds on-screen text only when asked ([Roo Omni guide](https://roo.beehiiv.com/p/google-omni-prompting-guide-every-technique-that-actually-works)). Keep `ON-SCREEN TEXT: none` and add captions in the edit.

## 7. Matching narration to style and cast

- **Characters who can't lip-sync** (plush toys, felt puppets with stitched mouths, silhouettes, photoreal animals): narrate, or go wordless. See [`visual-styles.md`](visual-styles.md#choosing-a-style).
- **A first-person narrator who appears on screen** must sound like the character. Lock one voice in their `character.md` and use it for both.
- **A non-speaking character still needs a sound.** Lock their squeaks or growls so a shot doesn't give the dog a new voice.

## Sources
- [Veo 3 text-to-speech voiceover guide 2026, veo3ai.io](https://www.veo3ai.io/blog/veo-3-text-to-speech-voiceover-guide-2026)
- [Veo 3 native audio prompt guide 2026, veo3ai.io](https://veo3ai.io/blog/veo-3-native-audio-prompt-guide-2026)
- [Veo 3.1 dialogue prompts, Magic Hour](https://magichour.ai/blog/how-to-prompt-for-speaking-in-veo-3)
- [How to prompt for speaking and dialogue in Veo 3, FocalML](https://focalml.com/blog/how-to-prompt-for-speaking-and-dialogue-in-veo-3)
- [Google Omni prompting guide, Roo](https://roo.beehiiv.com/p/google-omni-prompting-guide-every-technique-that-actually-works)
- [YouTube Shorts storytelling format 2026, FluxNote](https://fluxnote.io/guides/youtube-shorts-storytelling-format-2026)
- [Storytime channel without a face 2026, FluxNote](https://fluxnote.io/guides/storytime-youtube-channel-no-face-2026)
- [The faceless creator playbook, OpusClip](https://www.opus.pro/blog/faceless-creator-playbook-2026)
- Film facts: see [`award-winning-shorts.md`](award-winning-shorts.md#sources).

These are third-party guides, mostly about Veo 3, not Google documentation for Omni. Test each phrase at 360p before relying on it.
