# Shot List

Stage 5. State the total length and shot count here. The camera turns this list into `05_prompts/shots.json`, the machine-readable version that sets the film's order, and the camera plan, `05_prompts/camera-plan.md`.

- **Shot:** `S01`, `S02` and so on; a shot inserted later takes a suffix (`S03a`).
- **Dur:** whole seconds, <!-- models:begin restyle-clip-length -->3 to 15 s<!-- models:end restyle-clip-length --> (<!-- models:begin two-frame-length gemini-omni-1.2-flash -->3 to 10 s<!-- models:end two-frame-length gemini-omni-1.2-flash --> for a `frames` shot with both a start and an end frame; <!-- models:begin clip-length alibaba/happywan -->2 to 45 s<!-- models:end clip-length alibaba/happywan --> for a `driver` shot). A narrated shot runs at least its `min_s` from `01_story/timing.json` (narrated films); a wordless shot takes its length from the pacing budget.
- **Route:** `blender` (the default: a Blender clay pass restyled by Omni) for every shot that moves; `frames` (start frames) for walks and other travel on legs, still shots, close details and relit time-lapses; `driver` (a textured Blender render that a video model edits into footage) for a photoreal or mixed film, or one with real people, where a shot's faces or props must match. Such a film also gives every shot a `route` and a `route_reason` in `shots.json`, or `prompts`, `shot` and `edit` refuse.
- **Voice:** the narration line ids (`N01`), or the script's type (`DLG`, `SOUND`, `NONE`).
- **Camera:** size, angle and move in plain words.
- **Transition:** into the next shot, planned with `story-shorts:transitions`. Write `hard cut` when it is one; any other names its reason and who builds it.
- **Status:** where the shot is (clay or driver approved, keeper picked, and so on).

| Shot | Dur | Route | Location | Action | Voice | Camera | Transition | Sound | Status |
|---|---|---|---|---|---|---|---|---|---|
| S01 | | blender | | | | | hard cut | | todo |

## Notes
Film-wide rules for the clip check (`continuity_rules` in `shots.json`): sizes, the only colours allowed for an accent, things that must never appear.
