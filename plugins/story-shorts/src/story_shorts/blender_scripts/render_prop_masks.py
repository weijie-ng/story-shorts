"""Where each prop shows in a shot, for `story-shorts check-props`. It runs this inside headless Blender:

    blender -b <shot>.blend -P render_prop_masks.py -- --out DIR --aspect 9:16 --values clay-values.json --props a,b

An object is a prop's when its clay rule says `"prop": <folder>`, else when its own name or a collection it is in is
the prop's folder name (or starts with it and "_"). Every STEP-th frame is rendered flat: each prop's objects in one
id colour and everything else black, so a mask holds the VISIBLE pixels only. Writes DIR/f_<local frame>.png and
DIR/ids.json ({"props": [the props found, id 1 first], "frames": [local frames]}). The .blend is never saved.
"""
import argparse
import json
import math
import os
import re
import sys

import bpy

from story_shorts import clay_ids, clay_values
from story_shorts.blender_lib import scene as clay_scene

STEP = 12  # frames between drawings (half a second), more when a shot would take over MAX_DRAWINGS
MAX_DRAWINGS = 24


def _norm(name: str) -> str:
    return re.sub(r"[\s_.-]+", "_", name.lower())


def _prop_of(o, spec, props) -> "str | None":
    ruled = clay_values.prop_of(o.name, spec)
    if ruled:
        return ruled if ruled in props else None
    names = [_norm(o.name)] + [_norm(c.name) for c in o.users_collection]
    return next((p for p in sorted(props, key=len, reverse=True)
                 if any(n == _norm(p) or n.startswith(_norm(p) + "_") for n in names)), None)


def main(argv: list) -> int:
    ap = argparse.ArgumentParser(prog="render_prop_masks.py")
    ap.add_argument("--out", required=True)
    ap.add_argument("--aspect", required=True, choices=["9:16", "16:9"])
    ap.add_argument("--values", required=True)
    ap.add_argument("--props", required=True, help="prop folder names, comma separated")
    a = ap.parse_args(argv)
    spec = clay_values.load(a.values)
    scene = bpy.context.scene
    if scene.camera is None:
        print("error: the scene has no camera", file=sys.stderr)
        return 1
    clay_scene.setup_output(scene, a.aspect, "720p")
    clay_scene.enable_viewport(scene)
    wanted = [p for p in a.props.split(",") if p]
    owner = {o.name_full: _prop_of(o, spec, wanted) for o in bpy.data.objects}
    found = [p for p in wanted if p in owner.values()]
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    frames = []
    if found:
        clay_scene.use_id_look(scene)
        start, end = scene.frame_start, scene.frame_end
        step = max(STEP, math.ceil((end - start + 1) / MAX_DRAWINGS))
        for frame in range(start, end + 1, step):
            scene.frame_set(frame)
            for o in bpy.data.objects:
                prop = owner.get(o.name_full)
                r, g = clay_ids.id_rgb(found.index(prop) + 1) if prop else (0, 0)
                o.color = (*clay_values.linear_rgb((r / 255.0, g / 255.0, 0.0)), 1.0)
            local = frame - start + 1
            scene.render.filepath = os.path.join(out, f"f_{local:04d}.png")
            bpy.ops.render.render(write_still=True)
            frames.append(local)
    with open(os.path.join(out, "ids.json"), "w", encoding="utf-8") as f:
        json.dump({"props": found, "frames": frames}, f)
    return 0


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    sys.exit(main(args))
