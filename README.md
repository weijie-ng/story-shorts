# story-shorts

A Claude Code plugin for making a short AI film, vertical (9:16) or widescreen (16:9), by talking to Claude. You say
"let's make a short" and the **director** skill walks you through the story, the look, the narration, the references,
the Blender blocking, the takes and the cut. Four crew agents (art designer, camera, layout, editor) and a reviewer do
the specialist work. The bundled `story-shorts` command does the paid and file-heavy parts: image and video generation
with Gemini, headless Blender renders, continuity checks and the rough cut.

## Install

You need:

- [Claude Code](https://claude.com/claude-code)
- [uv](https://docs.astral.sh/uv/getting-started/installation/) (Windows: `winget install astral-sh.uv`; macOS: `brew install uv`; Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`). The `story-shorts` command runs through `uv run`, and the first run installs its Python dependencies.
- [ffmpeg](https://ffmpeg.org/) with `ffprobe` on your PATH (Windows: `winget install Gyan.FFmpeg`; macOS: `brew install ffmpeg`; Linux: `sudo apt install ffmpeg`)
- [Blender](https://www.blender.org/download/) 5.2 or newer (run headless; no add-on needed). On Linux, put `blender` on your PATH or set `[blender] path` in the film's `story-shorts.toml`: there is no standard install folder to look in.
- A Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey)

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

## Your first film

The `story-shorts` command is on the PATH only inside Claude Code (the plugin adds it for Claude's Bash tool); it is
not a command in your own terminal. The same goes for `story-shorts-python`, which runs helper Python in the plugin's environment. Start Claude Code in the folder where you want the film to live and ask Claude to
run `story-shorts init my-film` (add `--with-example` for a small finished example film, `--title` to set the
title); "start a new film" works too. `init` creates the `my-film` folder inside it.

If you prefer a terminal, `uv tool install ./plugins/story-shorts` from a clone of this repository
(`git clone https://github.com/weijie-ng/story-shorts`) installs the same command for your shell (run `uv tool update-shell` once if the shell can't find it). That copy is for the commands
that don't need the bundled Blender skills: `story-shorts blender run` scripts that import their `bx_*` helpers work
only through the plugin.

Before the first session, put your Gemini key (from Google AI Studio) in the film folder's `.env`: copy
`.env.example`, which `init` writes, to `.env` (`.gitignore` already leaves `.env` out) and fill in:

```
GEMINI_API_KEY=your-key-here
```

Never commit a real key. Then open the `my-film` folder in Claude Code and say "let's make a short". At stage 0 the
director runs `story-shorts doctor` (checks uv, ffmpeg, Blender, the Python packages and the key; run it again when
something on the machine changes), and each session starts with `story-shorts status` (shows the stage you are at).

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

Each shot takes one of two routes: `blender` (block the shot in 3D, render a lit, value-coded clay pass, restyle it
with Omni) or `frames` (generate start and end frames, then a clip). Details are in the
[director skill](plugins/story-shorts/skills/director/SKILL.md).

## What it costs

Nothing paid runs without your yes. Every paid command (`refs`, `frames`, `shot`, `edit`, `narrate`, `check-clip`,
`check-cuts --listen`) takes `--dry-run`: it prints the planned calls and "Estimate (not a quote)" and spends
nothing. The director shows you that estimate and runs the real command only after you agree. Prices come from
`story-shorts.toml`; spend is logged in `.story-shorts/spend.jsonl`. Video tops out at 720p, so test shots at 360p
and make the keeper at 720p. Blender work, clay renders and cuts are free.

To cap the whole film, add `[budget]` with `cap_usd = 25.00` to `story-shorts.toml`. Each paid call is then refused
before it is made when it would take the spend past the cap, counting calls that are still running, and `--dry-run`
says whether the run fits. With no cap set, nothing changes. Flow credits (the `gflow` backend) are not counted.

## Optional: live Blender connection

The plugin works through headless Blender and needs nothing more. If you also want Claude to see and drive a Blender
window you have open, install the official Blender Lab MCP extension in Blender, start its server, and add its
client to Claude Code:

```
claude mcp add blender -- uvx --from "git+https://projects.blender.org/lab/blender_mcp.git#subdirectory=mcp" blender-mcp
```

On Windows, git needs `git config --global core.longpaths true` first, or the clone can fail on long paths.
The plugin does not ship this connection.

## Other options

- `backend = "gflow"` in `story-shorts.toml` drives Google Flow through the third-party `gflow` tool instead of the
  API. It is unofficial and not tested in CI; most people should stay on the default `api`.
- Films made with story-shorts 0.1 can be moved to the new stage table; the director skill has the steps.

## Contributing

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

The vendored Blender skills (MIT, scenario-labs), the adapted storycraft skill (MIT, Matthew Blode) and the hook
wrapper (MIT, from the superpowers plugin) are credited with their licences in
[plugins/story-shorts/CREDITS.md](plugins/story-shorts/CREDITS.md). The composition skill's sources (timtsung,
iart-ai) and the transitions skill's (calesthio) are credited in
[skills/composition/CREDITS.md](plugins/story-shorts/skills/composition/CREDITS.md) and
[skills/transitions/CREDITS.md](plugins/story-shorts/skills/transitions/CREDITS.md).
