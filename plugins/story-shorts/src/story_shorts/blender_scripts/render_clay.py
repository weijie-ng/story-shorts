"""Render a shot's value-coded clay pass. `story-shorts clay <shot>` runs this inside headless Blender:

    blender -b <shot>.blend -P render_clay.py -- --out DIR --aspect 9:16 --res 720p --values clay-values.json [--ones] [--measure-spec FILE]

Writes DIR/clay_<local frame>.png for every drawing (odd local frames, on twos; every frame with --ones) and
DIR/render.json ({"renderer", "lighting", "frame_start", "frame_end", "frames", "step", "clay_kind"}; "clay_kind" is
"colour" when any rule in the values file has a colour, even on a shot where no rendered object took one, else
"grey"). The shot's frame range is the scene's frame_start to frame_end; local frame 1 is frame_start. Exits 1
without rendering when an object that renders on any frame of the shot has no rule in the values file, or the values
file has problems, or a collection instance draws objects with different clay values.
With --measure-spec ({"characters": [...], "exclude": [...]}) it also writes DIR/measure.json: what the camera sees
of each character on every drawing (blender_lib/clay_measure.py). A measurement error is recorded in that file
({"schema": 1, "error": ...}) and never fails the render. After the last drawing it renders each drawing once more
in flat object-id colours and counts what each set mass shows (`vis_px`, `vis_size`); the clay drawings are
finished by then, so that pass cannot change them.
"""
import argparse
import json
import os
import sys

import bpy

from story_shorts import clay_values
from story_shorts.blender_lib import scene as clay_scene
from story_shorts.project import ProjectError

RENDERERS = {"BLENDER_WORKBENCH": "workbench", "BLENDER_EEVEE": "eevee"}


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr, flush=True)
    return 1


def _write_measure(out: str, measure, error: str | None) -> None:
    """DIR/measure.json: the measurement, or {"schema": 1, "error": ...} when it failed."""
    data = None
    if error is None and measure is not None:
        try:
            from story_shorts.blender_lib import clay_measure
            data = clay_measure.finish(measure)
        except Exception as e:
            error = f"{type(e).__name__}: {e}"
    if data is None:
        data = {"schema": 1, "error": error or "no measurement"}
        print(f"clay: measurement failed, the render is fine: {data['error']}", file=sys.stderr, flush=True)
    with open(os.path.join(out, "measure.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="render_clay.py")
    ap.add_argument("--out", required=True, help="folder for the drawings and render.json")
    ap.add_argument("--aspect", required=True, choices=["9:16", "16:9"])
    ap.add_argument("--res", required=True, choices=["360p", "720p"])
    ap.add_argument("--values", required=True, help="the clay values file (03_blender/clay-values.json)")
    ap.add_argument("--ones", action="store_true", help="render every frame instead of every second frame")
    ap.add_argument("--measure-spec", help="a JSON file naming the characters to measure; writes measure.json")
    a = ap.parse_args(argv)

    try:
        spec = clay_values.load(a.values)
    except ProjectError as e:
        return _fail(str(e))
    problems = clay_values.check_spec(spec)
    if problems:
        return _fail(f"{os.path.basename(a.values)}: " + "; ".join(problems))
    scene = bpy.context.scene
    if scene.camera is None:
        return _fail(f"{bpy.data.filepath or 'the scene'} has no scene camera; set one before rendering clay")
    start, end = scene.frame_start, scene.frame_end
    if end < start:
        return _fail(f"frame_end ({end}) is before frame_start ({start})")

    clay_scene.setup_output(scene, a.aspect, a.res)
    clay_scene.enable_viewport(scene)
    try:
        missing = clay_scene.apply_clay(scene, spec)
    except clay_scene.ClayError as e:
        return _fail(str(e))
    if missing:
        return _fail(f"no clay rule for {len(missing)} object(s): {', '.join(missing)}. Add a rule for each to "
                     f"{os.path.basename(a.values)}, or hide it from render if it should not be in the clay")

    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    step = 1 if a.ones else 2
    measure, measure_error = None, None
    if a.measure_spec:
        try:
            from story_shorts.blender_lib import clay_measure
            measure = clay_measure.begin(scene, a.measure_spec, spec, step)
        except Exception as e:  # a measurement problem never fails the render
            measure_error = f"{type(e).__name__}: {e}"
    for frame in range(start, end + 1, step):
        local = frame - start + 1
        scene.frame_set(frame)
        if measure is not None and measure_error is None:
            try:
                clay_measure.sample(measure, local)
            except Exception as e:
                measure_error = f"{type(e).__name__}: {e} (on local frame {local})"
        scene.render.filepath = os.path.join(out, f"clay_{local:04d}.png")
        bpy.ops.render.render(write_still=True)
    info = {"renderer": RENDERERS.get(scene.render.engine, scene.render.engine.lower()),
            "lighting": clay_values.lighting(spec), "frame_start": start, "frame_end": end,
            "frames": end - start + 1, "step": step, "clay_kind": scene[clay_scene.CLAY_KIND_KEY]}
    with open(os.path.join(out, "render.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, indent=2)
    if measure is not None and measure_error is None:
        try:
            clay_measure.visible_areas(measure)
        except Exception as e:  # the pass records its own failures; this is the last guard
            measure.vis_size, measure.vis_error = None, f"{type(e).__name__}: {e}"
    if a.measure_spec:
        _write_measure(out, measure, measure_error)
    print(f"clay: {len(range(start, end + 1, step))} drawings, {info['renderer']}, {info['lighting']} lighting, "
          f"in {out}", flush=True)
    return 0


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    sys.exit(main(args))
