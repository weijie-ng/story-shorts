"""Render a shot's driver passes. `story-shorts driver <shot>` runs this inside headless Blender:

    blender -b <shot>.blend -P render_driver.py -- --spec FILE
    blender -b -P render_driver.py -- --spec FILE          (spec "mode": "init-library")

FILE is JSON written by driver.py. A render spec holds the output folders ("beauty", "ids", "props"), the files
"progress", "report" and "measure", "aspect", "res", "samples", "cpu", "frames" ([first, last] local frames, or
null for all), "passes" (of "beauty", "props", "ids", "views"), the "library" folder, "overrides" and "clay_values"
(or null), "state_hint", "characters" ({name: "person"|"animal"}) and "views" ({"top": png, "side": png}).

Every pass is resumed per frame: a frame that is already whole and was rendered from the same files and settings is
kept (progress.resumable). "ids" holds one Workbench render per frame with each mask group in its own colour
(clay_ids); driver.py cuts the masks from it. "report" gets what driver.py needs to build driver.json, or
{"error": message}. The .blend and the library are never saved over.
"""
import argparse
import json
import os
import sys

import bpy

from story_shorts import clay_values, progress
from story_shorts.blender_lib import driver_scene as ds
from story_shorts.blender_lib import motion_facts
from story_shorts.blender_lib import scene as clay_scene
from story_shorts.project import ProjectError

# The code that decides what a frame looks like: a change to any of it renders the frames again.
CODE = [__file__, ds.__file__, clay_scene.__file__, clay_values.__file__]


def _write(path: str, data: dict) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)


def _external_files() -> list:
    """Files the scene reads besides the .blend files it was built from: textures, HDRIs, linked libraries."""
    paths = [i.filepath for i in bpy.data.images if i.source in ("FILE", "SEQUENCE", "MOVIE") and not i.packed_file]
    paths += [lib.filepath for lib in bpy.data.libraries]
    return sorted({os.path.normpath(bpy.path.abspath(p)) for p in paths if p})


class Shot:
    """The open blocking turned into the driver scene: what is in it, and how to go to a frame."""

    def __init__(self, spec: dict):
        scene = self.scene = bpy.context.scene
        if scene.camera is None:
            raise ds.DriverError("the shot has no scene camera")
        self.start = scene.frame_start
        self.frames = scene.frame_end - self.start + 1
        if self.frames < 1:
            raise ds.DriverError(f"frame_end ({scene.frame_end}) is before frame_start ({self.start})")
        self.blend = bpy.data.filepath
        overrides = {}
        if spec["overrides"]:
            with open(spec["overrides"], encoding="utf-8-sig") as f:
                overrides = json.load(f)
        clay_spec = clay_values.load(spec["clay_values"]) if spec["clay_values"] else {}
        self.warnings: list = []
        clay_scene.setup_output(scene, spec["aspect"], spec["res"])
        clay_scene.enable_viewport(scene)

        rooms = ds.rooms_of(scene)
        picks, primary = ds.pick_libraries(spec["library"], list(rooms), overrides.get("library"))
        self.libraries = sorted({primary, *picks.values()})
        self.light_state = ds.light_state(primary, overrides.get("light_state"), spec.get("state_hint"), self.warnings)
        set_objects = ds.swap_sets(scene, rooms, picks, self.warnings)
        moves = ds.Moves(scene, overrides.get("move", {}))  # before the props: a move shifts the stand-in
        cast = ds.characters(scene, list(spec["characters"]))
        self.warnings += [f"{n}: not found in the .blend, so it has no mask and no motion checks"
                          for n in spec["characters"] if n not in cast]
        excluded = set(set_objects).union(*cast.values())
        locked, follows = ds.follow_props(scene, primary, excluded)
        stand_ins = {o for _tree, _root, under in follows for o in under}
        cast = {name: [o for o in objs if o not in stand_ins] for name, objs in cast.items()}
        set_objects += ds.lights(scene, primary, self.light_state)
        clay_scene.enable_viewport(scene)
        ds.smooth_inbetweens(scene)
        if "camera" in overrides:
            ds.camera_override(scene, overrides["camera"])
        visibility = ds.Visibility(scene, follows)

        def set_frame(local: int) -> None:
            frame = self.start + local - 1
            scene.frame_set(frame)
            visibility.apply(frame)
            moves.apply(local)
            bpy.context.view_layer.update()

        self.set_frame = set_frame
        set_frame(1)
        ds.dress([o for o in scene.objects if o.type in ("MESH", "CURVE", "SURFACE", "FONT", "META")], primary,
                 clay_spec)
        props, self.statics, movers = ds.split(scene, cast, locked, set_objects, clay_spec, set_frame, self.frames)
        self.cast, self.props, self.movers, self.locked = cast, props, movers, sorted(locked)
        self.people = sorted(n for n in cast if spec["characters"][n] == "person")
        self.groups = {**cast, **props, **movers}

        files = [self.blend, spec["overrides"], spec["clay_values"], *self.libraries, *_external_files()]
        self.files = [f for f in files if f]
        self.settings = {"light_state": self.light_state, "aspect": spec["aspect"], "blender": bpy.app.version_string}

    def fingerprint(self, **settings) -> str:
        return progress.fingerprint(self.files + CODE, {**self.settings, **settings})


def _facts(shot: Shot) -> dict:
    facts = motion_facts.Facts(shot.scene, shot.cast, shot.props, shot.movers, shot.statics, people=shot.people,
                               locked=shot.locked, ground=ds.floors(shot.statics))
    for local in range(1, shot.frames + 1):
        shot.set_frame(local)
        facts.sample(local)
    return facts.finish()


def _paths(data: dict) -> dict:
    """{name: [world point per frame]} of the camera and of everything in the shot, for the top and side views;
    "lens" is the way the camera looks on the first frame."""
    first = data["frames"][0]["camera"]
    lines = {"camera": [row["camera"]["loc"] for row in data["frames"]],
             "lens": [first["loc"], [a + 0.6 * b for a, b in zip(first["loc"], first["forward"])]]}
    for kind, key in (("chars", "com"), ("props", "com"), ("movers", "loc")):
        for row in data["frames"]:
            for name, entry in row[kind].items():
                lines.setdefault(name, []).append(entry[key])
    return lines


def render(spec: dict) -> dict:
    shot = Shot(spec)
    scene, frames = shot.scene, shot.frames
    first, last = spec["frames"] or (1, frames)
    if not 1 <= first <= last <= frames:
        raise ds.DriverError(f"--frames {first}-{last} is outside the shot's frames 1-{frames}")
    wanted = range(first, last + 1)
    scene_fp = shot.fingerprint()
    passes = spec["passes"]

    data = None
    if spec["measure"] or "views" in passes:
        data = _facts(shot)
        if spec["measure"]:
            _write(spec["measure"], {**data, "shot": spec["shot"], "scene_fingerprint": scene_fp})
    moving = ds.moving(scene, shot.set_frame, frames, shot.groups)
    poses = {}
    for key, local in (("first_pose", 1), ("last_pose", frames)):
        shot.set_frame(local)
        poses[key] = {name: ds.pose(objs) for name, objs in shot.groups.items()}
    camera = ds.camera_record(scene, frames, shot.set_frame)

    def members(names) -> dict:
        """{mask group: its objects' names}: a group's colour in "ids" comes from these, and they follow the shot's
        cast, which is in no fingerprinted file."""
        return {name: sorted(o.name for o in shot.groups.get(name, [])) for name in names}

    empty_props = []
    todo = {}
    if "beauty" in passes:
        done = progress.resumable(spec["beauty"], shot.fingerprint(res=spec["res"], samples=spec["samples"]))
        todo["beauty"] = [f for f in wanted if f not in done]
    if "props" in passes and shot.locked:
        done = progress.resumable(spec["props"], shot.fingerprint(res=spec["res"], samples=spec["samples"],
                                                                  name="props", groups=members(shot.locked)))
        kept = [o for name in shot.locked for o in shot.groups.get(name, [])]
        todo["props"] = []
        for f in wanted:
            shot.set_frame(f)
            if not ds.in_frame(scene, kept):
                empty_props.append(f)  # driver.py writes a clear frame: nothing to render
            elif f not in done:
                todo["props"].append(f)
    if "ids" in passes:
        done = progress.resumable(spec["ids"], shot.fingerprint(res=spec["res"], name="ids",
                                                                groups=members(shot.groups)))
        todo["ids"] = [f for f in wanted if f not in done]

    rendered = {name: [] for name in todo}

    def shoot(name: str, local: int) -> None:
        shot.set_frame(local)
        path = os.path.join(spec[name], f"f_{local:04d}.png")
        if os.path.exists(path):
            os.remove(path)  # so a render that fails cannot leave the old frame to pass for the new one
        scene.render.filepath = path
        bpy.ops.render.render(write_still=True)
        if not os.path.isfile(path):
            raise ds.DriverError(f"{name} frame {local} did not render (see Blender's message above); on a busy "
                                 "or small GPU, run with --cpu")
        rendered[name].append(local)

    device = None
    ids = {}
    total = sum(len(v) for v in todo.values())

    def passes_with(step) -> None:
        nonlocal device, ids
        if todo.get("beauty") or todo.get("props"):
            device = ds.setup_cycles(scene, spec["samples"], spec["cpu"])
        for local in todo.get("beauty", []):
            shoot("beauty", local)
            step()
        if todo.get("props"):
            ds.holdout(scene, {o for name in shot.locked for o in shot.groups.get(name, [])}, spec["samples"])
            for local in todo["props"]:
                shoot("props", local)
                step()
        if "ids" in passes:
            ids = ds.id_look(scene, shot.groups)
            for local in todo["ids"]:
                shoot("ids", local)
                step()

    if total:
        with progress.Progress(spec["progress"], spec["job"], total) as p:
            passes_with(p.step)
    else:
        passes_with(lambda: None)

    views = None
    if "views" in passes:
        everything = _paths(data)
        shown = {n: objs for n, objs in shot.groups.items() if n in everything}
        yellow = (1.0, 0.85, 0.1)
        colours = {**ds.view_colours(sorted(shown)), "camera": yellow, "lens": yellow}
        lines = {n: p for n, p in everything.items() if n in ("camera", "lens") or n in moving}
        shot.set_frame(1)  # everything where it starts, not wherever the last frame drawn left it
        views ={"paths": ds.views(scene, spec["views"], colours, shown, lines), "colours": colours}

    return {"frames": frames, "frame_start": shot.start, "light_state": shot.light_state, "camera": camera,
            "libraries": shot.libraries, "files": shot.files, "scene_fingerprint": scene_fp,
            "blender": bpy.app.version_string, "device": device, "warnings": shot.warnings,
            "ids": ids, "locked": shot.locked, "people": shot.people,
            "movers": sorted(n for n in shot.groups if n in moving), "rendered": rendered,
            "props_empty": empty_props, "views": views, **poses}


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="render_driver.py")
    ap.add_argument("--spec", required=True)
    a = ap.parse_args(argv)
    with open(a.spec, encoding="utf-8") as f:
        spec = json.load(f)
    try:
        if spec.get("mode") == "init-library":
            report = {"rooms": ds.init_library(spec["blockouts"], spec["out"])}
        else:
            report = render(spec)
    except (ds.DriverError, ProjectError) as e:
        _write(spec["report"], {"error": str(e)})
        print(f"error: {e}", file=sys.stderr, flush=True)
        return 1
    _write(spec["report"], report)
    return 0


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    sys.exit(main(args))
