# Transition catalogue

Each entry gives: what it is, what it signals, when not to use it, how often in a 30 to 90 s short, where it is built (and each role's job), and the AI-clip risk. Source tags are expanded in [sources.md](sources.md).

Roles: **camera** = camera agent (plans), **layout** = layout agent (Blender blocking and clay pass), **Omni** = the restyle of each clip, **editor** = ffmpeg assembly, **director** = main conversation.

Entries with an `Omni:` status line mark transitions that rely on Omni keeping blur, occlusion or a fast camera move through the restyle. These lines are kept only in this file. To update them, search the file for lines starting `- Omni:` and replace each with the result.

## Contents

- [Cuts](#cuts): hard cut, jump cut, smash cut, graphic match, match on action, idea match, cut on action, cutaway, insert, cross-cutting, J-cut, L-cut
- [Optical](#optical): dissolve, dip to black, dip to white, dip to colour, wipe, iris, split screen
- [In-camera](#in-camera): whip pan, foreground wipe, push into darkness or texture, pull-out reveal, rack focus, defocus transition, light flare or flash, tilt to sky and back, passing through a window, door or object, dolly zoom
- [Sound](#sound): sound bridge, pre-lap, match sound
- [Digital (use rarely)](#digital-use-rarely): morph, speed ramp, glitch

Budget terms: "quiet" joins do not count against the cap in SKILL.md; "visible" joins do.

---

## Cuts

### Hard cut
- **What:** the last frame of A is followed at once by the first frame of B.
- **Signals:** nothing; it is the unmarked default, so it implies same time and place unless the picture and narration say otherwise. [TB, VM]
- **Not when:** the cut would expose a lighting, scale or wardrobe drift between clips and nothing covers it; or a same-framing time jump with no narration (it reads as a glitch).
- **Budget:** quiet. Unlimited. Most joins in a short should be this.
- **Built:** edit. Camera writes `hard cut` explicitly. Layout leaves handles. Editor trims on a beat of the action or the narration.
- **AI risk:** two clips restyled separately can differ slightly in light, colour and size (Omni also enlarges chained input frames a little). Handle: cut on motion or a sound, choose an angle change of 30 degrees or more with a size change so the viewer reads a new shot, not a drift; if it still shows, use the routes in [mismatch-routes.md](mismatch-routes.md).

### Jump cut
- **What:** two takes of the same subject and framing joined, so the subject jumps. [SB]
- **Signals:** time passing, impatience, nervous energy, a deliberately raw or comic feel.
- **Not when:** the clips are meant to read as one continuous action; the jump will look like a generation error.
- **Budget:** visible. Once, or as a short run (a sequence of three to five) that is the style.
- **Built:** across two clips and in the edit. Camera plans same-framing pairs. Layout keeps the framing identical. Editor trims the gap.
- **AI risk:** two separate restyles of the same framing will differ in small details, which makes the jump look like a bug, not a style. Handle: only use inside a deliberate, announced run; keep the two clips short; otherwise change the size or angle (a normal cut).

### Smash cut
- **What:** an abrupt cut between two shots of very different energy, volume or mood. [ADO, Backstage]
- **Signals:** shock, a punchline, irony, a reversal (calm to violent, boast to failure).
- **Not when:** no setup comes before it; the shock lands on nothing. Not twice, because the second one is expected.
- **Budget:** visible. At most once in 30 to 60 s, twice in 90 s.
- **Built:** edit, with sound. Camera plans the contrast (quiet wide into loud close). Editor cuts sound and picture together, often with a hard stop or hard start of audio. Director sets the narration silence before it.
- **AI risk:** low; a big contrast hides small drift. Omni fades each clip's own sound in over about 0.75 s, so do not rely on the loud clip's own audio for the hit: add the impact as a separate effect that starts on the cut.

### Graphic match (match cut)
- **What:** A ends on a shape, colour, line or composition that B opens on. [SB]
- **Signals:** a visual rhyme; time passing; a metaphor that two things are alike.
- **Not when:** the viewer needs a plain factual boundary and the match implies a false equivalence. [GMS] Not when the two shapes are close but not close enough; a near-miss reads as an error.
- **Budget:** visible. One or two per film; the best one is the one the film is built around.
- **Built:** across two clips. Camera plans the pair, with the matched element named and its target screen position, size and motion. Layout blocks both clips from one shared placement and gives the matched element its own colour or grey. Omni restyles each alone. Editor hard-cuts on the frame where the shapes coincide, or uses a very short dissolve if time has passed. Both are checked side by side.
- **AI risk:** high. The match element can differ in size, edge softness, colour or position after two separate restyles. Handle: chain B from A's last frame when the pipeline allows; plan for a near match; check shape, centre, size (within a few percent) and brightness; nudge one clip with `edit.reframe`; fall back to the hide or separate route.

### Match on action
- **What:** A cut during a movement, with the movement continuing in B at a new place, time or angle. [SB, M]
- **Signals:** continuity of motion across a change of place or time; momentum.
- **Not when:** the direction or speed of the action changes at the cut; the cut then looks like a mistake.
- **Budget:** quiet when within one scene; visible when it jumps place or time.
- **Built:** across two clips. Camera plans the same action, direction and speed for the end of A and the start of B. Layout blocks the same movement and screen direction in both clips. Editor cuts on the movement, on a frame where the action overlaps.
- **AI risk:** medium. Motion speed and pose may differ after separate restyles. Handle: choose a simple, large action (a step, a swing, a turn); cut early in the movement; keep the limb or prop the same colour in both.

### Idea match (conceptual match)
- **What:** A and B are linked by meaning, not shape or movement (a wedding then a funeral; an empty chair then a full one). [SB, Block: contrast and affinity]
- **Signals:** theme, irony, a comparison the viewer makes for themselves.
- **Not when:** the link needs explaining; the narration is already saying it (the picture then repeats the line and adds nothing). [GMS]
- **Budget:** visible. One or two per film.
- **Built:** across two clips plus narration. Director places the idea in the script so that the narration does not name it. Camera pairs the shots by size and screen position so the eye reads the contrast. Editor cuts hard.
- **AI risk:** low to medium; the pair is meaning, so exact pixels matter less. Keep the same character look in both, or the viewer thinks it is a different person.

### Cut on action
- **What:** a cut placed in the middle of a movement so the movement hides the cut (a door pushed, a head turned). [SB, M]
- **Signals:** nothing; it keeps flow within a scene.
- **Not when:** the action in B is not the continuation of A (a different speed, direction or pose).
- **Budget:** quiet. Unlimited.
- **Built:** across two clips. Camera plans an action that runs through the cut. Layout blocks the same movement for the end of A and the start of B. Editor cuts on the movement.
- **AI risk:** medium; see match on action.

### Cutaway
- **What:** a brief shot of something outside the main action, then back. [SB]
- **Signals:** context, a reaction, a pause; it also gives the edit room to compress time.
- **Not when:** it is filler that adds no meaning. [GMS]
- **Budget:** quiet. One per scene at most.
- **Built:** edit, planned in the camera plan. Camera adds the cutaway shot (or an existing shot is reused). Editor places it over a join that needs cover.
- **AI risk:** low, and it is the cleanest way to hide a drift (the hide route). The cutaway must be a place that belongs to the scene.

### Insert
- **What:** a close shot of a detail (a hand, a note, a clock) inside a scene. [SB]
- **Signals:** "look at this"; a plot-relevant object.
- **Not when:** the detail is not clear at phone size.
- **Budget:** quiet. As the story needs.
- **Built:** across two clips. Camera plans the size jump. Layout blocks the insert with the object in the same position and the same colour or grey as in the wide. Editor cuts in.
- **AI risk:** medium; the object can change colour or shape between the wide and the insert. Handle: give the object a reference attached to the insert clip.

### Cross-cutting (parallel action)
- **What:** alternating between two events that happen at once. [SB]
- **Signals:** "meanwhile"; building tension towards a meeting or a collision.
- **Not when:** the two lines are not clearly different (location, colour, direction); in a short the viewer cannot hold more than two lines.
- **Budget:** quiet joins, but a sequence of more than four swaps in 30 s is too busy.
- **Built:** camera plans two clear visual keys (a colour, a screen direction), so the viewer can tell the lines apart. Layout builds each line in its own space and light. Editor sets the rhythm, speeding up as the lines converge.
- **AI risk:** medium; two lines look alike after restyling if the keys are weak. Handle: give each line a different dominant colour and direction in the clay pass.

### J-cut
- **What:** B's sound starts before B's picture. The sound leads, the picture follows. [SB, NFS]
- **Signals:** continuity of thought, anticipation; the next place is heard before it is seen.
- **Not when:** the early sound is confusing (it plays under a tense moment in A and spoils it).
- **Budget:** quiet. Use freely on narrated jumps.
- **Built:** edit and sound. Director confirms the narration lines so one can start early. For a narration line, the director moves it (`offset_s`); the editor moves B's ambience or effects back by 0.3 to 1 s.
- **AI risk:** low. Omni fades a clip's sound in over about 0.75 s, so lift the sound from a handle or from a separate bed rather than from the start of B's own audio.

### L-cut
- **What:** A's sound continues over B's picture. The picture leads, the sound follows. [SB, NFS]
- **Signals:** lingering thought, a reaction, a carried emotion.
- **Not when:** the carried sound clashes with B's picture in a way no one intended.
- **Budget:** quiet. Use freely.
- **Built:** edit and sound. Editor extends A's narration or sound over the first 0.3 to 1 s of B. The smooth cut already carries the outgoing sound for 0.75 s under Omni's fade-in; ask the user to listen at the join.
- **AI risk:** low. A sound the picture does not show can be heard after the cut and may be dropped if a louder sound sits in the handle; ask the user to listen at the join.

---

## Optical

### Dissolve (cross-fade)
- **What:** A fades out as B fades in, overlapping for 0.5 to 1 s. [TB, VM]
- **Signals:** time or place has shifted inside one flow of action; a softer break than a cut. [VM] Also memory, comparison, a lyrical mood. A ripple dissolve signals a flashback. [SB]
- **Not when:** a hard cut would do; a dissolve between every shot is a slideshow. Not on a beat of action or comedy. Not over a narration line start.
- **Budget:** visible. Two or three in 60 s; none if the film is action.
- **Built:** edit. Camera plans a held last second and first second, and clears the join of narration at stage 5 (the outgoing `dur` at least its last line's end plus D, the incoming first `offset_s` at least D). The cut builds it from `edit.dissolve_s` on the incoming shot (`story-shorts:editor`, stage 12), and the editor checks the join there; each dissolve shortens the film by its own length.
- **AI risk:** low, and a dissolve is the cheapest fix for a same-framing time jump. Mid-dissolve, two frames overlap; keep the overlap short so that a clip mismatch does not look ghosted for long.

### Fade or dip to black
- **What:** the picture fades to black, then B fades up from black (a fade-out and fade-in pair). [TB, VM]
- **Signals:** a big break: end of a chapter, a long time jump, the end of the film. [VM] "The dissolve is a new paragraph, the fade a new chapter." [TB via Videomaker]
- **Not when:** the story has not reached a chapter break; in a 30 s piece a dip kills the pace.
- **Budget:** visible. One or two per film, always at the main turn or the end.
- **Built:** edit. Editor builds a dip of 0.4 to 1 s per half. The narration pause is planned at stage 5, as for a dissolve; the director plans a music dip. Camera makes B's first second held and clean.
- **AI risk:** very low; a dip hides any drift. Cost: it spends a lot of the pace.

### Dip to white
- **What:** the picture fades to white and back. Also called a wash.
- **Signals:** a flash of light, a dream, a memory, a faint, an ascension, a blinding moment. [SB: wash]
- **Not when:** the light has no cause in the story; it reads as a flicker.
- **Budget:** visible. Once.
- **Built:** edit; may be motivated in Blender (a bright light source filling the frame at the end of A).
- **AI risk:** very low. White hides drift. Keep it short (3 to 12 frames) for a flash, longer for a wash.

### Dip to colour
- **What:** the picture fades into a flat colour and out into B.
- **Signals:** a mood or an emotional shift tied to the colour (red for anger or danger, blue for cold, a colour linked to a character).
- **Not when:** the colour has not been set up earlier in the film; it then means nothing.
- **Budget:** visible. Once; it needs the colour script to have set it up.
- **Built:** edit. Editor builds the dip in the colour of the mood key image of the shot it dips into (`style/colour-script/<key>.png`).
- **AI risk:** very low.

### Wipe
- **What:** B replaces A with a moving edge or shape. [VM, SB]
- **Signals:** an honest, visible gap in time or place; with a graphic look it signals a retro or comic style. It draws attention to itself. [VM]
- **Not when:** the film is not stylised; a wipe in a realistic piece looks like a template. Not mixed with other families.
- **Budget:** visible. Once or twice, only if the film's family is optical or graphic.
- **Built:** edit. Camera plans the wipe direction to follow the story's movement (in 9:16, vertical wipes travel more of the frame than horizontal ones). Editor builds it with an ffmpeg wipe; the wipe edge runs with the motion in A.
- **AI risk:** low. A wipe also hides a mismatch because the viewer watches the edge.

### Iris
- **What:** the picture closes or opens to a circle. [SB]
- **Signals:** a period or comic-book flavour; a focus on one object; the end of a bit; can break the fourth wall.
- **Not when:** the film is not deliberately retro or playful.
- **Budget:** visible. Once; at an opening or ending.
- **Built:** edit. Editor draws a mask centred on the subject; in a 2.39:1 letterbox the iris closes against the letterbox bars, not the full frame.
- **AI risk:** very low; it is a mask over finished clips.

### Split screen
- **What:** two or more shots shown in the frame at once. [PremiumBeat]
- **Signals:** simultaneity, comparison, a call between two places.
- **Not when:** vertical 9:16, where each panel becomes tiny and the small details are lost.
- **Budget:** visible. Once.
- **Built:** edit, with each panel framed for its cell by the camera and layout.
- **AI risk:** medium. Panels show two restyles side by side, so a look mismatch is obvious. Handle: use panels from one scene, and keep the colour script identical.

---

## In-camera

### Whip pan
- **What:** a very fast pan that blurs the picture, usually joining two shots. [SB, EFAP]
- **Signals:** energy, a location change, a time jump, a quick look elsewhere. [SB]
- **Not when:** the film is slow and quiet; in 9:16 a horizontal whip has little travel, so use a vertical one.
- **Budget:** visible. At most once or twice per film; a whip pan is a signature, not a connector.
- **Built:** two places. In the shot: camera plans the whip direction and speed; the clay render forces motion blur off, so layout animates a fast pan ending on a clean frame, and starts the next clip with a matching fast move in the same screen direction. In the edit: the editor cuts between the two fast moves and builds the blur, a directional blur on the last frames of A and the first of B. If the in-shot moves fail, the editor can build the whole whip in the edit: a hard cut with that directional blur.
- **AI risk:** high. A restyle may invent detail in the fast move; the blur is built in the edit. Handle: build the edit-side whip as the fallback, which does not depend on Omni.
- Omni: untested. Test it on one short 360p clay clip before a film relies on it.

### Foreground wipe (natural wipe)
- **What:** an object in the world passes in front of the lens and covers the frame; the cut happens behind it. [HFS, Videomaker, PremiumBeat]
- **Signals:** a smooth change of time or place, a hidden cut. It does not call attention to itself.
- **Not when:** the object has no reason to pass the camera; a dark coat crossing the frame once is a convention, but a random pillar is a trick.
- **Budget:** visible. One or two per film.
- **Built:** in the shot and across clips. Camera plans the occluder (who or what) and the direction of travel. Layout builds the occluder as its own flat colour or grey, crossing the lens in A, and starts B with a matching occluder crossing out, with the same direction, brightness and shape. The shorter the cover, the better. [Videomaker] Editor cuts while the frame is covered.
- **AI risk:** high. Omni may restyle the occluder differently in each clip, change its colour or its edge, or lose it. Handle: check that the occluder is the same colour in the last frame of A and the first of B; if not, use a dip or a hard cut.
- Omni: partly kept (tested on one 5 s clay clip, 360p). Timing and direction carried: the occluder crossed on the clay's frames, about 3 frames late. Full-frame cover did not: Omni redrew the occluder with a flared, branching shape, peak cover 82% against 100% in the clay, and it entered earlier than in the clay. So never cut on an in-shot cover alone. Make the occluder much wider than the frame, flat-edged, a colour or grey nothing else uses, name "fills the whole frame, no gaps" in the prompt, and finish the cover with a dip or an edit-built wipe at the peak frame.

### Push into darkness or texture, and out of it
- **What:** the camera moves into a dark surface (a coat, a doorway, a shadow) or a texture, filling the frame, and the next shot emerges from a similar surface. [NFS: iconic invisible cuts]
- **Signals:** a hidden cut; a continuous feel across a place or time change; a descent into a mind or a memory.
- **Not when:** the surfaces are not close in colour; the cut then jumps.
- **Budget:** visible. One or two per film.
- **Built:** in the shot and across clips. Camera plans the move and the two surfaces as a pair. Layout builds both clips with the surface filling the frame at the end of A and at the start of B in the same colour or grey, and moves the camera away from it in B. Editor cuts at the darkest frame.
- **AI risk:** medium to high. Omni may relight the dark surface or show a texture that differs between the clips. Handle: hold the full-dark frame for 3 to 6 frames so a dip is available as the fallback.
- Omni: untested. Test it on one short 360p clay clip before a film relies on it.

### Pull-out reveal
- **What:** the camera pulls back (or the framing opens) and a new fact appears in the frame.
- **Signals:** a reveal, a change of scale, a joke ("it was a toy all along"), a transition to a wide establishing shot of a new place.
- **Not when:** the reveal is already known; the pull-back then just delays.
- **Budget:** visible. Once or twice.
- **Built:** in the shot, with a cut. Camera plans the start size and the reveal. Layout blocks the move with a clean end frame that works as B's establishing look. Editor times it to the narration.
- **AI risk:** medium. Omni can add or lose detail at the edge of a widening frame. Handle: keep the reveal subject large and simple; a slow move is more reliable than a fast one.

### Rack focus
- **What:** the sharp plane shifts from one subject to another in the same shot. [SB, NFS]
- **Signals:** attention moves; a connection between two things; a reveal in the background. Used for a transition when a blur-out in A resolves into a different, sharp B.
- **Not when:** the depth of field is not shallow; the effect is lost. Not as a general connector.
- **Budget:** visible. Once or twice.
- **Built:** in the shot. Camera plans which two subjects and why. Layout builds the focus pull in Blender with a defined depth of field; the clay pass shows the blur. Omni restyles the clip.
- **AI risk:** high. Restyling can flatten depth of field or re-sharpen the blurred subject. Handle: if it fails, cut between two clips, one focused on each subject, which gives the same attention shift.
- Omni: kept (tested on one 5 s clay clip, 360p). The focus pull carried: the far subject was soft at the start and sharp at the end, the near object the reverse, and the crossover landed about 0.3 s earlier than in the clay. Render the clay with EEVEE depth of field: Workbench depth of field does not render headless. Make the blur strong enough to read at 360p, and name the pull in the prompt.

### Defocus transition
- **What:** the picture blurs fully out of focus, and B resolves from blur. [SB: defocus]
- **Signals:** a dream, a faint, a drugged or dazed state, a memory.
- **Not when:** there is no altered state to justify it.
- **Budget:** visible. Once.
- **Built:** in the shot and the edit. Layout builds the blur in the clay pass for A and B (a blur-in at the start of B). The edit can build it too (a blur applied to the last frames of A, with a dissolve).
- **AI risk:** high in the shot (Omni may sharpen). Low in the edit. Handle: prefer the edit-built version.
- Omni: untested. Test it on one short 360p clay clip before a film relies on it.

### Light flare or flash
- **What:** a burst of light fills or washes the frame, and the next shot starts. [SB: wash]
- **Signals:** an explosion, a camera flash, a sudden realisation, a magic moment.
- **Not when:** there is no light source; it looks like a glitch.
- **Budget:** visible. Once or twice.
- **Built:** edit (a 3 to 8 frame white flash on the cut), motivated in the shot by a bright source (layout), with a sound hit (editor).
- **AI risk:** low in the edit. A flash hides a mismatch well.

### Tilt to sky and back
- **What:** the camera tilts up to the sky at the end of A, and tilts down from the sky into B.
- **Signals:** a time passage (day to night), a place change, a breath of space between scenes.
- **Not when:** the sky is not a shared element; the two skies must be similar in colour and brightness, or the cut is obvious.
- **Budget:** visible. Once.
- **Built:** in the shot and across two clips. Camera plans the sky frame as a pair. Layout blocks two tilts with the sky as one flat colour or grey in both. Editor cuts on the empty sky frame, which can carry a dissolve for a time jump.
- **AI risk:** medium to high. The sky restyle may differ in colour and cloud shape between clips. A fast tilt may smear. Handle: a slow tilt; allow the cut or dissolve to hide a change in sky.
- Omni: untested. Test it on one short 360p clay clip before a film relies on it.

### Camera passing through a window, door or object
- **What:** the camera moves through an opening or an object and arrives in a new place or time.
- **Signals:** a move into another space (a different place or time), a descent into a scene.
- **Not when:** the opening has no story link (a random window).
- **Budget:** visible. Once.
- **Built:** in the shot and across clips. Camera plans the opening and its shape. Layout blocks the move with the opening in one flat colour or grey, with the camera passing its edge, and starts B from a matching opening. Editor cuts as the opening fills the frame.
- **AI risk:** high. Omni can fill the opening with the wrong space or redraw its edge. Handle: block the opening as a dark or bright frame fill so the cut can happen at a clean frame.
- Omni: untested. Test it on one short 360p clay clip before a film relies on it.

### Dolly zoom
- **What:** the camera moves one way while the lens zooms the other, keeping the subject size while the background stretches. [Wikipedia, ADO]
- **Signals:** a realisation, shock, unease, a feeling that the world has shifted.
- **Not when:** the moment is not a shock; it is a famous effect and reads as a quotation.
- **Budget:** visible. Once per film, at most.
- **Built:** in the shot. Camera plans it; layout builds it in Blender with a camera dolly and a lens change; it needs a clean, simple background to show the stretch.
- **AI risk:** high. Omni tends to flatten the perspective change and may read the effect as a zoom. Handle: a short shot; accept the result as a push-in if it does not hold.
- Omni: untested. Test it on one short 360p clay clip before a film relies on it.

---

## Sound

### Sound bridge
- **What:** a sound (music, an effect, a voice, ambience) carries across a cut and ties two shots. [SB, NFS]
- **Signals:** continuity between scenes, softened breaks, intrigue.
- **Not when:** the sound belongs to the place of A and has no reason to be in B.
- **Budget:** quiet. Use freely.
- **Built:** sound. Director confirms the narration and music. Editor places the bed across the cut with a crossfade.
- **AI risk:** low. It hides a visual mismatch well and does not depend on Omni; Omni's own clip audio fades in over 0.75 s, so lay a separate bed under the join.

### Pre-lap
- **What:** sound from the next scene starts before its picture, during the previous one. [NFS pre-lap]
- **Signals:** continuity, suspense (hearing before seeing), a thematic link; it works between scenes. [NFS]
- **Not when:** the sound is too loud or odd for A's moment.
- **Budget:** quiet. Use for a place change.
- **Built:** sound. The same as a J-cut, between scenes. The editor places B's ambience or narration under the last 0.5 to 2 s of A.
- **AI risk:** low.

### Match sound
- **What:** one sound is shared by both shots (a scream becomes a whistle, a ringing phone becomes an alarm), so the sound makes the join. [SB: sound bridge types]
- **Signals:** a link in meaning or a joke; it can make a hard cut between very different places feel smooth.
- **Not when:** the two sounds are not alike enough; it sounds like a mistake.
- **Budget:** visible if the viewer notices it; once or twice.
- **Built:** sound, planned in the script. Director writes the pair into the story; editor builds the overlap, with a short crossfade.
- **AI risk:** low. Sound effects can be added by the editor, so Omni does not need to produce both.

---

## Digital (use rarely)

Use rarely. These carry the look of a template, and in AI video they are tempting because they hide weak joins. [GMS: overuse feels evasive] Limit to one of them per film, and only if the film's family is digital or graphic.

### Morph
- **What:** one image changes into another by a computed blend. [SB]
- **Signals:** a transformation (a character becoming a creature, ageing).
- **Not when:** the change is not literal in the story.
- **Budget:** visible. Once.
- **Built:** edit, from two clips or two stills; or a single Omni clip generated from a start frame and an end frame.
- **AI risk:** high. Morphs of two restyled clips look uncanny. Handle: prefer a match cut or a dissolve.

### Speed ramp
- **What:** playback speed changes within one clip (slow into fast, or the reverse).
- **Signals:** emphasis, an impact moment, energy. [CineD]
- **Not when:** there is no impact; a ramp with no reason is noise. [CineD, Insta360]
- **Budget:** visible. Once or twice; only in action pieces.
- **Built:** edit, on a clip planned for it. Camera plans a move that survives speed changes. Editor ramps it in ffmpeg; the sound is not stretched.
- **AI risk:** medium. Speeding up a clip makes Omni's motion look fast and jittery; slowing it makes it stutter. Handle: small ramps; interpolate frames.

### Glitch
- **What:** deliberate digital breaking of the picture (blocks, colour splits, jumps).
- **Signals:** a broken signal, a system fault, a technological or unstable mood.
- **Not when:** the film's world has no screens or machines; it then reads as a file error.
- **Budget:** visible. Once.
- **Built:** edit. Editor adds the effect over 4 to 12 frames at the cut.
- **AI risk:** low, and the effect hides a mismatch. But a glitch can look like a generation failure; only use it when the story is about a fault. [GMS: motivate it]
