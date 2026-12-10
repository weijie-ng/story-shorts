"""Scene helpers for scripts run inside Blender: append a collection, set up output, turn a shot into clay.

Imports bpy: use from Blender only. Paths handed to Blender are made absolute here, because a relative render
path is resolved against the drive root in headless Blender, not against the working folder.
"""
import math
import os

import bpy
from mathutils import Vector

from story_shorts import clay_ids, clay_values
from story_shorts.media import FPS, frame_size

CLAY_MATERIAL = "story_shorts_clay"
CLAY_WORLD = "story_shorts_clay_world"
CLAY_KEY = "story_shorts_clay_key"

# Studio (lit) clay. Each element keeps its grey as its base colour and is shaded around it, so form reads.
# The key light comes from the upper left, in front of the subject, and is fixed to the camera, as Workbench's
# studio light is when world-space lighting is off.
LIGHT_DIRECTION = (-0.4, 0.45, 0.8)  # towards the key light, in camera space (x right, y up, z to the camera)
SHADOW_INTENSITY = 0.6  # Workbench: how dark the shadowed side and cast shadows get (0 none, 1 black)
# Workbench's studio light renders a lit sphere at about 0.31 of its base colour (linear, measured on Blender 5.3);
# +1.68 EV brings the sphere's mean back to its base. The world colour is divided by the same factor.
WORKBENCH_EXPOSURE = 1.68
# EEVEE (when the shot has depth of field): diffuse object-colour material, a sun key fixed to the camera and an
# even ambient that lights the objects but is not what the camera sees. Ambient 0.45 plus key 2.9 put a lit
# sphere's mean at its base colour (measured on Blender 5.3).
EEVEE_AMBIENT = 0.45
EEVEE_KEY = 2.9
EEVEE_KEY_ANGLE = 10.0  # degrees: a softish shadow edge
# object types that always need a grey when they render, and types that need one only when they have faces
# (a bare curve, such as a camera path, renders nothing)
_ALWAYS = ("MESH", "POINTCLOUD")
_IF_FACES = ("CURVE", "SURFACE", "META", "FONT")
SOURCE_KEY = "story_shorts_source"  # custom property of an appended collection: the name it was appended by
CLAY_KIND_KEY = "story_shorts_clay_kind"  # custom property of the scene apply_clay painted: "colour" or "grey"


class ClayError(RuntimeError):
    """The clay cannot draw this scene correctly; the message says what to change."""


def append_collection(blend: str, name: str):
    """Append collection `name` from `blend` (a copy, not a link, so its objects can be edited) into the
    current scene. Returns the appended collection."""
    path = os.path.abspath(blend)
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        if name not in src.collections:
            raise ValueError(f"{path} has no collection {name!r}; it has: {', '.join(src.collections) or 'none'}")
        dst.collections = [name]
    coll = dst.collections[0]
    coll[SOURCE_KEY] = name  # a second append is renamed `name.001`; the measurement finds it by this stamp
    scene = bpy.context.scene
    if coll.name not in scene.collection.children:
        scene.collection.children.link(coll)
    return coll


def setup_output(scene, aspect: str, res: str, fps: int = FPS) -> None:
    """Frame size for the film's shape (`aspect` "9:16" or "16:9", `res` "360p" or "720p"), fps, and 8-bit
    RGB PNG stills."""
    r = scene.render
    r.resolution_x, r.resolution_y = frame_size(aspect, res)
    r.resolution_percentage = 100
    r.pixel_aspect_x = r.pixel_aspect_y = 1.0
    r.use_border = False
    r.fps, r.fps_base = fps, 1.0
    im = r.image_settings
    if hasattr(im, "media_type"):  # Blender 5.x
        im.media_type = "IMAGE"
    im.file_format = "PNG"
    im.color_mode = "RGB"
    im.color_depth = "8"


def uses_dof(scene) -> bool:
    """True when the scene camera, or a camera bound to a timeline marker, has depth of field on."""
    cams = [scene.camera] + [m.camera for m in scene.timeline_markers if m.camera]
    return any(c is not None and c.type == "CAMERA" and c.data.dof.use_dof for c in cams)


def enable_viewport(scene) -> None:
    """Clear "Disable in Viewports" on every object in the view layers' collections that are not excluded (and on
    what they instance), and on every collection. The render ignores it, but the viewport depsgraph (which the
    measurement and the animation read) leaves such objects unevaluated: at their saved pose and mesh, and with
    a keyed `hide_render` stuck at its saved value. So this must reach objects that are hidden for render on the
    saved frame too, not only the ones that render now. Safe: the clay render never saves the .blend."""
    def show(o):
        o.hide_viewport = False
        if o.instance_type == "COLLECTION" and o.instance_collection:
            for inner in list(o.instance_collection.all_objects):  # a list: setting a flag while walking it can yield None
                inner.hide_viewport = False

    def walk(lc):
        if lc.exclude:
            return
        for o in lc.collection.objects:
            show(o)
        for child in lc.children:
            walk(child)

    for layer in scene.view_layers:
        walk(layer.layer_collection)
    for c in bpy.data.collections:
        c.hide_viewport = False
    bpy.context.view_layer.update()


def _rendered_objects(scene, direct: bool = False) -> list:
    """Objects that render: not hidden from render, in a collection that is neither excluded nor hidden from
    render in a view layer used for rendering, or inside a collection instanced by such an object (left out with
    `direct`: only the objects that sit in those collections themselves)."""
    found: dict = {}

    def add(o):
        if o.hide_render or o.name_full in found:
            return
        found[o.name_full] = o
        if not direct and o.instance_type == "COLLECTION" and o.instance_collection:
            for inner in list(o.instance_collection.all_objects):  # a list: setting a flag while walking it can yield None
                add(inner)

    def walk(lc):
        if lc.exclude or lc.collection.hide_render:
            return
        for o in lc.collection.objects:
            add(o)
        for child in lc.children:
            walk(child)

    for layer in scene.view_layers:
        if layer.use:
            walk(layer.layer_collection)
    return list(found.values())


def rendered_objects(scene, direct: bool = False) -> list:
    """Objects that render on the scene's current frame (see `_rendered_objects`)."""
    return _rendered_objects(scene, direct)


def _instanced_objects(top) -> list:
    """Every object a collection-instancing object draws, through instances inside instances. `hide_render` is
    not looked at: the caller keeps the objects that render."""
    found: dict = {}
    stack = [top]
    while stack:
        o = stack.pop()
        if o.instance_type == "COLLECTION" and o.instance_collection:
            for inner in list(o.instance_collection.all_objects):  # a list: setting a flag while walking it can yield None
                if inner.name_full not in found:
                    found[inner.name_full] = inner
                    stack.append(inner)
    return list(found.values())


def _rendered_in_shot(scene) -> list:
    """Every object that renders on any frame from frame_start to frame_end: `hide_render` can be keyed, so an
    object hidden on the saved frame may still render later. The scene is left on the frame it was on."""
    current = scene.frame_current
    found: dict = {}
    try:
        for frame in range(scene.frame_start, scene.frame_end + 1):
            scene.frame_set(frame)
            for o in _rendered_objects(scene):
                found.setdefault(o.name_full, o)
    finally:
        scene.frame_set(current)
    return list(found.values())


def _has_faces(o, depsgraph) -> bool:
    ev = o.evaluated_get(depsgraph)
    try:
        mesh = ev.to_mesh()
    except RuntimeError:
        return True
    try:
        return mesh is not None and len(mesh.polygons) > 0
    finally:
        ev.to_mesh_clear()


def clay_renderable(o, depsgraph=None) -> bool:
    """True when `o` is a kind of object the clay colours: a mesh or point cloud, or a curve, surface, metaball or
    text that has faces. Hair curves are not (apply_clay hides them)."""
    if o.type in _ALWAYS:
        return True
    if o.type in _IF_FACES:
        return _has_faces(o, depsgraph or bpy.context.evaluated_depsgraph_get())
    return False


def _set_colour(o, rgb: tuple[float, float, float]) -> None:
    try:
        o.color = (*rgb, 1.0)
    except (AttributeError, RuntimeError, TypeError) as e:
        raise RuntimeError(f"cannot set the clay colour of {o.name} ({e}); if it is linked from a library, "
                           "append it instead (append_collection) so the clay can recolour it") from None


def _object_colour_material(lit: bool):
    """One material coloured by each object's colour: diffuse (lit) or emission (flat, unlit)."""
    mat = bpy.data.materials.get(CLAY_MATERIAL) or bpy.data.materials.new(CLAY_MATERIAL)
    nt = mat.node_tree
    nt.nodes.clear()
    info = nt.nodes.new("ShaderNodeObjectInfo")
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    if lit:
        shader = nt.nodes.new("ShaderNodeBsdfDiffuse")
        shader.inputs["Roughness"].default_value = 1.0
    else:
        shader = nt.nodes.new("ShaderNodeEmission")
        shader.inputs["Strength"].default_value = 1.0
    nt.links.new(info.outputs["Color"], shader.inputs["Color"])
    nt.links.new(shader.outputs[0], out.inputs["Surface"])
    return mat


def _world(scene, background: float, ambient: float | None = None) -> None:
    """A plain background of one grey (world.color for Workbench, the Background node for EEVEE). With `ambient`,
    objects are lit by an even white light of that strength while the camera still sees the background grey,
    so a dark or light background does not change how the elements are lit."""
    world = bpy.data.worlds.new(CLAY_WORLD)
    world.color = (background, background, background)
    if world.node_tree is None:
        world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    seen = nt.nodes.new("ShaderNodeBackground")
    seen.inputs["Color"].default_value = (background, background, background, 1.0)
    seen.inputs["Strength"].default_value = 1.0
    out = nt.nodes.new("ShaderNodeOutputWorld")
    if ambient is None:
        nt.links.new(seen.outputs["Background"], out.inputs["Surface"])
    else:
        light = nt.nodes.new("ShaderNodeBackground")
        light.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
        light.inputs["Strength"].default_value = ambient
        path = nt.nodes.new("ShaderNodeLightPath")
        mix = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(path.outputs["Is Camera Ray"], mix.inputs["Fac"])
        nt.links.new(light.outputs["Background"], mix.inputs[1])
        nt.links.new(seen.outputs["Background"], mix.inputs[2])
        nt.links.new(mix.outputs["Shader"], out.inputs["Surface"])
    scene.world = world


def _key_light(scene) -> None:
    """A sun fixed to the scene camera, shining from LIGHT_DIRECTION; the shot's own lights are hidden."""
    for o in scene.objects:
        if o.type == "LIGHT":
            o.hide_render = True
    sun = bpy.data.lights.new(CLAY_KEY, "SUN")
    sun.energy = EEVEE_KEY
    sun.angle = math.radians(EEVEE_KEY_ANGLE)
    key = bpy.data.objects.new(CLAY_KEY, sun)
    scene.collection.objects.link(key)
    key.parent = scene.camera  # set from Python, the parent inverse stays identity: rotation is in camera space
    key.rotation_mode = "QUATERNION"
    key.rotation_quaternion = (-Vector(LIGHT_DIRECTION)).normalized().to_track_quat("-Z", "Y")


def _workbench(scene, lit: bool, background: float) -> None:
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.display.render_aa = "16"
    sh = scene.display.shading
    sh.color_type = "OBJECT"
    sh.background_type = "WORLD"
    sh.show_object_outline = sh.show_specular_highlight = sh.show_xray = sh.use_dof = False
    if lit:  # the tested restyle recipe: studio light, cavity and shadows
        sh.light = "STUDIO"
        sh.use_world_space_lighting = False
        sh.show_cavity = True
        sh.cavity_type = "BOTH"
        sh.cavity_ridge_factor = sh.cavity_valley_factor = 1.0
        sh.show_shadows = True
        sh.shadow_intensity = SHADOW_INTENSITY
        scene.display.light_direction = Vector(LIGHT_DIRECTION).normalized()
        scene.view_settings.exposure = WORKBENCH_EXPOSURE
        _world(scene, background / 2 ** WORKBENCH_EXPOSURE)  # shows as `background` after the exposure
    else:
        sh.light = "FLAT"
        sh.show_cavity = sh.show_shadows = False
        _world(scene, background)


def _eevee(scene, objects, lit: bool, background: float) -> None:
    scene.render.engine = "BLENDER_EEVEE"
    scene.eevee.taa_render_samples = 32
    if lit:
        _world(scene, background, ambient=EEVEE_AMBIENT)
        _key_light(scene)
    else:
        _world(scene, background)
    mat = _object_colour_material(lit)
    for o in objects:
        if not o.material_slots:
            o.data.materials.append(mat)
            continue
        for slot in o.material_slots:
            slot.link = "OBJECT"
            slot.material = mat


def apply_clay(scene, spec: dict) -> list[str]:
    """Turn the scene into the colour-coded and value-coded clay pass and return the names of rendered objects
    with no clay rule.

    Each object that renders on any frame of the shot, mesh (or curve, surface, metaball or text with faces), gets
    its rule's colour (or grey) as its object colour, one uniform base colour per element; hair curves and particle systems are
    hidden (fur and fibres read as noise in clay); the background is the values file's background grey; the view
    transform is Standard. The scene's CLAY_KIND_KEY is the kind of the values file the render used: "colour" when
    any rule has a colour (clay_values.is_colour_film), even on a shot where no rendered object took one, else "grey".
    Renderer: Workbench with object colours, or EEVEE with one object-colour material on every object when the
    camera has depth of field (Workbench depth of field does not render headless).
    Lighting (the values file's "lighting"):
    - "studio" (default): Workbench studio light with cavity and shadows, or EEVEE diffuse with a key light and
      an even ambient. Lit renders shade around the base grey, so pixels are not exactly the grey.
    - "flat": unlit (Workbench flat, or EEVEE emission), so a grey of 0.12 renders as pixel 31.
    Unmapped objects keep their colour; the caller refuses to render while any are listed.
    An object a collection instance draws takes its instancer's colour, so the empty gets the one value of the
    objects it draws; when they differ, ClayError is raised (when no object is unmapped).
    """
    depsgraph = bpy.context.evaluated_depsgraph_get()
    missing: list[str] = []
    flat = []
    painted: dict = {}
    rendered = _rendered_in_shot(scene)
    for o in rendered:
        if o.type == "CURVES":
            o.hide_render = True
            continue
        if not clay_renderable(o, depsgraph):
            continue
        look = clay_values.look_of(o.name, spec)
        if look is None:
            missing.append(o.name)
            continue
        if look.colour is None:  # the same float three times, as the grey clay has always set it
            g = clay_values.linear(look.grey)
            rgb = (g, g, g)
        else:
            rgb = clay_values.linear_rgb(look.srgb)
        painted[o.name_full] = (rgb, look.colour or f"grey {look.grey:g}")
        _set_colour(o, rgb)  # the base colour; studio lighting shades around it
        for m in o.modifiers:  # particle hair renders as fuzz around the grey
            if m.type == "PARTICLE_SYSTEM":
                m.show_render = False
        flat.append(o)
    # An instanced object is drawn in its instancer's object colour, in Workbench and in the EEVEE material
    # alike, and the outermost instancer's when instances nest. So the instancing empty takes the one value of
    # everything it draws, and a collection with several values cannot be drawn.
    mixed: list[str] = []
    for top in rendered:
        if top.instance_type != "COLLECTION" or not top.instance_collection:
            continue
        values: dict = {}  # rounded rgb -> (rgb, label, first object name)
        for inner in _instanced_objects(top):
            got = painted.get(inner.name_full)
            if got is not None:
                values.setdefault(tuple(round(c, 6) for c in got[0]), (*got, inner.name))
        if len(values) == 1:
            _set_colour(top, next(iter(values.values()))[0])
        elif len(values) > 1:
            shown = ", ".join(f"{name} {label}" for _, label, name in values.values())
            mixed.append(f"{top.name} instances objects with different clay values ({shown})")
    # The film's kind, not the shot's: a colour film's set-only shot is colour clay too, as its restyle sentence says
    scene[CLAY_KIND_KEY] = "colour" if clay_values.is_colour_film(spec) else "grey"
    vs = scene.view_settings
    vs.view_transform, vs.look, vs.exposure, vs.gamma = "Standard", "None", 0.0, 1.0
    vs.use_curve_mapping = False
    r = scene.render
    r.film_transparent = False
    r.dither_intensity = 0.0
    r.use_motion_blur = False  # a blur would mix neighbouring greys
    r.use_compositing = r.use_sequencer = False  # the pixels are the scene's greys, nothing on top
    lit = clay_values.lighting(spec) == "studio"
    background = clay_values.linear(float(spec["background"]))
    if uses_dof(scene):
        _eevee(scene, flat, lit, background)
    else:
        _workbench(scene, lit, background)
    if mixed and not missing:  # a missing rule is refused first; the next run reports these
        raise ClayError("; ".join(mixed) + ". A collection instance draws all its objects in one colour: "
                        "append the collection (append_collection) instead of instancing it, "
                        "or give those objects one value")
    return sorted(set(missing))


def use_id_look(scene) -> None:
    """Switch the scene to the object-id look, after the clay is rendered: Workbench, flat light, no cavity,
    shadows, outline, depth of field or anti-aliasing, a black world, the Standard view transform, so that an
    object's colour comes out as the same bytes it was given (`clay_ids.id_rgb`); the long side at
    `clay_ids.ID_LONG_SIDE` pixels. Changes the scene for good: the clay render never saves the .blend, and
    nothing is drawn with this scene afterwards."""
    r = scene.render
    r.engine = "BLENDER_WORKBENCH"
    r.resolution_percentage = clay_ids.id_percentage(r.resolution_x, r.resolution_y)
    r.film_transparent = False
    r.dither_intensity = 0.0
    r.use_motion_blur = False
    r.use_compositing = r.use_sequencer = False
    scene.display.render_aa = "OFF"
    sh = scene.display.shading
    sh.light = "FLAT"
    sh.color_type = "OBJECT"
    sh.background_type = "WORLD"
    sh.show_cavity = sh.show_shadows = sh.show_object_outline = sh.show_specular_highlight = False
    sh.show_xray = sh.use_dof = False
    vs = scene.view_settings
    vs.view_transform, vs.look, vs.exposure, vs.gamma = "Standard", "None", 0.0, 1.0
    vs.use_curve_mapping = False
    world = bpy.data.worlds.new(CLAY_WORLD + "_ids")
    world.color = (0.0, 0.0, 0.0)
    scene.world = world
