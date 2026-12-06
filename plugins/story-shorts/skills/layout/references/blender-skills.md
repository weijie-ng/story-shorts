# The bundled Blender skills, and where story-shorts rules win

Twelve Blender skills are bundled beside the three preloaded in the layout agent (`scenario-blender-expert`, `scenario-blender-animation` and `scenario-blender-lighting-rendering`): three scenario-labs specialists and nine EL4CTEO skills, all copied unchanged. They were written for other pipelines (game assets, render-to-real video models, director's animatics), so some of their rules contradict ours. This reference says which skill to load for which job, which of its parts to use and what to ignore. Where a vendored rule and a story-shorts rule disagree, the story-shorts rule wins.

None of the twelve is preloaded. Load one with the Skill tool, under the name in the table (`story-shorts:<name>`), only when a row below sends you to it, and read its part of this reference first.

## Contents
- When to use each skill
- Our rules win
- What does not exist here
- Colour and QA renders

## When to use each skill

| Task | Skill (as the Skill tool names it) | Sections or helpers to use | What to ignore |
|---|---|---|---|
| Camera language, shot sizes and the 180-degree rule, when the camera plans a move (stage 5) | `story-shorts:scenario-blender-previs-storyboard` | `## Camera language`; `## Numbers` (visible height per shot size, distance for a lens) | its workflow, `P.audit` (it refuses any engine but Workbench and checks a previs, not a clay), the animatic, and the 20.25 mm sensor height in `## Numbers`, which holds for 16:9 only (the lens row of Our rules win) |
| A rail or aim-target camera rig, and a lens per coverage (stage 9) | `story-shorts:scenario-blender-blockout` | `B.rail_camera`, `B.key_rail`, `B.lens_for_coverage`; [references/contract.md](../../scenario-blender-blockout/references/contract.md) (Camera rigs, Lenses) | everything else: the examples harness, `B.PALETTE` and `B.paint`, capsule casts and `K.walk_path`, several cameras in one clip, its playblast and hand-off sheet, the Scenario MCP and its video pass; its lens table is for 16:9 |
| Rigging a user's model with Rigify (the copy appended into your own file, never the user's file) | `story-shorts:scenario-blender-rigging` or `story-shorts:blender-character-rigging` | rigging: `R.model_check`, `R.landmarks`, `R.add_metarig`, `R.fit_metarig`, `R.generate`, `R.bind`, `R.deformation_report`; character-rigging: `rigify_build.py`, `bind_mesh.py`, `stress_poses.py`, `rig_check.py` | game and engine skeletons, ARKit and viseme shape sets, export; `bx_rig.mannequin()` |
| Baking a cloth or rigid-body beat to keys (a crate that falls, a cloth that drops) | `story-shorts:blender-simulation` | `sim_setup.py` (rigid bodies baked to keys with its to-keys option; classic cloth baked with its bake option); `## Rigid bodies`, `## Classic cloth`, `## Rules` | fluids, the experimental node-based dynamics, export notes |
| Geometry checks on a set, stand-in or prop before it is handed on | `story-shorts:blender-asset-qa` | `qa_check.py` with its render profile; `review_shots.py` in random mode (Colour and QA renders) | the game, print and roblox profiles; the empty-material-slot error (the clay colours objects itself); tris, UV and weight findings |
| An exterior: terrain, and trees or rocks scattered over it | `story-shorts:blender-environment-kits` | `terrain.py`, `scatter.py`; `## Gotchas` | the terrain material option (the clay colours objects itself), heightmap and splat export, engine notes, `kit_check.py` |
| A bpy call that fails on Blender 5.x | `story-shorts:blender-core` | [references/api-changes-5x.md](../../blender-core/references/api-changes-5x.md), [references/bpy-patterns.md](../../blender-core/references/bpy-patterns.md), `## Rules`, `env_report.py` | `## Execute` (blender-mcp, `run_in_blender.py`, plain python), its routing table, the `look` step in `## Verify` |
| Scene hygiene: orphans, unapplied scale, objects in the scene root, missing images | `story-shorts:blender-scene-setup` | `scene_audit.py` (report only; its fix option only on a file you build), `## Hygiene rules` | its naming conventions (layout's object names win, because the clay's rules and the measurement match them), linking and library overrides, collection exporters, asset libraries |
| A procedural piece: a fence, a row of books, a pile of rocks | `story-shorts:blender-geometry-nodes` | `gn_builder.py` (its describe option first), [references/recipes.md](../../blender-geometry-nodes/references/recipes.md), `## Core concepts`, `## Rules` | export, game budgets, the `look` step |
| Render settings for a test render that is not the clay | `story-shorts:blender-rendering` | `## Engine choice`, `## Output formats` (frames first, then encode) | everything, for the clay: `story-shorts clay` sets its own engine, light, view transform and output; colour management, presets, `render_batch.py` |
| Animation craft beyond `scenario-blender-animation`: actions, slots, channelbags, NLA, baking constraints to keys | `story-shorts:blender-animation` | `## 5.x data model (what changed)`, `## NLA and pose library`, `## Gotchas`, `bake_action.py` (a rig baked onto itself) | `## Workflow` step 3 and the fps line (Our rules win), game loops, root motion, mocap and retargeting, export |

**Running a skill's script.** The nine EL4CTEO skills' scripts are not on Blender's path. Run one with the skill form, `skill:<skill>/<script>.py`, from the film folder, with the `.blend` after it and the script's own arguments after ` -- `: for example `story-shorts blender run skill:blender-asset-qa/qa_check.py 03_blender/locations/attic.blend`. Run qa_check; it prints its report as one JSON line (marked `@@JSON@@`) and exits 0 even when the check fails, so read its pass, errors and warnings fields. Name the objects to check with its objects option: without it, it checks only the meshes selected when the file was saved, or every visible mesh when none was. The skill form takes a plain skill folder name and a plain script file name, so you never need the plugin's install folder; a missing skill or script stops with exit code 2 and names the path it looked for. The four scenario specialist modules (`bx_blockout`, `bx_kits`, `bx_previs`, `bx_rig`) need no skill form: they import inside your own script with no path setup, like `bx_audit`. Skip the `sys.path` lines their skills show.

## Our rules win

Each row quotes, word for word, a vendored rule that contradicts ours, and gives our rule. A row with no quote is a rule no vendored text contradicts.

| Vendored skill and place | What it says | Our rule |
|---|---|---|
| `blender-animation` SKILL.md | "author at 30 (or 24) and let engines resample" | 24 fps, always: a shot runs frames 1 to dur × 24, in whole seconds, and clips run 3–15 s. Set the scene to 24 fps before any key or simulation. |
| `blender-animation` SKILL.md | "switch to `BEZIER`, fix spacing in the Graph Editor" | Blocking stays stepped, and the clay draws on twos (local frames 1, 3, 5 and so on), so key poses go on drawn frames. Spline only as `scenario-blender-animation` says (pillars, the body only), never a whole-shot Bezier conversion. |
| `scenario-blender-blockout` SKILL.md | "One camera per shot, bound to a `CUT_` marker on its first frame" | One scene camera per clip, with one move: a camera switch inside a clip is a cut Omni cannot see. Cuts go only between shots, each its own clip, so build no `CUT_` markers. |
| `scenario-blender-blockout` references/cast.md | "A capsule bobs once per step and sways once per stride" | No walk bob: a body that rocks and bobs in clay reads to Omni as walking legs and comes back as a different body. Walks go to the frames route: tell the director, and never key a walk with `K.walk_path`. |
| `scenario-blender-blockout` SKILL.md | "One saturated color per hero" and "so Solid view needs color type Material" | Every element's value comes from `clay-values.json`, which the clay command sets as each object's colour in the Object colour type. Never `B.PALETTE`, `B.paint`, `K.scheme` or `B.solid_view()`. |
| `scenario-blender-blockout` references/cast.md | "a colored capsule with a ball head, no limbs" | A stand-in matches the character's sheet (stage 8, `story-shorts check-standin`), with eyes and mouth as separate dark objects on every stand-in: they show which way it faces and carry the expression. No capsule, featured capsule or faceless mannequin stands in for a character. |
| `blender-scene-setup` SKILL.md | "is read-only, updates from the source and is what pipelines use" | Append, never link, with `append_collection`: the clay must recolour every object, and a linked one cannot be recoloured. No library overrides. |
| `blender-core` SKILL.md | "blend-relative paths both work" | Absolute output paths for everything a script writes: work under the film folder, review renders under `qc/` (`qc/locations/`, `qc/standins/`, `qc/clay/`). A `//` path writes beside the `.blend`, and headless Blender resolves a plain relative render path against the drive root. Give a vendored script's output or save option an absolute path too. |
| (none) | No vendored text contradicts it. | Scripts beside the `.blend` or in `tools/`: a build script stays beside the `.blend` it builds, and every other script you write (a check, a test render, a helper) goes in `tools/` at the film's root. Never copy a vendored script into the film: run it with the skill form. |
| `blender-rendering` SKILL.md | "photographic, handles bright highlights" | The clay's fixed studio light, which `story-shorts clay` sets from the values file: Workbench studio light (or an EEVEE key light when the camera has depth of field) and the Standard view transform, never AgX. The clay ignores the shot's own lights, so add no lights, HDRI or exposure for it. |
| `scenario-blender-blockout` references/contract.md | "sensor 36 mm wide fitted to a 16:9 frame" | Our lens maths: Blender's 36 mm sensor fitted to the frame's long side. On a 16:9 frame that is blockout's maths. On a 9:16 frame the 36 mm runs along the height, so the lens that covers a height is 36 × distance ÷ that height, about 1.8 times what `B.lens_for_coverage` and blockout's table give: work it out yourself. |

**Never run blockout's stage builder on a film `.blend`.** Its examples harness (`start()` in `scripts/examples/ex_common.py`) builds from factory startup and deletes every object in the file first. Build sets and shots from layout's own templates in [scripts.md](scripts.md).

**Never use blockout's playblast.** Previs sets the Object colour type, as our clay does; blockout's playblast needs the Material colour type (`B.solid_view()`), which shows none of the clay's object colours. For a blocking review, use what the layout skill names: stills on the beats, or `bx_review.playblast`.

## What does not exist here

- **blender-mcp's `look` tool, and blockout's Scenario MCP** (`skill_get`, `execute_python`, `render_still` and the rest): run your script with `story-shorts blender run`, render a still to `qc/`, and look at the render.
- **Scenario's paid video flow**, its Seedance hand-off and its "rehearsal footage" prompt grammar: never. Layout runs nothing paid, and the restyle prompt is the camera's (stage 10), whatever a hand-off sheet would say.
- **`python run_in_blender.py`** and blender-core's other headless lines: use `story-shorts blender run`, and never plain python. For Python outside Blender, use `story-shorts-python`, as the layout skill says.
- **The 19 unbundled EL4CTEO skills** that blender-core and the others route to (`blender-sculpting`, `blender-texturing`, `blender-lighting-lookdev`, `blender-export-pipelines` and the rest), and **the unbundled scenario siblings** (`scenario-blender-sculpting`, `scenario-blender-hair`, `scenario-blender-grease-pencil`, `scenario-blender-texturing-shading` and the rest, and Scenario's own `scenario`, `scenario-blender`, `scenario-seedance` and `scenario-3d`). If the Skill tool does not list a skill, it is not bundled: work without it, or tell the director. Never ask the user to install one.
- **`bx_rig.mannequin()`**: it imports `bx_sculpt` from the unbundled sculpting skill, so it fails. Build stand-ins as the layout skill says.
- **Rigify, until you enable it**: `story-shorts blender run` starts Blender with factory settings, where Rigify is off. Enable it inside the script before any metarig call: `R.enable_rigify()` (rigging) or `P.ensure_rigify()` (previs); blender-character-rigging's `rigify_build.py` enables it itself.

## Colour and QA renders

asset-qa's review sheets in random-colour mode (`review_shots.py`, one random colour per object) make a detached piece easy to see. They are a geometry check, never the clay: the clay's values come from `clay-values.json` through `story-shorts clay` alone. Give a review sheet an absolute path under `qc/locations/` or `qc/standins/` with the script's output option (by default it writes beside the `.blend`), look at it, and keep it out of every hand-off.

No look render, QC render, review sheet or playblast is sent to Omni in place of the clay. The camera sends only the approved clay from `story-shorts clay`.
