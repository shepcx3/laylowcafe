# Lay Low merch turntable for Blender (4.2 or newer). Turns one garment model into the 72 pictures the
# merch page spins through, with the item's real front and back photos wrapped onto it.
#
# 1. Open Blender, import the garment model (File > Import, or drag it in) and select it.
#    It should stand upright with its FRONT facing the Front view (numpad 1).
# 2. Scripting tab > New > paste this file > set the SETTINGS below > Run Script.
# 3. Press F12 to check one picture. Drag the timeline to see other angles. If the print sits too
#    high, low or small, adjust PHOTO_SCALE / PHOTO_OFFSET and run the script again.
# 4. Render > Render Animation (Ctrl+F12) renders all the pictures into OUTPUT_DIR/SLUG/.
#    Send that folder to Shep (or put it in assets/img/merch/turntable/SLUG/).
#
# The photos are the site's own cut-outs: assets/img/merch/NAME-front.webp and NAME-back.webp.
import math
import os

import bpy
import numpy as np
from mathutils import Vector

# ---- SETTINGS -------------------------------------------------------------------------------------
SLUG = "tee-sage"  # the item's name on the site
FRONT = "~/Downloads/tee-sage-front.webp"
BACK = "~/Downloads/tee-sage-back.webp"
OUTPUT_DIR = "~/Desktop/laylow-renders"
ENGINE = "CYCLES"  # "CYCLES" (best) or "EEVEE" (fast)
FRAMES = 72  # pictures per full turn: 72 = one every 5 degrees
RESOLUTION = (1080, 1200)  # width, height (same shape as the site's photos)
SAMPLES = 128  # Cycles quality; 64 is quicker, 256 is cleaner
SHADOW = True  # soft shadow on an invisible floor (Cycles only)
LIGHT = 1.0  # overall brightness: 0.8 darker, 1.2 brighter
PHOTO_SCALE = 1.0  # >1 makes the print bigger on the model
PHOTO_OFFSET = (0.0, 0.0)  # move the photo on the model: (right, up), as a share of the model's size
RENDER_NOW = False  # True renders straight away (used when running Blender from the command line)
# ---------------------------------------------------------------------------------------------------


def photo(path):
    """Load a photo; return it with its item's bounding box in 0..1 texture space and its fabric colour."""
    img = bpy.data.images.load(os.path.expanduser(path), check_existing=True)
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    px = px.reshape(h, w, 4)  # rows run bottom to top
    opaque = px[..., 3] > 0.5
    ys, xs = np.nonzero(opaque)
    box = (xs.min() / w, ys.min() / h, (xs.max() + 1) / w, (ys.max() + 1) / h)
    fabric = np.median(px[..., :3][opaque], axis=0)
    return img, box, tuple(fabric) + (1.0,)


def garments():
    objs = [o for o in bpy.context.selected_objects if o.type == "MESH"]
    return objs or [o for o in bpy.context.scene.objects if o.type == "MESH" and not o.get("laylow_rig")]


def bounds(objs):
    pts = [o.matrix_world @ v.co for o in objs for v in o.data.vertices]
    lo = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    hi = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return lo, hi


def project(obj, lo, hi, box, name, mirror):
    """Planar UVs looking along Y, fitted so the model's outline lines up with the photo's item."""
    me = obj.data
    uv = me.uv_layers.get(name) or me.uv_layers.new(name=name)
    size = hi - lo
    cx, cz = PHOTO_OFFSET
    for loop in me.loops:
        p = obj.matrix_world @ me.vertices[loop.vertex_index].co
        fx = (p.x - lo.x) / size.x
        fz = (p.z - lo.z) / size.z
        if mirror:  # the back photo is seen from behind: the model's right is the photo's left
            fx = 1 - fx
        fx = 0.5 + (fx - 0.5) / PHOTO_SCALE - cx * (1 if not mirror else -1)
        fz = 0.5 + (fz - 0.5) / PHOTO_SCALE - cz
        uv.data[loop.index].uv = (box[0] + fx * (box[2] - box[0]), box[1] + fz * (box[3] - box[1]))


def material(front, back):
    mat = bpy.data.materials.get(f"laylow-{SLUG}") or bpy.data.materials.new(f"laylow-{SLUG}")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    N = nt.nodes.new
    out = N("ShaderNodeOutputMaterial")
    bsdf = N("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.85
    if "Sheen Weight" in bsdf.inputs:  # a soft cotton sheen
        bsdf.inputs["Sheen Weight"].default_value = 0.25

    def side(img, box_fabric, uvname):
        uvn = N("ShaderNodeUVMap")
        uvn.uv_map = uvname
        tex = N("ShaderNodeTexImage")
        tex.image = img
        tex.extension = "CLIP"
        nt.links.new(uvn.outputs["UV"], tex.inputs["Vector"])
        mix = N("ShaderNodeMix")  # plain fabric wherever the photo doesn't reach
        mix.data_type = "RGBA"
        mix.inputs["A"].default_value = box_fabric
        nt.links.new(tex.outputs["Alpha"], mix.inputs["Factor"])
        nt.links.new(tex.outputs["Color"], mix.inputs["B"])
        return mix.outputs["Result"]

    f_col = side(front[0], front[2], "laylow-front")
    b_col = side(back[0], back[2], "laylow-back")
    # Front photo on surfaces facing the front (-Y), back photo on surfaces facing the back, blended at the sides.
    coords = N("ShaderNodeTexCoord")  # the model's own normals, so the sides stay put as it turns
    xyz = N("ShaderNodeSeparateXYZ")
    rng = N("ShaderNodeMapRange")
    rng.inputs["From Min"].default_value = -0.2
    rng.inputs["From Max"].default_value = 0.2
    nt.links.new(coords.outputs["Normal"], xyz.inputs["Vector"])
    nt.links.new(xyz.outputs["Y"], rng.inputs["Value"])
    pick = N("ShaderNodeMix")
    pick.data_type = "RGBA"
    nt.links.new(rng.outputs["Result"], pick.inputs["Factor"])
    nt.links.new(f_col, pick.inputs["A"])
    nt.links.new(b_col, pick.inputs["B"])
    nt.links.new(pick.outputs["Result"], bsdf.inputs["Base Color"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def rig(objs, lo, hi):
    """Turntable pivot, camera, studio lights and an invisible shadow floor."""
    sc = bpy.context.scene
    for o in [o for o in sc.objects if o.get("laylow_rig")]:
        bpy.data.objects.remove(o, do_unlink=True)

    def add(name, data=None):
        o = bpy.data.objects.new(name, data)
        o["laylow_rig"] = True
        sc.collection.objects.link(o)
        return o

    centre = (lo + hi) / 2
    pivot = add("laylow-pivot")
    pivot.location = (centre.x, centre.y, centre.z)
    for o in objs:
        mw = o.matrix_world.copy()
        o.parent = pivot
        o.matrix_world = mw

    height = hi.z - lo.z
    radius = max(math.hypot(x, y) for x in (lo.x - centre.x, hi.x - centre.x) for y in (lo.y - centre.y, hi.y - centre.y))

    cam = add("laylow-camera", bpy.data.cameras.new("laylow-camera"))
    cam.data.lens = 70
    cam.data.sensor_fit = "VERTICAL"
    cam.data.sensor_height = 24
    aspect = RESOLUTION[0] / RESOLUTION[1]
    half = max(height / 2, radius / aspect) * 1.12  # a little room around the item
    dist = half / math.tan(math.atan(12 / cam.data.lens)) + radius
    cam.location = (centre.x, centre.y - dist, centre.z)
    cam.rotation_euler = (math.radians(90), 0, 0)
    sc.camera = cam

    def light(name, energy, loc, size, shadow):
        L = bpy.data.lights.new(name, "AREA")
        L.energy = energy * dist**2  # same brightness on the item whatever its size
        L.size = size * height
        L.use_shadow = shadow  # only the key light casts a shadow, so the floor gets one soft shadow
        o = add(name, L)
        o.location = centre + Vector(loc) * dist
        o.rotation_euler = (centre - o.location).to_track_quat("-Z", "Y").to_euler()

    light("laylow-key", LIGHT * 9, (-0.45, -0.75, 1.0), 1.4, True)
    light("laylow-fill", LIGHT * 4, (0.9, -0.6, 0.15), 1.6, False)
    light("laylow-rim", LIGHT * 5, (0.3, 1.0, 0.6), 1.0, False)

    if SHADOW and ENGINE == "CYCLES":
        floor = add("laylow-floor", bpy.data.meshes.new("laylow-floor"))
        s = dist * 3
        floor.data.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)], [], [(0, 1, 2, 3)])
        floor.location = (centre.x, centre.y, lo.z - height * 0.04)
        floor.is_shadow_catcher = True
    return pivot


def setup_render(pivot):
    sc = bpy.context.scene
    r = sc.render
    if ENGINE == "CYCLES":
        r.engine = "CYCLES"
        sc.cycles.samples = SAMPLES
        sc.cycles.use_denoising = True
        try:  # use the Mac's GPU when there is one
            prefs = bpy.context.preferences.addons["cycles"].preferences
            prefs.compute_device_type = "METAL"
            prefs.get_devices()
            for d in prefs.devices:
                d.use = True
            sc.cycles.device = "GPU"
        except Exception:
            sc.cycles.device = "CPU"
    else:
        r.engine = "BLENDER_EEVEE" if "BLENDER_EEVEE" in [e.identifier for e in r.bl_rna.properties["engine"].enum_items] else "BLENDER_EEVEE_NEXT"
    r.resolution_x, r.resolution_y = RESOLUTION
    r.resolution_percentage = 100
    r.film_transparent = True  # transparent background: the site draws its own studio backdrop
    sc.view_settings.view_transform = "Standard"  # keep the photos' colours true
    world = sc.world or bpy.data.worlds.new("laylow-world")
    sc.world = world
    world.use_nodes = True
    world.node_tree.nodes["Background"].inputs["Color"].default_value = (1, 1, 1, 1)
    world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.35
    fmt = r.image_settings
    fmt.file_format = "WEBP" if "WEBP" in [e.identifier for e in fmt.bl_rna.properties["file_format"].enum_items] else "PNG"
    fmt.color_mode = "RGBA"
    if fmt.file_format == "WEBP":
        fmt.quality = 88
    out = os.path.join(os.path.expanduser(OUTPUT_DIR), SLUG)
    os.makedirs(out, exist_ok=True)
    r.filepath = os.path.join(out, "")  # frames save as 0001.webp, 0002.webp ...
    # One turn, counter-clockwise seen from above, one frame per picture.
    sc.frame_start, sc.frame_end = 1, FRAMES
    bpy.context.preferences.edit.keyframe_new_interpolation_type = "LINEAR"
    pivot.animation_data_clear()
    pivot.rotation_euler = (0, 0, 0)
    pivot.keyframe_insert("rotation_euler", index=2, frame=1)
    pivot.rotation_euler = (0, 0, 2 * math.pi)
    pivot.keyframe_insert("rotation_euler", index=2, frame=FRAMES + 1)
    sc.frame_set(1)


def main():
    objs = garments()
    assert objs, "Select the garment model first."
    front, back = photo(FRONT), photo(BACK)
    lo, hi = bounds(objs)
    mat = material(front, back)
    for o in objs:
        project(o, lo, hi, front[1], "laylow-front", mirror=False)
        project(o, lo, hi, back[1], "laylow-back", mirror=True)
        o.data.materials.clear()
        o.data.materials.append(mat)
    setup_render(rig(objs, lo, hi))
    print(f"Lay Low turntable ready: {SLUG}, {FRAMES} frames -> {bpy.context.scene.render.filepath}")
    if RENDER_NOW:
        bpy.ops.render.render(animation=True)


main()
