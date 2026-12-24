"""Turn a shot's blocking into its driver scene, inside Blender. Imports bpy: use from Blender only.

The blocking says where everything is and when; the film's library (03_blender/library/*.blend) says what it looks
like. A library holds `SET_<room>` collections, a `PROPS` collection, `LIGHTS_<state>` collections, worlds
`world_<state>` (a custom property "exposure" sets the exposure) and materials named `for:<object name pattern>`.

- A set piece is matched by name: the shot's object keeps its place and motion and takes the library object's mesh,
  materials and modifiers. A library object the shot has no counterpart for is added (casing, a hall behind a door),
  unless it came from the location file (LOCATION_KEY): then the shot left it out.
- A prop of `PROPS` is matched by name to a stand-in: the stand-in is hidden and the library prop follows its place,
  turn and visibility, at the library's own size. Its origin is where the stand-in's origin is.

Everything happens in memory: the shot's .blend and the library are never saved (`init_library` writes a new file and
never over an existing one).
"""
import fnmatch
import math
import os
import re
from pathlib import Path

import bpy
from mathutils import Euler, Vector

from story_shorts import clay_ids, clay_values
from story_shorts.blender_lib import clay_measure, motion_facts
from story_shorts.blender_lib import scene as clay_scene

LOCATION_KEY = "story_shorts_from_location"  # on a library object copied from the location's .blend
PROPS = "PROPS"
SET, LIGHTS, WORLD, FOR = "SET_", "LIGHTS_", "world_", "for:"
_SUFFIX = re.compile(r"\.\d{3}$")
_SET_NAMES = re.compile(r"^set_|(^|_)(floor|wall|ceiling|ground|backdrop|sky)($|[_.\d])", re.IGNORECASE)
_SET_ROLES = ("set", "ground", "sky", "backdrop")
_FLOOR_NAMES = re.compile(r"floor|ground|rug", re.IGNORECASE)
TWOS = 2.001  # keys this far apart or less are drawings, not holds: the frames between are made linear
NEUTRAL = (0.5, 0.5, 0.5)


class DriverError(RuntimeError):
    """The driver cannot be built from these files; the message says what to change."""


def base(name: str) -> str:
    return _SUFFIX.sub("", name)


# ---------------------------------------------------------------- the library

def _contents(path: str) -> tuple:
    """(collection names, world names, material names) in a .blend, without loading it."""
    with bpy.data.libraries.load(path, link=False) as (src, _dst):
        return list(src.collections), list(src.worlds), list(src.materials)


def rooms_of(scene) -> dict:
    """{room: collection} for the shot's SET_<room> collections (appended, so perhaps renamed)."""
    found = {}
    for c in scene.collection.children_recursive:
        name = base(str(c.get(clay_scene.SOURCE_KEY, "") or c.name))
        if name.startswith(SET):
            found.setdefault(name[len(SET):], c)
    return found


def pick_libraries(folder: str, rooms: list, wanted: "str | None") -> tuple:
    """({room: library path}, the library the lights, worlds and props come from). `wanted` (the override's
    "library") is used for everything. Else each room takes the library that has its SET_<room>; with several,
    the one named after the room."""
    files = sorted(Path(folder).glob("*.blend"))
    names = ", ".join(p.name for p in files)
    if wanted:
        path = Path(folder) / f"{wanted}.blend"
        if not path.is_file():
            raise DriverError(f"the override names library {wanted!r}, but there is no {path.name}; found: {names}")
        files = [path]
    holds = {str(p): set(_contents(str(p))[0]) for p in files}
    picks = {}
    for room in rooms:
        have = [p for p, colls in holds.items() if SET + room in colls]
        if len(have) > 1:
            have = [p for p in have if Path(p).stem == room] or have
        if len(have) != 1:
            why = (f"no library has a collection {SET}{room}" if not have else
                   f"several libraries have {SET}{room} ({', '.join(Path(p).name for p in have)})")
            raise DriverError(f"{why}: add it to a library in Blender, or name one with \"library\" in "
                              f"driver_overrides.json (found: {names})")
        picks[room] = have[0]
    if picks:
        return picks, picks[rooms[0]]
    if len(files) != 1:
        raise DriverError(f"the shot has no {SET}<room> collection to choose a library by; name one with "
                          f"\"library\" in driver_overrides.json (found: {names})")
    return picks, str(files[0])


def light_state(library: str, override: "str | None", hint: "str | None", warnings: list) -> str:
    """The light state: the override's, else the shot's state_in.light when the library has it, else "day", else the
    only one. A choice between several that nobody made is added to `warnings`."""
    colls, worlds, _ = _contents(library)
    states = sorted(c[len(LIGHTS):] for c in colls if c.startswith(LIGHTS) and WORLD + c[len(LIGHTS):] in worlds)
    have = ", ".join(states) or "none"
    if not states:
        raise DriverError(f"{Path(library).name} has no lights: it needs a {LIGHTS}<state> collection and a "
                          f"{WORLD}<state> world, such as {LIGHTS}day and {WORLD}day")
    if override:
        if override not in states:
            raise DriverError(f"light_state {override!r} is not in {Path(library).name}; it has: {have}")
        return override
    match = next((s for s in states if hint and s.lower() == hint.strip().lower()), None)
    if match:
        return match
    if len(states) == 1:
        return states[0]
    if "day" in states:
        why = f"state_in.light {hint!r} is not a state of {Path(library).name}" if hint else "no light is set"
        warnings.append(f'{why}, so the shot is rendered as day (the library has: {have}); set "state_in": '
                        '{"light": "<state>"} on the shot in shots.json, or "light_state" in driver_overrides.json')
        return "day"
    raise DriverError(f"which light state? set \"light_state\" in driver_overrides.json; {Path(library).name} has: "
                      f"{have}")


def _append(path: str, attr: str, names: list) -> list:
    with bpy.data.libraries.load(path, link=False) as (_src, dst):
        setattr(dst, attr, list(names))
    return list(getattr(dst, attr))


def _park(objects) -> dict:
    """Rename objects out of the way, so appended ones keep their library names; {object: name}."""
    names = {o: o.name for o in objects}
    for o in names:
        o.name = "~" + o.name
    return names


def _still_hidden(o, hidden: bool = True) -> None:
    """Set hide_render for good: keyed visibility would take it back on the next frame."""
    ad = o.animation_data
    if ad and ad.action:
        for bag in _channelbags(ad.action):
            for fc in [f for f in bag.fcurves if f.data_path in ("hide_render", "hide_viewport")]:
                bag.fcurves.remove(fc)
    o.hide_render = hidden


def _channelbags(action):
    for layer in action.layers:
        for strip in layer.strips:
            yield from strip.channelbags


def _take_look(shot_obj, lib_obj, warnings: list) -> None:
    """The shot's object, where and as it moves, drawn as the library's."""
    if shot_obj.data is not None and lib_obj.data is not None:
        if getattr(shot_obj.data, "shape_keys", None) is None:
            if shot_obj.type == "MESH" and _differs(shot_obj.data, lib_obj.data):
                warnings.append(f"{base(shot_obj.name.lstrip('~'))}: the library's mesh differs in size from the "
                                "shot's; the library's is rendered")
            shot_obj.data = lib_obj.data
        for i, slot in enumerate(lib_obj.material_slots):
            if i >= len(shot_obj.material_slots):
                shot_obj.data.materials.append(None)
            shot_obj.material_slots[i].link = slot.link
            shot_obj.material_slots[i].material = slot.material
    if len(lib_obj.modifiers):
        shot_obj.modifiers.clear()
        for m in lib_obj.modifiers:
            copy = shot_obj.modifiers.new(m.name, m.type)
            for prop in m.bl_rna.properties:
                if not prop.is_readonly:
                    setattr(copy, prop.identifier, getattr(m, prop.identifier))


def _differs(a, b) -> bool:
    def size(mesh):
        pts = [v.co for v in mesh.vertices] or [Vector()]
        return [max(p[i] for p in pts) - min(p[i] for p in pts) for i in range(3)]

    return any(abs(x - y) > 0.02 for x, y in zip(size(a), size(b)))


def swap_sets(scene, rooms: dict, picks: dict, warnings: list) -> list:
    """Draw each room's set as the library has it; returns every set object of the scene afterwards."""
    result = []
    for room, coll in rooms.items():
        mine = list(coll.all_objects)
        parked = _park(mine)
        by_name = {name: o for o, name in parked.items()}
        appended = clay_scene.append_collection(picks[room], SET + room)
        appended.hide_render = False
        extras, pairs = [], []
        for lib in list(appended.all_objects):
            twin = by_name.get(lib.name)
            if lib.type == "CAMERA" or (twin is None and lib.get(LOCATION_KEY)):
                bpy.data.objects.remove(lib, do_unlink=True)
            elif twin is not None and twin.type == lib.type:
                pairs.append((lib, twin))
            elif twin is not None:
                bpy.data.objects.remove(lib, do_unlink=True)
            else:
                extras.append(lib)
        for lib, twin in pairs:
            _take_look(twin, lib, warnings)
        for lib, twin in pairs:  # after every copy: modifiers and children that pointed at the library's follow
            lib.user_remap(twin)
            bpy.data.objects.remove(lib, do_unlink=True)
        for o, name in parked.items():
            o.name = name
        result += mine + extras
    bpy.context.view_layer.update()
    return result


def follow_props(scene, library: str, excluded: set) -> tuple:
    """Swap each stand-in that the library has a prop for. `excluded` are objects that are never part of a stand-in
    (the set and the characters, so a rider stays). Returns ({mask name: [the prop's objects]}, [(prop objects,
    stand-in, the stand-in's objects)]) for `Visibility`."""
    if PROPS not in _contents(library)[0]:
        return {}, []
    mine = [o for o in scene.objects if o not in excluded and o.type not in ("LIGHT", "CAMERA")]
    parked = _park(mine)
    by_name = {name: o for o, name in parked.items()}
    coll = clay_scene.append_collection(library, PROPS)
    coll.hide_render = False
    everything = set(coll.all_objects)
    locked, follows, hidden = {}, [], set()
    for root in [o for o in coll.all_objects if o.parent not in everything]:
        tree = [root] + list(root.children_recursive)
        stand_in = by_name.get(root.name)
        if stand_in is None:
            for o in tree:
                bpy.data.objects.remove(o, do_unlink=True)
            continue
        root.animation_data_clear()
        root.parent = None
        root.constraints.clear()
        for kind in ("COPY_LOCATION", "COPY_ROTATION"):
            root.constraints.new(kind).target = stand_in
        locked[_safe(root.name)] = tree
        under = [stand_in] + [o for o in stand_in.children_recursive if o not in excluded]
        hidden.update(under)
        follows.append((tree, stand_in, under))
    for o, name in parked.items():
        if o not in hidden:
            o.name = name
        else:
            o.name = name + motion_facts.STAND_IN
    bpy.context.view_layer.update()
    return locked, follows


class Visibility:
    """A library prop shows on the frames its stand-in would have, so not while the stand-in is hidden or scaled to
    nothing (the prop copies its place and turn only); the stand-in itself never renders."""

    def __init__(self, scene, follows: list):
        self.follows = follows
        self.shown: dict = {}
        for frame in range(scene.frame_start, scene.frame_end + 1):
            scene.frame_set(frame)
            self.shown[frame] = [not stand_in.hide_render and max(map(abs, stand_in.matrix_world.to_scale())) > 1e-6
                                 for _tree, stand_in, _under in follows]
        for tree, _stand_in, under in follows:
            for o in under:
                _still_hidden(o)
            for o in tree:
                _still_hidden(o, False)

    def apply(self, frame: int) -> None:
        for (tree, _stand_in, _under), shown in zip(self.follows, self.shown.get(frame, [])):
            for o in tree:
                o.hide_render = not shown


def lights(scene, library: str, state: str) -> list:
    """The library's lights, world and exposure for `state`; the shot's own lights are hidden. Returns what the
    LIGHTS_ collection holds."""
    for o in scene.objects:
        if o.type == "LIGHT":
            _still_hidden(o)
    coll = clay_scene.append_collection(library, LIGHTS + state)
    coll.hide_render = False
    scene.world = _append(library, "worlds", [WORLD + state])[0]
    vs = scene.view_settings
    vs.view_transform = "AgX"
    for look in ("AgX - Base Contrast", "Base Contrast", "None"):
        try:
            vs.look = look
            break
        except TypeError:
            continue
    vs.exposure, vs.gamma = float(scene.world.get("exposure", 0.0)), 1.0
    vs.use_curve_mapping = False
    return list(coll.all_objects)


def _material(name: str, rgb: tuple):
    """A plain material of one encoded sRGB colour."""
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
        if mat.node_tree is None:
            mat.use_nodes = True
        node = next(n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        node.inputs["Base Color"].default_value = (*clay_values.linear_rgb(rgb), 1.0)
        node.inputs["Roughness"].default_value = 0.6
    return mat


def dress(objects, library: str, clay_spec: dict) -> None:
    """Materials for what renders: the library's `for:<pattern>` material wins (the longest pattern); an object
    with no material at all gets its clay colour, or a neutral grey."""
    rules = sorted((n for n in _contents(library)[2] if n.startswith(FOR)), key=len, reverse=True)
    materials = dict(zip(rules, _append(library, "materials", rules))) if rules else {}
    for o in objects:
        if o.data is None or not hasattr(o.data, "materials"):
            continue
        name = base(o.name).lower()
        rule = next((r for r in rules if fnmatch.fnmatchcase(name, r[len(FOR):].lower())), None)
        if rule is None and any(s.material is not None for s in o.material_slots):
            continue
        if rule is not None:
            material = materials[rule]
        else:
            look = clay_values.look_of(o.name, clay_spec)
            rgb = look.srgb if look else NEUTRAL
            material = _material("drv_%02x%02x%02x" % tuple(round(c * 255) for c in rgb), rgb)
        if not o.material_slots:
            o.data.materials.append(None)
        for slot in o.material_slots:
            slot.link = "OBJECT"  # one mesh may be drawn by two objects with two colours
            slot.material = material


# ---------------------------------------------------------------- motion

def _parents(o):
    while o.parent is not None:
        o = o.parent
        yield o


def smooth_inbetweens(scene) -> None:
    """Blocking drawn on twos, as linear motion for 24 fps: every segment of two frames or less becomes linear.
    Longer segments are holds or eased moves and stay. The camera is left alone, and so are switches, which a frame
    halfway would break: visibility, a constraint's influence (who holds a thing) and a scale to or from nothing."""
    actions = set()
    for o in scene.objects:
        if o.type == "CAMERA":
            continue
        for target in (o, o.data, getattr(o.data, "shape_keys", None)):
            ad = getattr(target, "animation_data", None)
            if ad and ad.action:
                actions.add(ad.action)
    for action in actions:
        for bag in _channelbags(action):
            for fc in bag.fcurves:
                if fc.data_path.endswith(("hide_render", "hide_viewport", "influence")):
                    continue
                keys = fc.keyframe_points
                for a, b in zip(keys, keys[1:]):
                    appears = fc.data_path.endswith("scale") and 0 in (a.co.y, b.co.y)
                    if b.co.x - a.co.x <= TWOS and not appears:
                        a.interpolation = "LINEAR"
                fc.update()


def camera_override(scene, spec: dict) -> None:
    """`keys` replace the camera's motion; `offset`, `rotate_deg` and `lens` change the approved camera."""
    keys = spec.get("keys")
    cam = scene.camera
    if keys:
        for marker in scene.timeline_markers:
            marker.camera = None
        world = cam.matrix_world.copy()
        cam.parent = None
        cam.constraints.clear()
        cam.animation_data_clear()
        cam.data.animation_data_clear()
        cam.matrix_world = world
        cam.rotation_mode = "XYZ"
        previous = Euler()
        for key in keys:
            frame = scene.frame_start + key["frame"] - 1
            cam.location = Vector(key["loc"])
            previous = (Vector(key["look"]) - cam.location).to_track_quat("-Z", "Y").to_euler("XYZ", previous)
            cam.rotation_euler = previous
            cam.data.lens = key.get("lens", cam.data.lens)
            cam.keyframe_insert("location", frame=frame)
            cam.keyframe_insert("rotation_euler", frame=frame)
            cam.data.keyframe_insert("lens", frame=frame)
        for data in (cam, cam.data):
            for bag in _channelbags(data.animation_data.action):
                for fc in bag.fcurves:
                    for kp in fc.keyframe_points:
                        kp.interpolation = "BEZIER"
                        kp.handle_left_type = kp.handle_right_type = "AUTO_CLAMPED"
                    fc.update()
        return
    cam.delta_location = _local(cam, Vector(spec.get("offset", (0, 0, 0))))
    turn = Euler([math.radians(v) for v in spec.get("rotate_deg", (0, 0, 0))], "XYZ")
    if cam.rotation_mode == "QUATERNION":
        cam.delta_rotation_quaternion = turn.to_quaternion()
    else:
        cam.delta_rotation_euler = turn
    if "lens" in spec:
        cam.data.animation_data_clear()
        cam.data.lens = spec["lens"]


def _local(o, offset: Vector) -> Vector:
    """A world offset as `o`'s own delta_location, which a parent (and the inverse kept at parenting) turns and
    scales."""
    if o.parent is None:
        return offset
    return (o.parent.matrix_world @ o.matrix_parent_inverse).to_3x3().inverted() @ offset


class Moves:
    """The override's "move": objects matching a pattern shifted (world metres) and turned about their own origin,
    eased in over `ramp` local frames. A match that hangs under another match goes with it and is not moved again.
    Delta transforms, so the keyed motion stays."""

    def __init__(self, scene, spec: dict):
        self.items = []
        for pattern, move in spec.items():
            found = [o for o in scene.objects if fnmatch.fnmatchcase(base(o.name).lower(), pattern.lower())]
            if not found:
                raise DriverError(f'driver_overrides.json: "move" {pattern!r} matches no object of the shot')
            matched = set(found)
            self.items += [(o, move) for o in found if not matched & set(_parents(o))]

    def apply(self, local: int) -> None:
        for o, move in self.items:
            w = 1.0
            if "ramp" in move:
                a, b = move["ramp"]
                t = min(max((local - a) / max(b - a, 1), 0.0), 1.0)
                w = t * t * (3 - 2 * t)
            o.delta_location = _local(o, Vector(move.get("offset", (0, 0, 0))) * w)
            turn = Euler((0, 0, math.radians(move.get("yaw_deg", 0.0)) * w), "XYZ")
            if o.rotation_mode == "QUATERNION":
                o.delta_rotation_quaternion = turn.to_quaternion()
            else:
                o.delta_rotation_euler = turn


# ---------------------------------------------------------------- what is what

def _safe(name: str) -> str:
    """An object's name as a mask folder's; letters of any script and a `.001` stay, so two things stay two."""
    return re.sub(r"[^\w-]+", "_", name) or "object"


def characters(scene, names: list) -> dict:
    """{name: [objects]} for the shot's characters, found as the clay measurement finds them."""
    ctx = clay_measure.Ctx(scene, {}, names, [], 1)
    found = {}
    for name in names:
        hit = clay_measure.find_character(ctx, name)
        if hit is not None:
            found[name] = list(hit["parts_fn"]())
    return found


def split(scene, cast: dict, locked: dict, set_objects: list, clay_spec: dict, set_frame, frames: int) -> tuple:
    """Every object that renders in the shot, as (props {name: objects} with the library's first, static set
    objects, moving set pieces {name: objects}). A set object is in a SET_ collection, is named like a set, floor or
    wall, has a set role in clay-values, or hangs under such an object (a handle). A prop is a top-level hierarchy of
    anything else that is no character, light or camera."""
    taken = {o for group in (*cast.values(), *locked.values()) for o in group}
    seen, moved, first = {}, set(), {}
    for local in range(1, frames + 1):
        set_frame(local)
        for o in clay_scene.rendered_objects(scene):
            seen[o] = True
            now = [v for row in o.matrix_world for v in row]
            was = first.setdefault(o, now)
            if any(abs(a - b) > 1e-3 for a, b in zip(was, now)):
                moved.add(o)
    set_objects = set(set_objects)

    def is_set(o) -> bool:
        while o is not None and o not in taken:
            role = clay_values.role_of(o.name, clay_spec)
            if o in set_objects or _SET_NAMES.search(o.name) or (role and role[0].lower() in _SET_ROLES):
                return True
            o = o.parent
        return False

    shown = [o for o in sorted(seen, key=lambda o: o.name)
             if o not in taken and o.type not in ("LIGHT", "CAMERA", "EMPTY", "ARMATURE")]
    names = {o.name for o in seen}
    props = {n: list(g) for n, g in locked.items()}
    still, movers = [], {}
    for o in shown:
        if is_set(o):
            if o not in moved:
                still.append(o)
            elif o.parent not in moved or not is_set(o.parent):  # a handle goes with its door
                movers[_safe(o.name)] = [o] + [c for c in o.children_recursive if c in shown]
            continue
        top = o
        while top.parent is not None and top.parent not in taken and top.parent.type != "CAMERA":
            top = top.parent
        name = _safe(top.name)
        short = re.sub(r"_root$", "", name)
        name = short if short not in names else name
        props.setdefault(f"{name}_prop" if name in cast or name in locked else name, []).append(o)
    return props, still, movers


def floors(statics: list) -> list:
    """The names of the still set objects that are floors."""
    out = []
    for o in statics:
        d = o.dimensions
        if _FLOOR_NAMES.search(o.name) or (d.z < 0.05 * max(d.x, d.y) and max(d.x, d.y) > 1.0):
            out.append(o.name)
    return out


def moving(scene, set_frame, frames: int, groups: dict) -> set:
    """The names of the groups that move or change shape on some frame."""
    first, moved = {}, set()
    for local in range(1, frames + 1):
        set_frame(local)
        dg = bpy.context.evaluated_depsgraph_get()
        for name, objects in groups.items():
            now = []
            for o in objects:
                ev = o.evaluated_get(dg)
                now += [v for row in ev.matrix_world for v in row]
                now += [v for corner in ev.bound_box for v in corner]
                now.append(float(o.hide_render))
            was = first.setdefault(name, now)
            if any(abs(a - b) > 1e-3 for a, b in zip(was, now)):
                moved.add(name)
    return moved


def pose(objects) -> dict:
    """{object: {"world": T, "basis": T}} with T = {"loc", "rot" (quaternion), "scale"}."""
    def parts(m):
        loc, rot, scale = m.decompose()
        return {k: [round(float(c), 5) for c in v] for k, v in (("loc", loc), ("rot", rot), ("scale", scale))}

    return {base(o.name): {"world": parts(o.matrix_world), "basis": parts(o.matrix_basis)} for o in objects}


def camera_record(scene, frames: int, set_frame) -> dict:
    """The camera on the first frame, whether it moves, and where it ends."""
    def now():
        cam = scene.camera
        return (cam, [round(v, 4) for v in cam.matrix_world.translation],
                [round(math.degrees(v), 3) for v in cam.matrix_world.to_euler()], round(cam.data.lens, 3))

    set_frame(1)
    cam, loc, rot, lens = now()
    record = {"name": cam.name, "loc": loc, "rot_deg": rot, "lens": lens,
              "sensor_width": round(cam.data.sensor_width, 3), "sensor_fit": cam.data.sensor_fit, "animated": False}
    for local in range(2, frames + 1):
        set_frame(local)
        other, at, turn, mm = now()
        if other != cam or mm != lens or any(abs(a - b) > 1e-3 for a, b in zip(at + turn, loc + rot)):
            record["animated"] = True
    record["loc_last"] = now()[1]
    return record


# ---------------------------------------------------------------- render settings

def setup_cycles(scene, samples: int, cpu: bool) -> str:
    """Cycles with denoising and a fixed seed; the GPU when there is one. Returns "OPTIX", "CUDA", ... or "CPU"."""
    r = scene.render
    r.engine = "CYCLES"
    r.film_transparent = False
    r.use_motion_blur = False
    r.use_compositing = r.use_sequencer = False
    r.use_persistent_data = True
    cy = scene.cycles
    cy.samples = samples
    cy.use_adaptive_sampling, cy.adaptive_threshold = True, 0.02
    cy.use_denoising, cy.denoiser = True, "OPENIMAGEDENOISE"
    cy.denoising_input_passes = "RGB_ALBEDO_NORMAL"
    cy.seed, cy.use_animated_seed = 7, False  # no noise crawl, and a frame rendered again comes out the same
    cy.max_bounces, cy.diffuse_bounces, cy.glossy_bounces, cy.transmission_bounces = 6, 4, 3, 4
    cy.sample_clamp_indirect = 6.0
    cy.caustics_reflective = cy.caustics_refractive = False
    device = "CPU"
    if not cpu:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("OPTIX", "CUDA", "HIP", "METAL", "ONEAPI"):
            try:
                prefs.compute_device_type = kind
                prefs.get_devices()
            except (TypeError, ValueError, RuntimeError):
                continue
            if any(d.type == kind for d in prefs.devices):
                for d in prefs.devices:
                    d.use = d.type == kind
                device = kind
                break
    cy.device = "CPU" if device == "CPU" else "GPU"
    cy.denoising_use_gpu = device != "CPU"  # off by default: the CPU then takes most of each frame's time
    return device


def _drawable(scene) -> list:
    return [o for o in scene.objects if o.type in ("MESH", "CURVE", "SURFACE", "FONT", "META", "CURVES", "EMPTY")]


def holdout(scene, keep: set, samples: int) -> None:
    """Only `keep` shows, over transparency, everything else still in front of it where it was."""
    for o in _drawable(scene):
        o.is_holdout = o not in keep
    scene.render.film_transparent = True
    scene.render.image_settings.color_mode = "RGBA"
    scene.cycles.samples = min(samples, max(16, samples // 2))


def id_look(scene, groups: dict) -> dict:
    """Workbench flat colours, one per group (clay_ids), everything else black; returns {name: id}."""
    clay_scene.use_id_look(scene)
    scene.render.resolution_percentage = 100
    scene.render.image_settings.color_mode = "RGB"
    for o in _drawable(scene):
        o.is_holdout = False
        o.color = (0.0, 0.0, 0.0, 1.0)
    ids = {}
    for n, name in enumerate(sorted(groups), start=1):
        ids[name] = n
        red, green = clay_ids.id_rgb(n)
        for o in groups[name]:
            o.color = (*clay_values.linear_rgb((red / 255.0, green / 255.0, 0.0)), 1.0)
    return ids


def in_frame(scene, objects) -> bool:
    """True when some object's box reaches into the camera's frame on this frame."""
    from bpy_extras.object_utils import world_to_camera_view

    for o in objects:
        if o.hide_render or o.type == "EMPTY":
            continue
        pts = [world_to_camera_view(scene, scene.camera, o.matrix_world @ Vector(c)) for c in o.bound_box]
        if all(p.z <= 0 for p in pts):
            continue
        front = [p for p in pts if p.z > 0]
        if len(front) < len(pts) or (min(p.x for p in front) < 1 and max(p.x for p in front) > 0
                                     and min(p.y for p in front) < 1 and max(p.y for p in front) > 0):
            return True
    return False


# ---------------------------------------------------------------- top and side previews

VIEW_SIZE = 720
_COLOURS = ((0.9, 0.3, 0.2), (0.2, 0.45, 0.9), (0.2, 0.7, 0.3), (0.85, 0.65, 0.1), (0.6, 0.3, 0.75), (0.1, 0.7, 0.75))


def view_colours(names: list) -> dict:
    """{name: (r, g, b) 0-1} for the previews and the paths drawn over them."""
    return {name: _COLOURS[i % len(_COLOURS)] for i, name in enumerate(names)}


def views(scene, out: dict, colours: dict, groups: dict, paths: dict) -> dict:
    """Render an orthographic top view and side view and place `paths` ({name: [world point, ...]}) on each, in
    pixels. The top view is cut above the action (no ceiling), the side view just before it (no near wall). The side
    looks along the world axis most across the shot camera's view."""
    from bpy_extras.object_utils import world_to_camera_view

    for marker in scene.timeline_markers:
        marker.camera = None
    shot_cam = scene.camera
    forward = shot_cam.matrix_world.to_3x3() @ Vector((0, 0, -1))
    drawn = [o for o in _drawable(scene) if o.type != "EMPTY" and not o.hide_render]
    corners = [o.matrix_world @ Vector(c) for o in drawn for c in o.bound_box]
    action = [o.matrix_world @ Vector(c) for g in groups.values() for o in g if not o.hide_render for c in o.bound_box]
    action += [Vector(p) for path in paths.values() for p in path]
    everything = corners + [Vector(p) for path in paths.values() for p in path]  # the lens may be outside the set
    lo = Vector([min(p[i] for p in everything) for i in range(3)])
    hi = Vector([max(p[i] for p in everything) for i in range(3)])
    centre, extent = (lo + hi) / 2, hi - lo
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_x = scene.render.resolution_y = VIEW_SIZE
    scene.render.film_transparent = False
    scene.render.image_settings.color_mode = "RGB"
    scene.display.render_aa = "8"
    sh = scene.display.shading
    sh.light, sh.color_type, sh.background_type = "STUDIO", "OBJECT", "VIEWPORT"
    sh.show_object_outline = True  # furniture and floor share a grey: without edges a path crosses nothing to see
    scene.view_settings.view_transform, scene.view_settings.exposure = "Standard", 0.0
    light = set(floors(drawn))
    for o in drawn:
        grey = 0.65 if o.name in light else 0.3  # furniture stands out from what it stands on
        o.color = (grey, grey, grey, 1.0)
    for name, objects in groups.items():
        for o in objects:
            o.color = (*colours[name], 1.0)
    side = "x" if abs(forward.y) >= abs(forward.x) else "y"
    result = {}
    for view, path in out.items():
        data = bpy.data.cameras.new("view_" + view)
        data.type = "ORTHO"
        cam = bpy.data.objects.new("view_" + view, data)
        scene.collection.objects.link(cam)
        axis = 2 if view == "top" else (0 if side == "x" else 1)
        reach = max(extent.length, 10.0)
        sign = 1 if view == "top" else -1  # which end of the axis the camera looks from
        at = centre.copy()
        at[axis] = centre[axis] + sign * reach
        cam.location = at
        cam.rotation_euler = {2: (0, 0, 0), 0: (math.pi / 2, 0, -math.pi / 2), 1: (math.pi / 2, 0, 0)}[axis]
        flat = [i for i in range(3) if i != axis]
        data.ortho_scale = max(extent[flat[0]], extent[flat[1]], 0.5) * 1.1
        edge = (max if sign > 0 else min)(p[axis] for p in action) if action else centre[axis]
        data.clip_start = max(abs(at[axis] - edge) - 0.3, 0.01)
        data.clip_end = 4 * reach
        scene.camera = cam
        bpy.context.view_layer.update()
        scene.render.filepath = path
        bpy.ops.render.render(write_still=True)

        def pixel(p):
            q = world_to_camera_view(scene, cam, Vector(p))
            return [round(q.x * VIEW_SIZE, 1), round((1 - q.y) * VIEW_SIZE, 1)]

        result[view] = {name: [pixel(p) for p in line] for name, line in paths.items()}
    scene.camera = shot_cam
    return result


# ---------------------------------------------------------------- the starting library

_PLAIN = {"floor": (0.45, 0.32, 0.22), "wall": (0.82, 0.79, 0.72), "other": (0.5, 0.45, 0.4)}


def _sun(coll, name, energy, colour, rotation):
    data = bpy.data.lights.new(name, "SUN")
    data.energy, data.color, data.angle = energy, colour, math.radians(5)
    o = bpy.data.objects.new(name, data)
    o.rotation_euler = [math.radians(v) for v in rotation]
    coll.objects.link(o)


def _lamp(coll, name, kind, energy, colour, location):
    data = bpy.data.lights.new(name, kind)
    data.energy, data.color = energy, colour
    if kind == "AREA":
        data.size = 1.5
    o = bpy.data.objects.new(name, data)
    o.location = location
    coll.objects.link(o)


def init_library(locations: str, out: str) -> list:
    """A first library from the film's location blockouts: their SET_ collections with plain materials, an empty
    PROPS, day and night lights and worlds. Refuses to write over a file. Returns the rooms it holds."""
    if os.path.exists(out):
        raise DriverError(f"{out} already exists; nothing is ever saved over a library")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    rooms = []
    for blend in sorted(Path(locations).glob("*.blend")):
        for name in [c for c in _contents(str(blend))[0] if c.startswith(SET)]:
            if name[len(SET):] in rooms:
                continue
            coll = clay_scene.append_collection(str(blend), name)
            for o in list(coll.all_objects):
                if o.type in ("CAMERA", "LIGHT"):
                    bpy.data.objects.remove(o, do_unlink=True)
                    continue
                o[LOCATION_KEY] = True
                if o.data is not None and hasattr(o.data, "materials") and not any(o.data.materials):
                    kind = next((k for k in ("floor", "wall") if k in o.name.lower()), "other")
                    o.data.materials.clear()
                    o.data.materials.append(_material(f"plain_{kind}", _PLAIN[kind]))
            rooms.append(name[len(SET):])
    if not rooms:
        raise DriverError(f"no {SET}<location> collection in the .blend files of {locations}; build the location "
                          "blockouts first (layout skill)")
    bpy.context.view_layer.update()
    corners = [o.matrix_world @ Vector(c) for o in scene.objects if o.type == "MESH" for c in o.bound_box]
    centre = sum(corners, Vector()) / len(corners) if corners else Vector((0, -2, 0))
    top = max((p.z for p in corners), default=2.4)

    def collection(name):
        coll = bpy.data.collections.new(name)
        scene.collection.children.link(coll)
        return coll

    collection(PROPS)
    day, night = collection(LIGHTS + "day"), collection(LIGHTS + "night")
    _sun(day, "sun_day", 3.0, (1.0, 0.95, 0.88), (40, 0, -30))
    _lamp(day, "fill_day", "AREA", 40.0, (0.85, 0.9, 1.0), (centre.x, centre.y, top + 0.3))
    _sun(night, "moon", 0.4, (0.55, 0.65, 1.0), (45, 0, 35))
    _lamp(night, "practical", "POINT", 45.0, (1.0, 0.72, 0.45), (centre.x + 0.8, centre.y + 0.5, 1.6))
    for state, colour, exposure in (("day", (0.55, 0.65, 0.8), 0.0), ("night", (0.02, 0.03, 0.07), 0.5)):
        world = bpy.data.worlds.new(WORLD + state)
        if world.node_tree is None:
            world.use_nodes = True
        world.node_tree.nodes["Background"].inputs["Color"].default_value = (*colour, 1.0)
        world["exposure"] = exposure
        world.use_fake_user = True  # no scene uses them both
    bpy.context.view_layer.update()
    os.makedirs(os.path.dirname(out), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=out)
    return rooms
