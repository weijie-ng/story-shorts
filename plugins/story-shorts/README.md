# story-shorts plugin

Make a short AI film by talking to Claude Code. The plugin adds:

- skills: `director` (the 14-stage workflow), `art-designer`, `camera`, `layout`, `editor`, `reviewer`,
  `storycraft`, `composition`, `transitions`, and fifteen Blender skills: six from scenario-labs
  (`scenario-blender-expert`, `scenario-blender-animation`, `scenario-blender-lighting-rendering`,
  `scenario-blender-blockout`, `scenario-blender-previs-storyboard`, `scenario-blender-rigging`) and nine from EL4CTEO
  (`blender-core`, `blender-animation`, `blender-character-rigging`, `blender-simulation`, `blender-rendering`,
  `blender-asset-qa`, `blender-scene-setup`, `blender-environment-kits`, `blender-geometry-nodes`);
- agents: `art-designer`, `camera`, `layout`, `editor`, `reviewer`;
- three routes for a shot: a Blender clay pass restyled by Omni, start frames, or, for photoreal films and films with real people, a textured Blender render that HappyWan edits;
- free checks and fixes: motion faults in the blocking, likeness of real people, prop sizes, an animatic of the whole film, masked frame repairs (with your own ComfyUI), clean-plate patches and edits in the cut;
- checks of look and light: the colour script (`02_references/style/colour-script.md`) and each shot's `mood` key, which `story-shorts prompts` warns about and `check-clip` and `check-cuts` read; the limits of the cut flags are provisional;
- advice on every video, image and narration prompt the film writes (the prompts sent to the review model are not read yet), printed before the call: video prompts by the family of the video model, image prompts by `refs`, `frames` and `prompts`, and narration lines and the locked voice by `narrate`; each rule is declared with its source, and none changes an exit code;
- grouped takes: when a video model's record says it can cut within a take, several shots can be one call (`"group"` in `shots.json`, `story-shorts shot G01`). The take is split back into one take per shot, and a group check compares the pieces. The caps (the record's `group_max_shots`, `group_min_shot_s` and `group_max_s`, and the cut finder's limits) are provisional until the live comparison in `tests/live/` has been run on real takes;
- a SessionStart hook that, in a film folder, tells Claude to load the director and run `story-shorts status`;
- a PreToolUse hook that, on Windows, refuses a shell command which starts Python with nothing to run: it would loop at
  full processor load until it is killed;
- the `story-shorts` command, put on PATH through `bin/`.

## Requirements

uv (the command runs through `uv run`; the first run installs the Python packages), ffmpeg with ffprobe, Blender 5.2
or newer, and a Gemini API key in the film folder's `.env` as `GEMINI_API_KEY=...`. A film that uses HappyWan or has a
`driver` shot also needs `OPENROUTER_API_KEY=...` there. Optional tools (cloudflared, ComfyUI, face models), their
licences and what leaves your machine are in the [repository README](../../README.md); a stylised film with invented
characters needs none of them.

## Use

```
/plugin marketplace add <path or URL of the repository>
/plugin install story-shorts@story-shorts
```

Choose user scope: project and local scope leave the plugin off in the film folder that `init` makes.

Start Claude Code in an empty folder and say "start a new film", or ask Claude to run `story-shorts init my-film`
(the command is on the PATH inside Claude Code only; for a plain terminal, `uv tool install ./plugins/story-shorts`
from a clone of the repository installs it, for the commands that don't need the bundled Blender skills). Put your key in `my-film/.env`, open `my-film` in Claude Code and say
"let's make a short". Run `story-shorts doctor` if something is missing, and `story-shorts <command> --help` for any
command.

Paid commands take `--dry-run`, which prints an estimate and spends nothing. Claude shows you the estimate and runs the
real command only after your yes.

The full guide (stages, costs, the optional live Blender connection, contributing) is in the
[repository README](../../README.md). Licences of bundled third-party material are in [CREDITS.md](CREDITS.md), and in the `CREDITS.md` of the
`composition` and `transitions` skills.
