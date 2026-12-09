# Colour script: <NAME>

Copy this file to `02_references/style/colour-script.md`. The director fills the Plan table at stage 5. The art designer words each key and makes its image at stage 7. The base look is in `style.md`. A key only changes it.
`shots.json` reads the quoted (`>`) text under each key heading through a variable, so keep the `>` and fill in every `<placeholder>`.

## Plan
One row per colour mood, in film order. A row starts at a shot and holds until the next row. A 60 to 90 s short needs 2 to 4 keys.

- `From`: the shot where the row starts.
- `Key`: the key's name, in lower case with `-` between words. It is also the `### <key>` heading under `## Keys`.
- `Move`: `start` for the first row. `hold` for the same key as the row before, restated (for example at a new scene that keeps the grade). `change` for a different key from the row before.
- `Reason`: required for a `change`, blank otherwise. One of:
  - `place`: a new place;
  - `time`: a new time of day;
  - `weather`: new weather;
  - `turn`: a story turning point (warm, then cold and dark at the low point, then warm again);
  - `reality`: a different reality (a flashback, a dream, a memory);
  - `inner`: a change in a character's inner state that the film wants felt.

A change falls at a scene or beat boundary. A change of place or time falls at a scene boundary.
Inside a scene, a change comes from a light in the story (a lamp switched off, the sun setting). Write it as a light state in `location.md`, not as a key.

| From | Key | Move | Reason |
|---|---|---|---|
| S0_ | <key> | start | |

## Keys
One heading for each key named in the table. One quoted paragraph under each: the grade on top of the base look, in positive wording (say the grade you want, not what to avoid). Add the key's `MOOD_<KEY>` variable to `refs.json` only once its paragraph is filled in and approved. The key's image is `02_references/style/colour-script/<key>.png`.

### <key>
> <the key's grade: colour temperature, contrast, black level, saturation, grain, and how it differs from the base look>
