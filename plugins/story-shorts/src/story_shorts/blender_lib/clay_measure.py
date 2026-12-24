"""Measure a shot's clay from inside Blender: raw facts per drawing, for `story-shorts check-clay`.

Imports bpy: use from Blender only (render_clay.py calls it). It records what the camera sees and nothing is judged
here: the checks run in pure Python (clay_check.py) from the file this feeds, `measure.json`.

    ctx = begin(scene, spec_path, values_spec, step)   # once, after setup_output and apply_clay
    row = sample(ctx, local)                           # per drawing, after scene.frame_set
    data = finish(ctx)                                 # the measure.json dict (schema 1)

Per drawing and per character: `visible`, `behind`, `box` [left, top, right, bottom] as fractions of the frame
(unclipped, y from the top), `h` and `w` (box height and width), `seen` (share of the box inside the frame),
`depth_m` (camera-space depth of the box centre, along the view axis), `depth_near_m` (the nearest vertex),
`world` (box centre) and `ext_m` (world extent), `box_source` ("verts" or "bbox"). Lengths are Blender units times
the scene's unit scale, so metres. A character is `behind` when every vertex is behind the camera; its box is null.
A character with ground-contact parts (`clay_geometry.is_contact`: `<name>_foot_L`, `_paw`, `_hoof`, `_shoe`, `_boot`,
`_contact`) also has `feet`: `{part: [sole_z_m, seen, vis_px, support_z_m, place_m, ends_m]}` per part that renders on the
drawing and is not excluded: the lowest evaluated vertex in world z, the share of the part's own box inside the frame,
(from `visible_areas`) its visible pixels, the height of the surface under its sole (a ray straight down from the top
of the part's own box, at most RAY_REACH_M above the sole and at least RAY_RISE_M, so a sole sunk into a floor still
finds its top and a sole buried deeper than the part is high does not; the character's own parts are passed and a
surface drawn through a collection instance counts; null where nothing is under it) and `place_m`, the sole's [x, y] in the
local space of the object that surface belongs to (so it holds still on a floor that moves; null with no support) and
`ends_m`, the two points of the sole furthest apart along its long axis (the part's own longer horizontal extent), each as
[x, y] in that same space (null with no support; older files have no sixth element). A foot that turns on the spot keeps
a point of its sole still, and a slide moves them all.
`characters[name]["feet"]` lists the part names.
A character also has `head`: null, or where its `<name>_head` faces against the lens (see `head_view`), with
`on_screen` and `hidden_by`. `characters[name]["head"]` names the head object, or is null when there is none.

The set is measured too: every rendered object with a clay rule that is not part of a character is a candidate. At
the end `classify` gives each a kind (`excluded`, `moving`, `ground` for a still floor, `backdrop` or `mass`) and a
`ground` flag (a floor or a flat wide object, whether or not it moves) and only the masses
stay in the per-drawing `set` samples: `{box, seen, depth_range [near, far], behind}`, from the 8 bound_box corners.
`set_objects[name]` holds `role`, `grey` (the effective luma), `colour` (a palette name or None), `kind`, `ground` and
`moved_m` (how far its centre travels), `corners_moved_m` (how far any bound_box corner travels from its first
place: a turn or a scale about a fixed centre shows here, not in `moved_m`), `world_box` ([x0, y0, z0, x1, y1, z1] in
metres: the box of its bound_box corners over every drawing, so for a still object its box and for a moving one the
space it sweeps) and `sampled` (False for a mass past the MAX_MASSES most-seen). An object a collection instance puts in the shot is
measured at the instance, under the key `<instancer>/<object>`, and its source object is not measured there. The
instances of a drawing are listed once (`ctx.instances`) and every reader (the set samples, the support under a
foot, the id passes) reads that one list.

`visible_areas(ctx)` runs after the clay is drawn and renders each drawing once more, every object in its own flat
colour (an id), at most 640 px on the long side (clay_ids.py). When the shot has a moving set object it renders the
drawing a third time, the held pass: from that drawing's own view (a helper camera given the shot camera's matrix and
lens values at that drawing), with the scene at the base frame of that drawing's camera segment (the first drawing
of the shot, or of the stretch after a marker cut), so every moving set object sits at its base pose, and with the
characters hidden. Held and full pass share the view, so a camera move changes both alike and only a mover's own
motion tells them apart. Every drawing then holds `cover`: `{name: {"vis_px": pixels of the object that show in the
full pass, "held_px": the same in the held pass, "by": {mover: pixels where the held pass shows the object and the
full pass shows the mover (it covers them)}, "unc": {mover: pixels where the full pass shows the object and the held
pass shows the mover (it uncovered them)}, "far": {mover: the part of "unc" more than 2% of the frame's long side from
every pixel the mover shows in the full pass}, "edge": {mover: the part of "unc" within clay_ids.EDGE_SHARE of the frame's long side (2 px at 640) of a boundary between two
other objects in the full pass}}}` for each still set piece (a mass or a piece of ground) with a pixel in either pass
(`far` and `edge` hold only a mover with a non-zero count). The third number of each contact part is its
visible pixels, and `vis_size` [w, h] is put in measure.json. A failure is recorded as `vis_error` and the rest of
the measurement is kept. Workbench draws everything a collection instance holds in the instancer's one colour, so the
passes draw each instance as a plain stand-in object of its own (a proxy sharing the source's mesh, or a copy of its
evaluated mesh when it has modifiers or shape keys), placed where the instance stands, with the instancers hidden:
an object inside an instance has an id like any other, and the held pass puts it at its base pose. A still piece,
mover or foot that still gets no id (more objects than MAX_ID, or no mesh to draw) is listed as `vis_uncounted`.
"""
import fnmatch
import json
import math
import os
import re
import shutil
import tempfile

import bpy
import numpy as np
from mathutils import Matrix, Vector

from story_shorts import clay_geometry as geo
from story_shorts import clay_ids, clay_values
from story_shorts.blender_lib import scene as clay_scene
from story_shorts.media import FPS

SCHEMA = 1
RAY_RISE_M = 0.02  # the least a contact part is cast from above its lowest point (a sole resting on the floor still finds it)
RAY_REACH_M = 0.25  # the most: a part is cast down from the top of its own box, but no higher than this above its sole, so a
# sink is measured to the part's own height (at most this) and a thing far overhead (a table over a crouching character) is not hit
SOLE_BAND_M = 0.01  # a part's sole is the vertices within this of its lowest point; its place is their centre
MAX_VERTS = 50_000  # an object with more evaluated vertices is measured by its 8 bound_box corners
_EPS = 1e-6
# the set classification (the checks' own numbers live in clay_check.py; these are Blender-side and not imported)
MAX_MASSES = 40  # most-visible masses kept
STATIC_EPS_M = 0.02  # an object that moves less than this over the shot is static
BACKDROP_COVER = 0.8  # a backdrop covers this share of the frame ...
BACKDROP_SHARE = 0.5  # ... on at least this share of the drawings
FLAT_RATIO = 0.05  # flat: thickness under this share of its larger horizontal extent
WIDE_BODIES = 3.0  # wide: that extent at least this many times the tallest character


class Ctx:
    """What one measurement carries: the scene, the clay values spec, the cast folder names and exclude globs, the
    camera of the drawing being sampled (`cam`, set by `sample`) and the rows so far."""

    def __init__(self, scene, spec, cast_names, exclude, step=2):
        self.scene = scene
        self.spec = spec
        self.cast_names = list(cast_names)
        self.exclude = list(exclude)
        self.step = step
        self.frame_start = scene.frame_start
        self.size = (scene.render.resolution_x, scene.render.resolution_y)
        self.unit_scale = float(scene.unit_settings.scale_length) or 1.0
        self.found: dict = {}
        self.drawings: list = []
        self.camera_names: list = []
        self.cam: dict = {}  # name, obj, view (world to camera, 4x4), proj_view (world to clip, 4x4), forward
        self.dg = None
        self.rendered: set = set()
        self.rendered_list: list = []
        self.set_track: dict = {}  # object name -> its record (see _track); None for one that is no candidate
        self.cast_objects: "set | None" = None
        self.set_objects: "dict | None" = None  # classify's result, once made
        self.instances: list = []  # (key, original object, copied world matrix) of the drawing being sampled
        self.instance_lists: list = []  # the same, per drawing
        self.instance_keys: set = set()  # every instance key seen on any drawing
        self.vis_size = None  # [w, h] of the id render, once visible_areas has run
        self.vis_uncounted: list = []  # still pieces, movers and feet that got no id in the passes
        self.vis_error = None


def begin(scene, spec_path, values_spec=None, step=2) -> Ctx:
    """Read the measure spec ({"characters": [folder names], "exclude": [globs]}) and find each character."""
    with open(spec_path, encoding="utf-8") as f:
        raw = json.load(f)
    ctx = Ctx(scene, values_spec or {}, raw.get("characters") or [], raw.get("exclude") or [], step)
    for name in ctx.cast_names:
        ctx.found[name] = find_character(ctx, name)
    return ctx


# ---------------------------------------------------------------- finding characters

def _suffixed(name: str):
    return re.compile(rf"^{re.escape(name)}(\.\d{{3}})?$", re.IGNORECASE)


def _excluded(ctx, o) -> bool:
    low = o.name.lower()
    return any(fnmatch.fnmatchcase(low, g.lower()) for g in ctx.exclude)


def _collection_instance(coll, name):
    objs = list(coll.all_objects)
    roots = [o for o in objs if _suffixed(name + "_root").match(o.name)]
    root = roots[0] if roots else next((o for o in objs if o.parent is None), None)
    return {"name": coll.name, "collection": coll, "root": root, "objects": lambda c=coll: list(c.all_objects)}


def find_character(ctx, name: str) -> dict | None:
    """Where the character `name` (a folder name) is in the scene, or None. In order:
    1. a collection stamped story_shorts_source = name by append_collection (survives the `.001` rename);
    2. a collection named `name` or `name.001`;
    3. the object `<name>_root` and everything under it;
    4. objects named `<name>_...` (the longest cast name wins when one is a prefix of another).
    Returns {"collection", "root", "parts_fn", "found_by", "instances"}; `instances` lists every match sorted by
    name and the first one is measured. `parts_fn()` returns the candidate objects of that first instance."""
    low = name.lower()
    colls = list(ctx.scene.collection.children_recursive)
    stamped = sorted((c for c in colls if str(c.get(clay_scene.SOURCE_KEY, "")).lower() == low), key=lambda c: c.name)
    if stamped:
        found_by, insts = "stamp", [_collection_instance(c, name) for c in stamped]
    else:
        named = sorted((c for c in colls if _suffixed(name).match(c.name)), key=lambda c: c.name)
        if named:
            found_by, insts = "collection", [_collection_instance(c, name) for c in named]
        else:
            roots = sorted((o for o in ctx.scene.objects if _suffixed(name + "_root").match(o.name)),
                           key=lambda o: o.name)
            if roots:
                found_by = "root"
                insts = [{"name": r.name, "collection": None, "root": r,
                          "objects": lambda r=r: [r] + list(r.children_recursive)} for r in roots]
            else:
                longer = [n.lower() + "_" for n in ctx.cast_names if n.lower() != low and n.lower().startswith(low)]
                objs = [o for o in ctx.scene.objects if o.name.lower().startswith(low + "_")
                        and not any(o.name.lower().startswith(p) for p in longer)]
                if not objs:
                    return None
                found_by = "prefix"
                insts = [{"name": name, "collection": None, "root": None, "objects": lambda objs=objs: list(objs)}]
    first = insts[0]
    return {"collection": first["collection"], "root": first["root"], "parts_fn": first["objects"],
            "found_by": found_by, "instances": insts}


# ---------------------------------------------------------------- projection

def _camera_state(ctx) -> None:
    """The scene camera as it is on this frame (timeline markers rebind it) and its matrices."""
    scene, dg = ctx.scene, ctx.dg
    cam = scene.camera
    if cam is None:
        raise RuntimeError("the scene has no camera on this frame")
    ev = cam.evaluated_get(dg)
    view = np.array(ev.matrix_world.inverted(), dtype=float)
    proj = np.array(ev.calc_matrix_camera(dg, x=ctx.size[0], y=ctx.size[1]), dtype=float)
    ctx.cam = {"name": cam.name, "obj": ev, "view": view, "proj_view": proj @ view,
               "forward": np.array(ev.matrix_world.to_3x3() @ Vector((0, 0, -1)))}
    if cam.name not in ctx.camera_names:
        ctx.camera_names.append(cam.name)


def _depth(ctx, pts):
    """Camera-space depth (along the view axis, Blender units) of world points (n, 3)."""
    h = np.c_[pts, np.ones(len(pts))]
    return -(h @ ctx.cam["view"].T)[:, 2]


def _screen(ctx, pts):
    """Frame position of world points: (x from the left, y from the top, depth), each an array. Only meaningful
    where depth > 0."""
    h = np.c_[pts, np.ones(len(pts))]
    clip = h @ ctx.cam["proj_view"].T
    w = np.where(np.abs(clip[:, 3]) < _EPS, _EPS, clip[:, 3])
    x = (clip[:, 0] / w + 1.0) / 2.0
    y = (1.0 - clip[:, 1] / w) / 2.0
    return x, y, _depth(ctx, pts)


def _object_points(o, dg):
    """(world points (n, 3), source) of one object: evaluated vertices, or the bound_box corners for a heavy mesh
    or a kind with no mesh."""
    ev = o.evaluated_get(dg)
    m = np.array(ev.matrix_world, dtype=float)
    mesh = None
    try:
        mesh = ev.to_mesh()
    except RuntimeError:
        mesh = None
    try:
        n = len(mesh.vertices) if mesh is not None else 0
        if mesh is not None and 0 < n <= MAX_VERTS:
            co = np.empty(n * 3, dtype=np.float32)
            mesh.vertices.foreach_get("co", co)
            local = co.reshape(n, 3).astype(float)
            source = "verts"
        else:
            local = np.array([tuple(c) for c in ev.bound_box], dtype=float)
            source = "bbox"
    finally:
        if mesh is not None:
            ev.to_mesh_clear()
    return local @ m[:3, :3].T + m[:3, 3], source


def _parts(ctx, found) -> list:
    """The character's objects that render on this frame, take a clay rule and match no exclude glob."""
    return [o for o in found["parts_fn"]()
            if o.name_full in ctx.rendered and o.type != "CURVES" and not _excluded(ctx, o)
            and clay_scene.clay_renderable(o, ctx.dg)]


def _r(v, n=4):
    return None if v is None else round(float(v), n)


def _empty(visible=False, behind=False) -> dict:
    return {"visible": visible, "behind": behind, "box": None, "h": None, "w": None, "seen": None,
            "depth_m": None, "depth_near_m": None, "world": None, "ext_m": None, "box_source": None}


def _character_sample(ctx, found) -> dict:
    parts = _parts(ctx, found)
    chunks, sources = [], set()
    for o in parts:
        pts, src = _object_points(o, ctx.dg)
        if len(pts):
            chunks.append(pts)
            sources.add(src)
    if not chunks:
        return _empty()
    pts = np.vstack(chunks)
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    centre = (lo + hi) / 2.0
    sc = ctx.unit_scale
    out = _empty(visible=True)
    out["box_source"] = "bbox" if "bbox" in sources else "verts"
    out["world"] = [_r(v * sc) for v in centre]
    out["ext_m"] = [_r(v * sc) for v in hi - lo]
    out["depth_m"] = _r(_depth(ctx, centre[None, :])[0] * sc)
    x, y, d = _screen(ctx, pts)
    front = d > _EPS
    if not front.any():
        out["behind"] = True
        out["depth_near_m"] = _r(d.min() * sc)
        return out
    x, y, d = x[front], y[front], d[front]
    l, r, t, b = x.min(), x.max(), y.min(), y.max()
    area = (r - l) * (b - t)
    iw, ih = max(0.0, min(r, 1.0) - max(l, 0.0)), max(0.0, min(b, 1.0) - max(t, 0.0))
    out["box"] = [_r(l), _r(t), _r(r), _r(b)]
    out["h"], out["w"] = _r(b - t), _r(r - l)
    out["seen"] = _r(iw * ih / area) if area > _EPS else (1.0 if 0 <= l <= 1 and 0 <= t <= 1 else 0.0)
    out["depth_near_m"] = _r(d.min() * sc)
    return out


# ---------------------------------------------------------------- facing and the set

def facing_source(ctx, name, found):
    """The object whose yaw is the character's body facing, or None. In order: the `<name>_facing` object (an
    empty with local -Y forward, for a model that cannot carry its turn), the `<name>_body` mesh, the
    `<name>_root` object, the collection's first parentless object. Cached on ctx; the choice is recorded in
    `characters[name].facing_source` as the object's name."""
    cache = ctx.__dict__.setdefault("facing_sources", {})
    if name in cache:
        return cache[name]
    objs = found["parts_fn"]()
    pick = None
    for suffix in ("_facing", "_body", "_root"):
        pat = _suffixed(name + suffix)
        pick = next((o for o in sorted(objs, key=lambda o: o.name) if pat.match(o.name)), None)
        if pick is not None:
            break
    if pick is None:
        pick = found["root"] or next((o for o in objs if o.parent is None), None)
    cache[name] = pick
    return pick


def _facing(ctx, source):
    """The facing angle of `source` against the camera of this drawing (None when it cannot be told)."""
    ev = source.evaluated_get(ctx.dg)
    m = ev.matrix_world
    fwd = m.to_3x3() @ Vector((0, -1, 0))
    return geo.facing_deg(tuple(fwd), tuple(m.translation), tuple(ctx.cam["obj"].matrix_world.translation))


def _add_facing(ctx, name, found, entry) -> None:
    """Add `facing_deg` and `facing_label` to the character's per-drawing sample (null and "unknown" when the
    character is not visible, has no source or the angle is degenerate)."""
    source = facing_source(ctx, name, found)
    deg = _facing(ctx, source) if source is not None and entry["visible"] else None
    entry["facing_deg"] = _r(deg, 2)
    entry["facing_label"] = geo.facing_label(deg)


def _support(ctx, point, own, top_z=None, also=()):
    """`(height, [x, y], [[x, y], ...])` of the first surface under `point` (a world point, the centre of a part's sole), in metres:
    a ray straight down from `top_z` (the top of the part's own box, in scene units), kept between RAY_RISE_M and
    RAY_REACH_M above the sole, tried against each rendered mesh object except `own` (name_fulls, the character's own
    parts, instanced copies of them too), so a sole resting on the floor, or sunk into it as deep as the part is
    high, finds the floor. The height is world z;
    the pair is the point in the space of the object hit with its scale left out, so it is in metres. An object a
    collection instance draws is tried at the instance, as it stands. The third item is each point of `also` (world
    points) placed the same way, in the same space; empty when none are given.
    `(None, None, None)` when nothing is under the point."""
    sc = ctx.unit_scale
    low, high = RAY_RISE_M / sc, RAY_REACH_M / sc
    rise = low if top_z is None else min(max(top_z - point[2], low), high)
    origin = Vector((point[0], point[1], point[2] + rise))
    best = None
    tries = [(o, None) for o in ctx.rendered_list] + [(o, matrix) for _key, o, matrix in ctx.instances]
    for o, placed in tries:
        if o.type != "MESH" or o.name_full in own:
            continue
        ev = o.evaluated_get(ctx.dg)
        matrix = placed if placed is not None else ev.matrix_world
        inv = matrix.inverted(False)  # without a fallback a singular matrix raises
        if inv is False:  # scaled to nothing: there is nothing to stand on
            continue
        hit, loc, _n, _i = ev.ray_cast(inv @ origin, (inv.to_3x3() @ Vector((0, 0, -1))).normalized())
        if not hit:
            continue
        world = matrix @ loc
        if best is None or world.z > best[0].z:
            pos, rot, _scale = matrix.decompose()
            best = (world, Matrix.LocRotScale(pos, rot, None).inverted(), o)
    if best is None:
        return None, None, None
    to_local = best[1]

    def place(p):
        q = to_local @ Vector(p)
        return [_r(q.x * sc), _r(q.y * sc)]

    return _r(best[0].z * sc), place(point), [place(p) for p in also]


def _sole_ends(o, dg, sole):
    """The two points of a part's sole (world, Blender units) that are furthest apart along the sole's long axis: the
    horizontal direction of the part's own longer local x or y extent, so a rotated part still gets its own axis, and
    any shape of sole (a foot, a paw, a wheel, a pad) has a heel and a toe. A round or point-like sole gives two close
    points (or one), which is the centre rule again."""
    ev = o.evaluated_get(dg)
    box = np.array([tuple(c) for c in ev.bound_box], dtype=float)
    span = box.max(axis=0) - box.min(axis=0)
    rot = np.array(ev.matrix_world, dtype=float)[:3, :3]
    # the spans are local, before the object's scale: weigh each by how far its axis reaches across the ground
    long_x = span[0] * np.hypot(*rot[:2, 0]) >= span[1] * np.hypot(*rot[:2, 1])
    axis = rot[:, 0] if long_x else rot[:, 1]
    axis = np.array([axis[0], axis[1]])
    norm = np.hypot(*axis)
    axis = axis / norm if norm > _EPS else np.array([1.0, 0.0])
    along = sole[:, 0] * axis[0] + sole[:, 1] * axis[1]
    return sole[int(along.argmin())], sole[int(along.argmax())]


def _add_feet(ctx, name, found, entry) -> None:
    """Add `feet` to the character's per-drawing sample: `{part: [sole_z_m, seen, None, support_z_m, place_m, ends_m]}` for each
    contact part (`clay_geometry.is_contact`) that renders and matches no exclude glob (the key is left out when there
    is none). The support and the place on it come from `_support` (None where nothing is under the part). The visible pixels are filled in by `visible_areas`."""
    feet: dict = {}
    own = {o.name_full for o in found["parts_fn"]()}
    for o in _parts(ctx, found):
        if not geo.is_contact(o.name, name):
            continue
        pts, _src = _object_points(o, ctx.dg)
        if not len(pts):
            continue
        x, y, d = _screen(ctx, pts)
        front = d > _EPS
        seen = _box_seen(x[front], y[front])[1] if front.any() else 0.0
        zmin = pts[:, 2].min()
        sole = pts[pts[:, 2] <= zmin + SOLE_BAND_M / ctx.unit_scale]
        low = (sole[:, 0].mean(), sole[:, 1].mean(), zmin)
        heel, toe = _sole_ends(o, ctx.dg, sole)
        z, place, ends = _support(ctx, low, own, pts[:, 2].max(), also=(heel, toe))
        feet[o.name] = [_r(zmin * ctx.unit_scale), seen, None, z, place, ends]
    if feet:
        entry["feet"] = feet


# ---------------------------------------------------------------- the head

def head_part(objects, name: str, suffix: str):
    """The character's `<name>_<suffix>` object (a `.001` copy counts), or None."""
    want = f"{name}_{suffix}".lower()
    return next((o for o in objects if o.name.lower().split(".")[0] == want), None)


def _middle(o, dg) -> Vector:
    """The middle of what an object draws, in scene units; an empty's own place. A mesh's origin need not be in it:
    parts separated from one model keep the model's."""
    if o.type == "EMPTY":
        return o.evaluated_get(dg).matrix_world.translation.copy()
    points, _source = _object_points(o, dg)
    return Vector(points.mean(axis=0))


def head_view(objects, name: str, centre, lens, dg, scale: float) -> "dict | None":
    """Where the head of `<name>_head` faces against the lens, or None when the angle cannot be told. `centre` is the
    head's centre and `lens` the camera's place, in metres. The head faces from its centre to the middle of
    `<name>_eye_L` and `_eye_R`, or along its local -Y when the eyes are not both there. "lens_deg" is 0 into the
    lens, 90 in profile and 180 away; "yaw_deg" is the same seen from above, positive when turned to the camera's
    right. The motion facts of a driver and the clay measurement both use it."""
    head = head_part(objects, name, "head")
    eyes = [head_part(objects, name, "eye_L"), head_part(objects, name, "eye_R")]
    if all(eyes):
        mid = sum((_middle(e, dg) for e in eyes), Vector()) / 2 * scale
        forward, source = mid - Vector(centre), "eyes"
    else:
        forward, source = head.evaluated_get(dg).matrix_world.to_3x3() @ Vector((0, -1, 0)), "head"
    to_lens = Vector(lens) - Vector(centre)
    if forward.length < 1e-9 or to_lens.length < 1e-9:
        return None
    flat_f, flat_l = forward.to_2d(), to_lens.to_2d()
    yaw = math.degrees(math.atan2(flat_l.x * flat_f.y - flat_l.y * flat_f.x, flat_l.dot(flat_f)))
    return {"centre": [_r(v) for v in centre], "lens_deg": _r(math.degrees(forward.angle(to_lens)), 1),
            "yaw_deg": _r(yaw, 1), "source": source}


def _add_head(ctx, name, found, entry) -> None:
    """Add `head` to the character's per-drawing sample: `head_view` of its `<name>_head` with "on_screen" and
    "hidden_by" (what stands between the lens and the head), or None when no head renders on this drawing."""
    parts = _parts(ctx, found)
    head = head_part(parts, name, "head")
    entry["head"] = None
    if head is None:
        return
    pts, _src = _object_points(head, ctx.dg)
    if not len(pts):
        return
    centre = pts.mean(axis=0)
    lens = ctx.cam["obj"].matrix_world.translation
    sc = ctx.unit_scale
    seen = head_view(found["parts_fn"](), name, [v * sc for v in centre], lens * sc, ctx.dg, sc)
    if seen is None:
        return
    x, y, d = _screen(ctx, centre[None, :])
    seen["on_screen"] = bool(d[0] > _EPS and 0 <= x[0] <= 1 and 0 <= y[0] <= 1)
    seen["hidden_by"] = _in_the_way(ctx, lens, Vector(centre), {o.name_full for o in found["parts_fn"]()})
    entry["head"] = seen


def _in_the_way(ctx, origin, point, own) -> "str | None":
    """The name of a rendered mesh, not one of `own`, that the line from `origin` to `point` passes through before it
    gets there."""
    nearest, who = (point - origin).length - 0.02 / ctx.unit_scale, None
    tries = [(o, None) for o in ctx.rendered_list] + [(o, matrix) for _key, o, matrix in ctx.instances]
    for o, placed in tries:
        if o.type != "MESH" or o.name_full in own:
            continue
        ev = o.evaluated_get(ctx.dg)
        matrix = placed if placed is not None else ev.matrix_world
        inv = matrix.inverted(False)  # without a fallback a singular matrix raises
        if inv is False:  # scaled to nothing: it hides nothing
            continue
        hit, loc, _n, _i = ev.ray_cast(inv @ origin, (inv.to_3x3() @ (point - origin)).normalized())
        if hit and (matrix @ loc - origin).length < nearest:
            nearest, who = (matrix @ loc - origin).length, o.name
    return who


def _cast_objects(ctx) -> set:
    """name_full of every object of every character instance: none of them is a set object."""
    if ctx.cast_objects is None:
        names: set = set()
        for found in ctx.found.values():
            for inst in (found or {}).get("instances", []):
                names.update(o.name_full for o in inst["objects"]())
        ctx.cast_objects = names
    return ctx.cast_objects


def _track(ctx, o, key=None):
    """The set record of object `o` (kept under `key`, default its name), made on first sight, or None when it is
    not a candidate: it renders, is no part of a character, and is a kind and has a rule the clay colours."""
    key = key or o.name
    if key in ctx.set_track:
        return ctx.set_track[key]
    rec = None
    if (o.name_full not in _cast_objects(ctx) and o.type != "CURVES"
            and clay_scene.clay_renderable(o, ctx.dg)):
        look = clay_values.look_of(o.name, ctx.spec)
        if look is not None:
            excluded = _excluded(ctx, o) or not clay_values.rule_measured(o.name, ctx.spec)
            rec = {"role": look.role, "grey": look.grey, "colour": look.colour, "excluded": excluded,
                   "ext": None, "centres": [], "rows": {}, "corners0": None, "corner_d": 0.0,
                   "lo": None, "hi": None}
    ctx.set_track[key] = rec
    return rec


def _corners(o, dg, matrix=None):
    """The 8 evaluated bound_box corners of `o` in world space (Blender units), (8, 3). `matrix` is the world
    matrix to use instead of the object's own (an instance's)."""
    ev = o.evaluated_get(dg)
    m = np.array(matrix if matrix is not None else ev.matrix_world, dtype=float)
    local = np.array([tuple(c) for c in ev.bound_box], dtype=float)
    return local @ m[:3, :3].T + m[:3, 3]


def _box_seen(x, y):
    """(box [l, t, r, b], seen) of frame positions, unclipped."""
    l, r, t, b = x.min(), x.max(), y.min(), y.max()
    area = (r - l) * (b - t)
    iw, ih = max(0.0, min(r, 1.0) - max(l, 0.0)), max(0.0, min(b, 1.0) - max(t, 0.0))
    seen = iw * ih / area if area > _EPS else (1.0 if 0 <= l <= 1 and 0 <= t <= 1 else 0.0)
    return [_r(l), _r(t), _r(r), _r(b)], _r(seen)


def sample_set_objects(ctx) -> dict:
    """The set's candidates on this drawing, `{name: {box, seen, depth_range, behind}}`. Every candidate that is
    not excluded is sampled, because what it is (ground, moving, backdrop, mass) is only known once the shot has
    been seen; `classify` prunes the rows at the end. Also records each candidate's world centre."""
    out: dict = {}
    for o in ctx.rendered_list:
        rec = _track(ctx, o)
        if rec is not None and not rec["excluded"]:
            out[o.name] = _set_row(ctx, rec, _corners(o, ctx.dg))
    for key, o, matrix in ctx.instances:
        rec = _track(ctx, o, key)
        if rec is not None and not rec["excluded"]:
            out[key] = _set_row(ctx, rec, _corners(o, ctx.dg, matrix))
    return out


def _set_row(ctx, rec, pts) -> dict:
    """The sample of one candidate from its world corners; recorded on `rec` for this drawing."""
    sc = ctx.unit_scale
    lo, hi = pts.min(axis=0), pts.max(axis=0)
    if rec["ext"] is None:
        rec["ext"] = [float(v * sc) for v in hi - lo]
    rec["centres"].append((lo + hi) / 2.0 * sc)
    rec["lo"] = lo * sc if rec["lo"] is None else np.minimum(rec["lo"], lo * sc)
    rec["hi"] = hi * sc if rec["hi"] is None else np.maximum(rec["hi"], hi * sc)
    if rec["corners0"] is None:
        rec["corners0"] = pts * sc
    rec["corner_d"] = max(rec["corner_d"], float(np.linalg.norm(pts * sc - rec["corners0"], axis=1).max()))
    x, y, d = _screen(ctx, pts)
    front = d > _EPS
    if not front.any():
        row = {"box": None, "seen": None, "depth_range": [_r(d.min() * sc), _r(d.max() * sc)], "behind": True}
    else:
        box, seen = _box_seen(x[front], y[front])
        row = {"box": box, "seen": seen, "depth_range": [_r(d[front].min() * sc), _r(d[front].max() * sc)],
               "behind": False}
    rec["rows"][len(ctx.drawings)] = row
    return row


def _instances(ctx):
    """`(key, object, world matrix)` of each object a collection-instancing object puts in the shot, from the
    depsgraph's instances, so each is measured where it stands and not at its source collection. The key is
    `<instancer>/<object>` (`#2`, `#3` ... when one instancer shows an object more than once)."""
    count: dict = {}
    for inst in ctx.dg.object_instances:
        parent = inst.parent
        if not inst.is_instance or parent is None or parent.instance_type != "COLLECTION" \
                or parent.name_full not in ctx.rendered:
            continue
        o = inst.object.original
        if o.hide_render:
            continue
        base = f"{parent.name}/{o.name}"
        count[base] = count.get(base, 0) + 1
        yield (base if count[base] == 1 else f"{base}#{count[base]}"), o, inst.matrix_world.copy()


def _cover(row) -> float:
    """The share of the frame a sampled box covers."""
    if row is None or row["box"] is None:
        return 0.0
    l, t, r, b = row["box"]
    return max(0.0, min(r, 1.0) - max(l, 0.0)) * max(0.0, min(b, 1.0) - max(t, 0.0))


def classify(ctx) -> dict:
    """Give every candidate its kind, once, in this order: `excluded` (the rule's `"measure": false` or an exclude
    glob); `moving` (its centre or any bound_box corner moves more than STATIC_EPS_M over the shot, so an object
    that only turns in place moves); `ground` (still, and the role is `ground`, or it is flat and wide: thinner than
    FLAT_RATIO of its larger horizontal extent, and that extent at least WIDE_BODIES tallest characters); `backdrop` (its box covers BACKDROP_COVER of the frame on at least
    BACKDROP_SHARE of the drawings); `mass` (the rest). Keeps the MAX_MASSES most-often-seen masses in the
    per-drawing `set` samples and drops every other object from them. What an object is and how it behaves are
    separate: `ground` (a boolean on every entry) says it is a floor or a flat wide object whatever it does, so a
    trapdoor or a sliding floor panel is `kind` `moving` with `ground` true. Returns `set_objects`."""
    tallest = max((c["ext_m"][2] for d in ctx.drawings for c in d["chars"].values() if c.get("ext_m")), default=0.0)
    n = len(ctx.drawings)
    objs: dict = {}
    for name, rec in sorted(ctx.set_track.items()):
        if rec is None:
            continue
        entry = {"role": rec["role"], "grey": rec["grey"], "colour": rec["colour"], "kind": "excluded",
                 "ground": False, "moved_m": None, "corners_moved_m": None}
        objs[name] = entry
        if rec["excluded"]:
            continue
        c = rec["centres"]
        entry["moved_m"] = _r(max((float(np.linalg.norm(p - c[0])) for p in c), default=0.0))
        entry["corners_moved_m"] = _r(rec["corner_d"])
        entry["world_box"] = [_r(v) for v in (*rec["lo"], *rec["hi"])]
        ext = rec["ext"] or [0.0, 0.0, 0.0]
        wide = max(ext[0], ext[1])
        entry["ground"] = rec["role"].lower() == "ground" or (tallest > 0 and wide >= WIDE_BODIES * tallest
                                                               and ext[2] < FLAT_RATIO * wide)
        if max(entry["moved_m"], entry["corners_moved_m"]) > STATIC_EPS_M:
            entry["kind"] = "moving"
        elif entry["ground"]:
            entry["kind"] = "ground"
        elif n and sum(1 for i in range(n) if _cover(rec["rows"].get(i)) >= BACKDROP_COVER) >= BACKDROP_SHARE * n:
            entry["kind"] = "backdrop"
        else:
            entry["kind"] = "mass"
    masses = [k for k, v in objs.items() if v["kind"] == "mass"]
    masses.sort(key=lambda k: (-sum(1 for r in ctx.set_track[k]["rows"].values()
                                    if r["box"] is not None and (r["seen"] or 0) > 0), k))
    keep = set(masses[:MAX_MASSES])
    for k in masses[MAX_MASSES:]:
        objs[k]["sampled"] = False
    for row in ctx.drawings:
        row["set"] = {k: v for k, v in row["set"].items() if k in keep}
    return objs


def _classified(ctx) -> dict:
    """`classify`'s result, made once (it prunes the rows it classifies)."""
    if ctx.set_objects is None:
        ctx.set_objects = classify(ctx)
    return ctx.set_objects


# ---------------------------------------------------------------- the pass

def sample_characters(ctx, local) -> dict:
    """{name: sample} for every cast name that was found; the frame is already set and ctx.cam is current."""
    out = {}
    for name, found in ctx.found.items():
        if found is None:
            continue
        entry = _character_sample(ctx, found)
        _add_facing(ctx, name, found, entry)
        _add_feet(ctx, name, found, entry)
        _add_head(ctx, name, found, entry)
        out[name] = entry
    return out


def sample(ctx, local) -> dict:
    """Measure the drawing at local frame `local`. Call it after scene.frame_set and before the render."""
    scene = ctx.scene
    ctx.dg = bpy.context.evaluated_depsgraph_get()
    ctx.rendered = {o.name_full for o in clay_scene.rendered_objects(scene)}
    ctx.rendered_list = clay_scene.rendered_objects(scene, direct=True)  # instanced ones are measured as instances
    ctx.instances = list(_instances(ctx))
    ctx.instance_lists.append(ctx.instances)
    ctx.instance_keys.update(key for key, _o, _m in ctx.instances)
    _camera_state(ctx)
    row = {"i": len(ctx.drawings), "frame": scene.frame_current, "t": round((local - 1) / FPS, 4),
           "camera": ctx.cam["name"],
           "chars": sample_characters(ctx, local), "set": sample_set_objects(ctx)}
    ctx.drawings.append(row)
    return row


def _character_summary(ctx) -> dict:
    out = {}
    for name in ctx.cast_names:
        found = ctx.found.get(name)
        if found is None:
            out[name] = {"instances": [], "found_by": None, "unmeasured": True, "facing_source": None}
            continue
        names = [i["name"] for i in found["instances"]]
        source = facing_source(ctx, name, found)
        entry = {"instances": names, "found_by": found["found_by"], "unmeasured": False,
                 "facing_source": source.name if source is not None else None}
        feet = sorted(o.name for o in found["parts_fn"]() if geo.is_contact(o.name, name) and not _excluded(ctx, o))
        if feet:
            entry["feet"] = feet
        head = head_part(found["parts_fn"](), name, "head")
        entry["head"] = None if head is None else head.name
        if len(names) > 1:
            entry["note"] = f"{len(names)} instances; the first ({names[0]}) is measured"
        out[name] = entry
    return out


def finish(ctx) -> dict:
    """The measure.json contents (schema 1)."""
    set_objects = _classified(ctx)
    data = {"schema": SCHEMA, "frame_start": ctx.frame_start, "step": ctx.step, "size": list(ctx.size),
            "unit_scale": ctx.unit_scale, "camera_names": list(ctx.camera_names), "drawings": ctx.drawings,
            "characters": _character_summary(ctx), "set_objects": set_objects}
    if ctx.vis_size is not None:
        data["vis_size"] = ctx.vis_size
    if ctx.vis_error is not None:
        data["vis_error"] = ctx.vis_error
    if ctx.vis_uncounted:
        data["vis_uncounted"] = list(ctx.vis_uncounted)
    return data


# ---------------------------------------------------------------- the visible-area pass

def _id_key(ctx, name):
    """The key `name` (a part, or a set key) has in the id table: the instance key for an object a collection instance
    draws, else the object's name_full; None when it names neither."""
    if name in ctx.instance_keys:
        return name
    o = bpy.data.objects.get(name)
    return o.name_full if o is not None else None


def _foot_targets(ctx) -> list:
    """Per drawing, `[(part name, its [sole_z, seen, vis_px] list)]` of the feet the pass counts."""
    return [[(part, vals) for entry in d["chars"].values() for part, vals in (entry.get("feet") or {}).items()]
            for d in ctx.drawings]


def _still_pieces(objs: dict) -> list:
    """Names of the still set pieces the pass counts: the masses kept in the samples and the pieces of ground."""
    return [k for k, v in objs.items() if v["kind"] == "ground" or (v["kind"] == "mass" and v.get("sampled", True))]


def _render_ids(path):
    """Render the scene to `path` and read it back: (the (h, w, 3) uint8 image, [w, h])."""
    bpy.ops.render.render(write_still=True)
    img = bpy.data.images.load(path, check_existing=False)
    try:
        img.colorspace_settings.name = "Non-Color"
        w, h = img.size
        px = np.empty(w * h * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
    finally:
        bpy.data.images.remove(img)
    return np.rint(px.reshape(h, w, 4)[..., :3] * 255.0).astype(np.uint8), [int(w), int(h)]


_VIEW_PROPS = ("type", "lens", "sensor_width", "sensor_height", "sensor_fit", "shift_x", "shift_y", "clip_start",
               "clip_end", "ortho_scale")


def _camera_view(scene, dg) -> dict:
    """The scene camera as it is on this frame: its world matrix and the lens values that decide what it sees."""
    ev = scene.camera.evaluated_get(dg)
    return {"matrix": ev.matrix_world.copy(), **{k: getattr(ev.data, k) for k in _VIEW_PROPS}}


def _set_view(helper, view) -> None:
    for k in _VIEW_PROPS:
        setattr(helper.data, k, view[k])
    helper.matrix_world = view["matrix"]


PROXY_COLLECTION = "story_shorts_id_proxies"


class _IdScene:
    """The scene as the id passes draw it. Workbench draws every object a collection instance holds in the
    instancer's one colour, so for the passes each instancer is hidden from render and each instance is drawn as a
    proxy: a plain object of its own, in a temporary collection, placed where the instance stands. A proxy shares
    the source's mesh, or holds a copy of its evaluated mesh when the source has modifiers or shape keys (or is not
    a mesh). `ids` maps an id key (a plain object's name_full, or an instance key) to its id; 0 is past MAX_ID, drawn
    black and not counted. `close` removes everything made and puts the instancers back."""

    def __init__(self, ctx):
        self.ctx = ctx
        self.ids: dict = {}
        self.proxies: dict = {}  # instance key -> proxy object
        self.copies: dict = {}  # instance key -> the mesh copy its proxy holds
        self.instancers = [(o, o.hide_render) for o in bpy.data.objects
                           if o.instance_type == "COLLECTION" and o.instance_collection is not None]
        self.coll = bpy.data.collections.new(PROXY_COLLECTION)
        ctx.scene.collection.children.link(self.coll)

    def _mesh(self, dg, key, o):
        """The mesh a proxy of `o` draws, or None when there is none to draw."""
        if o.type == "MESH" and not o.modifiers and not o.data.shape_keys:
            return o.data
        try:
            return bpy.data.meshes.new_from_object(o.evaluated_get(dg), depsgraph=dg)
        except (RuntimeError, TypeError, ValueError):
            return None

    def _place(self, dg, instances, hide: set) -> None:
        live = set()
        for key, o, matrix in instances:
            mesh = self._mesh(dg, key, o)
            if mesh is None:
                continue
            p = self.proxies.get(key)
            old = self.copies.get(key)
            if p is None:
                p = bpy.data.objects.new(f"story_shorts_id_{len(self.proxies)}", mesh)
                self.coll.objects.link(p)
                self.proxies[key] = p
            elif p.data is not mesh:
                p.data = mesh
            if mesh is not o.data:
                self.copies[key] = mesh
            if old is not None and old is not mesh:
                bpy.data.meshes.remove(old)
            p.matrix_world = matrix
            p.hide_render = o.name_full in hide
            live.add(key)
        for key, p in self.proxies.items():
            if key not in live:
                p.hide_render = True

    def _paint(self, key, o) -> None:
        if key not in self.ids:
            self.ids[key] = len(self.ids) + 1 if len(self.ids) < clay_ids.MAX_ID else 0
        r, g = clay_ids.id_rgb(self.ids[key]) if self.ids[key] else (0, 0)
        o.color = (*clay_values.linear_rgb((r / 255.0, g / 255.0, 0.0)), 1.0)

    def draw(self, i: int, cast_hidden: bool = False) -> None:
        """Make drawing `i`'s frame ready to render (the frame is already set): the instancers hidden, each proxy where
        its instance stands on that drawing (those of the cast hidden with `cast_hidden`), every object given its id."""
        ctx = self.ctx
        for o, _was in self.instancers:  # after the frame is set, so a keyed hide_render cannot undo it
            o.hide_render = True
        hide = _cast_objects(ctx) if cast_hidden else set()
        self._place(bpy.context.evaluated_depsgraph_get(), ctx.instance_lists[i], hide)
        mine = {p.name for p in self.proxies.values()}
        for o in clay_scene.rendered_objects(ctx.scene, direct=True):
            if o.name not in mine:
                self._paint(o.name_full, o)
        for key, p in self.proxies.items():
            self._paint(key, p)

    def close(self) -> None:
        for o, was in self.instancers:
            o.hide_render = was
        for p in self.proxies.values():
            bpy.data.objects.remove(p)
        for mesh in self.copies.values():
            bpy.data.meshes.remove(mesh)
        bpy.data.collections.remove(self.coll)


def _segments(drawings: list) -> list:
    """Runs of drawing indexes with one camera: a marker cut starts the next run."""
    runs: list = []
    for i, d in enumerate(drawings):
        if runs and drawings[runs[-1][-1]].get("camera") == d.get("camera"):
            runs[-1].append(i)
        else:
            runs.append([i])
    return runs


def _cast_parts(ctx) -> list:
    return [o for found in ctx.found.values() if found is not None for inst in found["instances"]
            for o in inst["objects"]()]


def _held_renders(ctx, idscene, views: list, tmp: str, path: str) -> None:
    """Per drawing, render the ids from that drawing's own view with the scene at the base frame of its camera
    segment (every moving set object at its base pose, an instanced one included) and the characters hidden, into
    `tmp/held_<i>.npy`. The frame is set once per segment; only a helper camera, which has no animation, moves
    between renders."""
    scene = ctx.scene
    helper = bpy.data.objects.new("story_shorts_held_view", bpy.data.cameras.new("story_shorts_held_view"))
    scene.collection.objects.link(helper)
    markers = [(m, m.camera) for m in scene.timeline_markers]  # a marker would rebind the camera at the render
    was_camera = scene.camera
    cast = _cast_parts(ctx)
    try:
        for m, _cam in markers:
            m.camera = None
        for seg in _segments(ctx.drawings):
            scene.frame_set(ctx.drawings[seg[0]]["frame"])
            idscene.draw(seg[0], cast_hidden=True)
            hidden = [(o, o.hide_render) for o in cast]
            try:
                for o, _was in hidden:
                    o.hide_render = True
                scene.camera = helper
                for i in seg:
                    _set_view(helper, views[i])
                    held, _size = _render_ids(path)
                    np.save(os.path.join(tmp, f"held_{i}.npy"), held)
            finally:
                for o, was in hidden:
                    o.hide_render = was
    finally:
        for m, cam in markers:
            m.camera = cam
        scene.camera = was_camera
        scene.collection.objects.unlink(helper)
        data = helper.data
        bpy.data.objects.remove(helper)
        bpy.data.cameras.remove(data)


def _visible_areas(ctx) -> None:
    scene = ctx.scene
    objs = _classified(ctx)  # prunes the set rows to the masses first
    feet = _foot_targets(ctx)
    pieces = _still_pieces(objs)
    movers = [k for k, v in objs.items() if v["kind"] == "moving"]
    held = bool(pieces and movers)
    if not (any(feet) or held):
        return
    size = None
    views = []
    tmp = tempfile.mkdtemp(prefix="story_shorts_ids_")
    idscene = _IdScene(ctx)
    try:
        path = os.path.join(tmp, "ids.png")
        clay_scene.use_id_look(scene)
        scene.render.filepath = path
        for i, d in enumerate(ctx.drawings):
            scene.frame_set(d["frame"])
            idscene.draw(i)
            if held:
                views.append(_camera_view(scene, bpy.context.evaluated_depsgraph_get()))
            full, size = _render_ids(path)
            np.save(os.path.join(tmp, f"full_{i}.npy"), full)
        if held:
            _held_renders(ctx, idscene, views, tmp, path)
        ids = dict(idscene.ids)
        top = max(ids.values(), default=0)
        piece_ids = {ids.get(_id_key(ctx, n)) for n in pieces} - {None}
        mover_ids = {ids.get(_id_key(ctx, n)) for n in movers} - {None}
        seen = []  # per drawing: (counts per id in the full pass, the same in the held pass or None, covered, uncovered, {(piece, mover): (far, edge)})
        for i in range(len(ctx.drawings)):
            full = np.load(os.path.join(tmp, f"full_{i}.npy"))
            if held:
                held_img = np.load(os.path.join(tmp, f"held_{i}.npy"))
                uncovered = clay_ids.cover_counts(full, held_img, top)
                radius = clay_ids.far_radius(full.shape[:2])
                apart = {pair: (clay_ids.far_counts(full, held_img, *pair, radius),
                                clay_ids.edge_counts(full, held_img, *pair))
                         for pair in uncovered if pair[0] in piece_ids and pair[1] in mover_ids}  # only what is read
                seen.append((clay_ids.id_counts(full, top), clay_ids.id_counts(held_img, top),
                             clay_ids.cover_counts(held_img, full, top), uncovered, apart))
            else:
                seen.append((clay_ids.id_counts(full, top), None, {}, {}, {}))
    finally:
        idscene.close()
        shutil.rmtree(tmp, ignore_errors=True)

    def id_of(name):
        return ids.get(_id_key(ctx, name))

    for found, (counts, *_rest) in zip(feet, seen):  # all or nothing: only when every drawing counted
        for name, vals in found:
            vals[2] = counts[id_of(name)] if id_of(name) else None
    for d, (counts, held_counts, covered, uncovered, apart) in zip(ctx.drawings, seen):
        cover = {}
        for name in pieces if held else ():
            under = id_of(name)
            if not under:
                continue
            mover_ids = {mv: id_of(mv) for mv in movers}
            by = {mv: covered.get((under, m_id), 0) for mv, m_id in mover_ids.items() if m_id}
            unc = {mv: uncovered.get((under, m_id), 0) for mv, m_id in mover_ids.items() if m_id}
            by, unc = {k: v for k, v in by.items() if v}, {k: v for k, v in unc.items() if v}
            if counts[under] or held_counts[under] or by or unc:
                cover[name] = {"vis_px": counts[under], "held_px": held_counts[under], "by": by, "unc": unc}
                for field, at in (("far", 0), ("edge", 1)):
                    got = {mv: apart[(under, m_id)][at] for mv, m_id in mover_ids.items()
                           if m_id and unc.get(mv) and apart.get((under, m_id), (0, 0))[at]}
                    if got:
                        cover[name][field] = got
        if cover:
            d["cover"] = cover
    wanted = (pieces + movers if held else []) + sorted({n for found in feet for n, _v in found})
    ctx.vis_uncounted = sorted({n for n in wanted if not id_of(n)})
    ctx.vis_size = size


def visible_areas(ctx) -> None:
    """Count the pixels each still set piece shows, and what each moving set object covers of it, and the
    pixels a mover uncovers (shown in the full pass but hidden at the first pose), on every
    drawing, into `cover`, and the pixels each foot shows; see the module docstring. Never raises: a failure is
    kept as `ctx.vis_error` and nothing is written."""
    try:
        _visible_areas(ctx)
    except Exception as e:
        ctx.vis_size = None
        ctx.vis_uncounted = []
        ctx.vis_error = f"{type(e).__name__}: {e}"
