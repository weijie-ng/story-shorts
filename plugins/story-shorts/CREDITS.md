# Credits

The `composition` and `transitions` skills credit their sources (timtsung, iart-ai; calesthio) in
[skills/composition/CREDITS.md](skills/composition/CREDITS.md) and
[skills/transitions/CREDITS.md](skills/transitions/CREDITS.md).

## hooks/run-hook.cmd

Copied from the superpowers plugin (https://github.com/obra/superpowers), MIT licence.

MIT License

Copyright (c) 2025 Jesse Vincent

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## skills/scenario-blender-expert, scenario-blender-animation, scenario-blender-lighting-rendering, scenario-blender-blockout, scenario-blender-previs-storyboard, scenario-blender-rigging; skills/camera/references/happywan-prompting.md

Copied unchanged from https://github.com/scenario-labs/skills (path `skills/dcc/blender/`) at commit
`b1354d7893b63bc0667f6b4bcae0f0ee1eaac99d`, MIT licence. The six folders must stay side by side under
these names, because the specialist scripts import the lead skill's `bx_*` scripts.

The skills that were ported were themselves ported from
[edemaistre/blender-expert-skills](https://github.com/edemaistre/blender-expert-skills) (v0.1), as the
scenario-labs Blender README credits. That repository has no licence file (the GitHub API reports its `license` as
null, checked 2026-11-30); scenario-labs ships the port under the MIT licence below.

`scenario-blender-blockout` was written for scenario-labs on 2026-10-16, not ported from that repository (upstream's provenance note, `skills/dcc/blender/README.md`).

What `skills/camera/references/happywan-prompting.md` says about facing and travel, figures and props lost in long takes
and a blockout as a video reference includes findings reworded from the same repository (path
`skills/scenario-happywan-films`) at commit `208936255772598e9e64f83a5f6873ea882c474f`, under the same licence.

MIT License

Copyright (c) 2026 Scenario Inc.

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## skills/blender-core, blender-animation, blender-character-rigging, blender-simulation, blender-rendering, blender-asset-qa, blender-scene-setup, blender-environment-kits, blender-geometry-nodes

Copied unchanged from https://github.com/EL4CTEO/blender-skills (path `skills/`), release 1.4.2, commit
`9e2c3aa216bafc7561287b1dcd3a40a09e69f508`, MIT licence, with one change: `blender-core/scripts/run_in_blender.py` ends
its Blender when the command ends (`TETHER`, `run_captured`). Each `SKILL.md` says version 1.2.0. The nine
`scripts/_bpyx.py` files are one shared module, copied into each skill so that every folder runs on its own.

MIT License

Copyright (c) 2026 EL4CTEO

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.

## skills/storycraft

Adapted from the `storycraft` skill in https://github.com/mblode/video-studio (path `skills/storycraft/`) at
commit `86fd18d89773a4b890da80755beacaa8b4c4d01f`, MIT licence. This is not a byte-identical copy: the
stages tied to tools we do not ship (video prompt assembly, the `vs` CLI, image prompts, the style bible and
shot list documents) were removed, the remaining references were reworded for story-shorts, and the pacing and
audit sections were rewritten to our shot-based workflow. The craft content (Story Spine, want vs need,
theme as an argument, beat sheet audits, narration voice) is kept.

The Pixar story rules in `story-principles.md` are Emma Coats's "22 rules of storytelling", written while she
was at Pixar. The theme and structure notes are distilled from Craig Mazin's Scriptnotes episodes and Tom
Vaughan, as the upstream file credits.

Emma Coats's rules are summarised from her own text and are not covered by the MIT licence below. The Story Spine
is credited to Kenn Adams.

MIT License

Copyright (c) 2026 Matthew Blode

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated documentation files (the "Software"), to deal in the Software without restriction, including without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.

## Omni's regional limit and edit sound (camera and director skills, `backends/omni_api.py`)

The US states, the empty reply that marks a refused edit and what an edit does to a take's sound were read in
https://github.com/google-gemini/gemini-skills (path `skills/gemini-omni-flash-api`) at commit
`f4f25e3c8b55af599231b0a00f97dfd56d031cb2`, Apache-2.0, by Google (its `plugin.json`; the licence file's copyright line
is not filled in). The facts are restated in our words; no text or code is copied.

## Reaction, planned pause and join checks (reviewer and camera skills)

Reworded from https://github.com/zenstory-ai/drama-skills at commit `745075395ed19b2e9ba354851b62876a2eda9e0d`
(`skills/short-drama-review/references/generated-media.md`, `skills/short-drama-edit/references/editing-guide.md`,
`skills/short-drama-storyboard/references/stage-contract.md`), MIT licence, Copyright (c) 2026 drama-skills
contributors (the permission notice is the MIT text printed above).

## skills/director (studying a video the user brings)

Picking the first frame and each scene change with ffmpeg follows https://github.com/bradautomates/claude-video
(`skills/watch/scripts/frames.py`) at commit `03ceb42f7fa2c4439aca01752118044baabffb8f`, MIT licence, Copyright (c) 2026
Bradley Bonanno (the permission notice is the MIT text printed above). Its code is not copied.
