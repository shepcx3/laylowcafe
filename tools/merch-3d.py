# Builds a 3D model of each merch item from its own photos and renders a 360-degree turntable.
#
#   blender -b -P tools/merch-3d.py -- SLUG [SLUG ...]        (or: python tools/merch-3d.py SLUG with the bpy module)
#
# For each item it reads assets/img/merch/SLUG-front.webp and SLUG-back.webp (transparent cut-outs),
# cuts the item's outline out of the front photo as a front and a back panel joined at the edges,
# inflates it with a cloth simulation (air pressure, like a garment on an invisible mannequin) so it
# gets real volume and folds, wraps the photos on (the front photo on the front, the back photo on the
# back), lights it like a studio and renders FRAMES pictures of one full turn to
# assets/img/merch/spin/SLUG/01.webp ... with a transparent background and a soft floor shadow.
import math
import os
import sys

import bpy
import bmesh
import numpy as np
from mathutils import Vector

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
PHOTOS = os.path.join(ROOT, "assets", "img", "merch")
OUT = os.environ.get("MERCH_OUT", os.path.join(PHOTOS, "spin"))

FRAMES = int(os.environ.get("MERCH_FRAMES", 48))  # one picture every 7.5 degrees (the site cross-fades between them)
RES = tuple(int(v) for v in os.environ.get("MERCH_RES", "720x800").split("x"))
SAMPLES = int(os.environ.get("MERCH_SAMPLES", 32))
CELL = 5  # photo pixels per mesh cell when cutting the outline

# How much each item fills out (cloth pressure), how stiff its fabric is, how much slack it has and how
# much it resists bending. Caps are modelled instead (crown + brim).
ITEMS = {
    "hoodie": dict(puff=2.0, stiff=40, slack=0.03, bend=2.0),
    "crewneck": dict(puff=2.0, stiff=40, slack=0.03, bend=2.0),
    "tee-sage": dict(puff=2.0, stiff=40, slack=0.03, bend=2.0),
    "tee-grey": dict(puff=2.0, stiff=40, slack=0.03, bend=2.0),
    "cap": dict(cap=0.58),  # caps are modelled (crown + brim), not inflated; brim starts 58% down the photo
    "script-cap": dict(cap=0.58),
    "tote-black": dict(puff=1.0, stiff=40, slack=0.05),
    "tote-cream": dict(puff=1.0, stiff=40, slack=0.05),
    "tote-green": dict(puff=1.0, stiff=40, slack=0.05),
}
HEIGHT_M = 0.75  # the photo's 1000px height, in metres (sets the scale of the scene)


def load(path):
    img = bpy.data.images.load(path, check_existing=True)
    w, h = img.size
    px = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    return img, px.reshape(h, w, 4)[::-1]  # rows top to bottom


def bbox(alpha):
    ys, xs = np.nonzero(alpha > 0.5)
    return xs.min(), ys.min(), xs.max() + 1, ys.max() + 1


def largest_parts(mask, keep=0.02):
    """Drop specks: keep connected regions bigger than `keep` of the biggest one."""
    lab = np.zeros(mask.shape, int)
    sizes = []
    for j0, i0 in zip(*np.nonzero(mask)):
        if lab[j0, i0]:
            continue
        n = len(sizes) + 1
        stack = [(j0, i0)]
        lab[j0, i0] = n
        size = 0
        while stack:
            j, i = stack.pop()
            size += 1
            for dj, di in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                a, b = j + dj, i + di
                if 0 <= a < mask.shape[0] and 0 <= b < mask.shape[1] and mask[a, b] and not lab[a, b]:
                    lab[a, b] = n
                    stack.append((a, b))
        sizes.append(size)
    big = max(sizes)
    return np.isin(lab, [k + 1 for k, s in enumerate(sizes) if s >= keep * big])


def build(slug, front_px, back_px):
    H, W = front_px.shape[:2]
    scale = HEIGHT_M / H
    gw, gh = W // CELL, H // CELL
    a = front_px[CELL // 2 :: CELL, CELL // 2 :: CELL, 3][:gh, :gw] > 0.5
    a = largest_parts(a)
    fx0, fy0, fx1, fy1 = bbox(front_px[..., 3])
    bx0, by0, bx1, by1 = bbox(back_px[..., 3])

    bm = bmesh.new()
    uv_f = bm.loops.layers.uv.new("front")
    uv_b = bm.loops.layers.uv.new("back")
    verts = {}

    def vert(i, j):
        if (i, j) not in verts:
            verts[(i, j)] = bm.verts.new(((i * CELL - W / 2) * scale, 0.0, (H / 2 - j * CELL) * scale))
        return verts[(i, j)]

    for j in range(gh):
        for i in range(gw):
            if a[j, i]:
                bm.faces.new((vert(i, j), vert(i, j + 1), vert(i + 1, j + 1), vert(i + 1, j)))  # faces -Y (front)
    # Round off the stair-steps along the outline.
    edge = [v for v in bm.verts if v.is_boundary]
    for _ in range(14):
        bmesh.ops.smooth_vert(bm, verts=edge, factor=0.5, use_axis_x=True, use_axis_y=False, use_axis_z=True)
    # UVs from the flat outline, before it inflates, so the print stays where it was printed.
    for f in bm.faces:
        for lp in f.loops:
            px = lp.vert.co.x / scale + W / 2
            py = H / 2 - lp.vert.co.z / scale
            lp[uv_f].uv = (px / W, 1 - py / H)
            # Back photo: seen from behind (mirrored), fitted to its own framing.
            mx = W - px
            bx = bx0 + (mx - (W - fx1)) / (fx1 - fx0) * (bx1 - bx0)
            by = by0 + (py - fy0) / (fy1 - fy0) * (by1 - by0)
            lp[uv_b].uv = (bx / W, 1 - by / H)
    me = bpy.data.meshes.new(slug)
    bm.to_mesh(me)
    bm.free()
    ob = bpy.data.objects.new(slug, me)
    bpy.context.scene.collection.objects.link(ob)
    return ob, scale


def inflate(ob, puff, stiff, slack, bend=0.6):
    """Front and back panels joined at the edge, then air pressure: volume, roundness and folds."""
    sol = ob.modifiers.new("panels", "SOLIDIFY")
    sol.thickness = 0.004
    sol.offset = 0
    sol.use_rim = True
    cl = ob.modifiers.new("cloth", "CLOTH")
    s = cl.settings
    s.quality = 6
    s.mass = 0.3
    s.tension_stiffness = s.compression_stiffness = stiff
    s.shear_stiffness = stiff / 3
    s.bending_stiffness = bend
    s.effector_weights.gravity = 0
    s.use_pressure = True
    s.uniform_pressure_force = puff
    s.shrink_min = -slack  # a little extra fabric, so it fills out without pulling the outline in
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = 1, 60
    cl.point_cache.frame_start, cl.point_cache.frame_end = 1, 60
    bpy.context.view_layer.objects.active = ob
    for f in range(1, 61):
        sc.frame_set(f)
    bpy.ops.object.modifier_apply(modifier="panels")  # solidify sits under cloth in the stack
    bpy.ops.object.modifier_apply(modifier="cloth")
    sc.frame_set(1)
    for p in ob.data.polygons:
        p.use_smooth = True
    sub = ob.modifiers.new("smooth", "SUBSURF")
    sub.levels = 1
    sub.render_levels = 2


def build_cap(slug, front_img, back_img, front_px, back_px, brim_at):
    """A cap: a rounded crown wearing the front/back photos, and a curved brim sticking out at the front
    wearing the photo's brim area on top. `brim_at` = where the brim starts, as a share of the photo's height."""
    H, W = front_px.shape[:2]
    scale = HEIGHT_M / H
    fx0, fy0, fx1, fy1 = bbox(front_px[..., 3])
    bx0, by0, bx1, by1 = bbox(back_px[..., 3])
    yb = fy0 + brim_at * (fy1 - fy0)  # photo row where crown meets brim
    row = front_px[int(yb), :, 3] > 0.5
    xs = np.nonzero(row)[0]
    cx, half = (xs.min() + xs.max()) / 2, (xs.max() - xs.min()) / 2
    rx = half * scale
    rz = (yb - fy0) * scale
    ry = rx * 1.08  # a cap is a little deeper than it is wide
    zb = 0.0
    bm = bmesh.new()
    uf = bm.loops.layers.uv.new("front")
    ub = bm.loops.layers.uv.new("back")
    A, P = 64, 24  # around, up
    grid = {}
    for i in range(A):
        a = 2 * math.pi * i / A
        for j in range(P + 1):
            ph = math.radians(-6) + (math.pi / 2 - math.radians(-6)) * j / P  # starts just below the brim, so no gap shows
            c = math.cos(ph) ** 0.75  # fuller than a half-sphere, like a structured crown
            grid[i, j] = bm.verts.new((rx * c * math.sin(a), -ry * c * math.cos(a), zb + rz * math.sin(ph)))
    top = bm.verts.new((0, 0, zb + rz))
    for i in range(A):
        for j in range(P):
            bm.faces.new((grid[i, j], grid[(i + 1) % A, j], grid[(i + 1) % A, j + 1], grid[i, j + 1]))
        bm.faces.new((grid[i, P], grid[(i + 1) % A, P], top))

    def rows(px):  # left and right edge of the item on every photo row
        m = px[..., 3] > 0.5
        idx = np.arange(m.shape[1])
        left = np.where(m.any(1), np.where(m, idx, 10**6).min(1), -1)
        right = np.where(m.any(1), np.where(m, idx, -1).max(1), -1)
        return left, right

    fl, fr = rows(front_px)
    bl, br = rows(back_px)

    def crown_uv(co):
        h = min(max((co.z - zb) / rz, 0.0), 1.0)  # 0 at the brim line, 1 at the top
        width_here = rx * max(math.cos(math.asin(h)), 1e-3) ** 0.75
        across = 0.92 * max(-1.0, min(1.0, co.x / width_here))  # -1 left edge .. 1 right edge (kept off the photo's very edge)
        py = int(yb - h * (yb - fy0))
        py = min(max(py, fy0 + 2), H - 1)
        f = ((fl[py] + (across + 1) / 2 * (fr[py] - fl[py])) / W, 1 - py / H)
        qy = int(by0 + (py - fy0) / (fy1 - fy0) * (by1 - by0))
        qy = min(max(qy, by0 + 2), H - 1)
        b = ((br[qy] - (across + 1) / 2 * (br[qy] - bl[qy])) / W, 1 - qy / H)  # seen from behind: mirrored
        return f, b

    for f in bm.faces:
        for lp in f.loops:
            lp[uf].uv, lp[ub].uv = crown_uv(lp.vert.co)
    crown = bpy.data.meshes.new(f"{slug}-crown")
    bm.to_mesh(crown)
    bm.free()

    # Brim: from the crown's front edge out to a rounded tip, tilted and curved down a little.
    bm = bmesh.new()
    ut = bm.loops.layers.uv.new("front")
    bm.loops.layers.uv.new("back")
    S_, T_ = 40, 16
    reach = rx * 1.05
    v = {}
    for i in range(S_ + 1):
        s_ = -1 + 2 * i / S_
        for j in range(T_ + 1):
            t = j / T_
            x = s_ * rx * 0.98 * math.sqrt(max(0.0, 1 - (t * 0.92) ** 2))
            y0 = -ry * math.sqrt(max(0.0, 1 - (x / rx) ** 2)) * 0.995
            y = y0 - t * reach
            z = zb - t * reach * math.tan(math.radians(12)) - (s_ ** 2) * reach * 0.12
            v[i, j] = bm.verts.new((x, y, z))
    for i in range(S_):
        for j in range(T_):
            face = bm.faces.new((v[i, j], v[i, j + 1], v[i + 1, j + 1], v[i + 1, j]))
            for lp in face.loops:
                ii, jj = [(a, b) for (a, b), vv in v.items() if vv is lp.vert][0]
                s_, t = -1 + 2 * ii / S_, jj / T_
                py = yb + t * (fy1 - yb)
                r = front_px[min(int(py), H - 1), :, 3] > 0.5
                rxs = np.nonzero(r)[0]
                lx, hx = (rxs.min(), rxs.max()) if len(rxs) else (cx - half, cx + half)
                lp[ut].uv = ((lx + (s_ + 1) / 2 * (hx - lx)) / W, 1 - py / H)
    brim = bpy.data.meshes.new(f"{slug}-brim")
    bm.to_mesh(brim)
    bm.free()

    objs = []
    for me in (crown, brim):
        ob = bpy.data.objects.new(me.name, me)
        bpy.context.scene.collection.objects.link(ob)
        for p in me.polygons:
            p.use_smooth = True
        sol = ob.modifiers.new("thickness", "SOLIDIFY")
        sol.thickness = 0.004 if me is brim else 0.002
        sub = ob.modifiers.new("smooth", "SUBSURF")
        sub.levels, sub.render_levels = 1, 2
        objs.append(ob)
    crown_ob, brim_ob = objs
    crown_ob.data.materials.append(material(slug, front_img, back_img, front_px, back_px, side_fade=(0.15, 0.45)))
    brim_ob.data.materials.append(brim_material(slug, front_img, front_px))
    brim_ob.parent = crown_ob
    return crown_ob


def brim_material(slug, front_img, front_px):
    m = front_px[..., 3] > 0.9
    fabric = tuple(np.median(front_px[..., :3][m], axis=0) * 0.8) + (1.0,)
    mat = bpy.data.materials.new(f"{slug}-brim")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    N, L = nt.nodes.new, nt.links.new
    out = N("ShaderNodeOutputMaterial")
    bsdf = N("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.85
    uv = N("ShaderNodeUVMap")
    uv.uv_map = "front"
    tex = N("ShaderNodeTexImage")
    tex.image = front_img
    tex.extension = "EXTEND"
    L(uv.outputs["UV"], tex.inputs["Vector"])
    coords = N("ShaderNodeTexCoord")
    xyz = N("ShaderNodeSeparateXYZ")
    L(coords.outputs["Normal"], xyz.inputs["Vector"])
    up = N("ShaderNodeMapRange")  # the photo on top of the brim, plain darker fabric underneath
    up.inputs["From Min"].default_value = -0.2
    up.inputs["From Max"].default_value = 0.2
    L(xyz.outputs["Z"], up.inputs["Value"])
    mix = N("ShaderNodeMix")
    mix.data_type = "RGBA"
    mix.inputs["A"].default_value = fabric
    L(up.outputs["Result"], mix.inputs["Factor"])
    L(tex.outputs["Color"], mix.inputs["B"])
    L(mix.outputs["Result"], bsdf.inputs["Base Color"])
    L(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def fabric_colour(px, tone=40, shade=0.95):
    """The garment's plain colour from a photo: a little darker than its middle tone, as the sides catch less light."""
    return tuple(np.percentile(px[..., :3][px[..., 3] > 0.9], tone, axis=0) * shade) + (1.0,)


def material(slug, front_img, back_img, front_px, back_px, side_fade=(0.04, 0.18)):
    fabric = fabric_colour(front_px)
    mat = bpy.data.materials.new(f"{slug}-fabric")
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    N, L = nt.nodes.new, nt.links.new
    out = N("ShaderNodeOutputMaterial")
    bsdf = N("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Roughness"].default_value = 0.9
    if "Sheen Weight" in bsdf.inputs:
        bsdf.inputs["Sheen Weight"].default_value = 0.35

    def side(img, uvname, plain):
        uv = N("ShaderNodeUVMap")
        uv.uv_map = uvname
        tex = N("ShaderNodeTexImage")
        tex.image = img
        tex.extension = "EXTEND"
        L(uv.outputs["UV"], tex.inputs["Vector"])
        mix = N("ShaderNodeMix")  # plain fabric where the photo has nothing
        mix.data_type = "RGBA"
        mix.inputs["A"].default_value = plain  # each photo's own fabric colour where it has nothing
        L(tex.outputs["Alpha"], mix.inputs["Factor"])
        L(tex.outputs["Color"], mix.inputs["B"])
        return mix.outputs["Result"]

    coords = N("ShaderNodeTexCoord")  # the model's own normals, so the sides stay put as it turns
    xyz = N("ShaderNodeSeparateXYZ")
    L(coords.outputs["Normal"], xyz.inputs["Vector"])
    pick = N("ShaderNodeMapRange")  # front photo where the surface faces front (-Y), back photo behind
    pick.inputs["From Min"].default_value = -0.25
    pick.inputs["From Max"].default_value = 0.25
    L(xyz.outputs["Y"], pick.inputs["Value"])
    both = N("ShaderNodeMix")
    both.data_type = "RGBA"
    L(pick.outputs["Result"], both.inputs["Factor"])
    L(side(front_img, "front", fabric), both.inputs["A"])
    # Gaps where a back photo doesn't reach are lit only by the studio lights, while the photo around
    # them already has its own shadows, so they take a deeper shade to match.
    L(side(back_img, "back", fabric_colour(back_px, tone=20, shade=0.85)), both.inputs["B"])
    # Where the two photos meet edge-on (the seam, or a cap's sides), fade to plain fabric.
    seam = N("ShaderNodeMath")
    seam.operation = "ABSOLUTE"
    L(xyz.outputs["Y"], seam.inputs[0])
    seam_fade = N("ShaderNodeMapRange")
    seam_fade.inputs["From Min"].default_value, seam_fade.inputs["From Max"].default_value = side_fade
    L(seam.outputs["Value"], seam_fade.inputs["Value"])
    final = N("ShaderNodeMix")
    final.data_type = "RGBA"
    final.inputs["A"].default_value = fabric
    L(seam_fade.outputs["Result"], final.inputs["Factor"])
    L(both.outputs["Result"], final.inputs["B"])
    L(final.outputs["Result"], bsdf.inputs["Base Color"])
    # A fine weave so it reads as cotton up close.
    noise = N("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 900
    bump = N("ShaderNodeBump")
    bump.inputs["Strength"].default_value = 0.06
    L(noise.outputs["Fac"], bump.inputs["Height"])
    L(bump.outputs["Normal"], bsdf.inputs["Normal"])
    L(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat


def stage(ob, slug, look_down=0.0):
    sc = bpy.context.scene
    deps = bpy.context.evaluated_depsgraph_get()
    pts = [o.matrix_world @ v.co for o in [ob, *ob.children] for v in o.evaluated_get(deps).data.vertices]
    lo = Vector([min(p[i] for p in pts) for i in range(3)])
    hi = Vector([max(p[i] for p in pts) for i in range(3)])
    centre = (lo + hi) / 2
    height = hi.z - lo.z
    radius = max(math.hypot(p.x - centre.x, p.y - centre.y) for p in pts)

    pivot = bpy.data.objects.new("pivot", None)
    sc.collection.objects.link(pivot)
    pivot.location = centre
    ob.parent = pivot
    ob.location -= centre

    cam = bpy.data.objects.new("camera", bpy.data.cameras.new("camera"))
    sc.collection.objects.link(cam)
    cam.data.lens = 70
    cam.data.sensor_fit = "VERTICAL"
    cam.data.sensor_height = 24
    half = max(height / 2, radius / (RES[0] / RES[1])) * 1.1
    dist = half / (12 / cam.data.lens) + radius
    tilt = math.radians(look_down)  # caps are shot a little from above
    cam.location = (centre.x, centre.y - dist * math.cos(tilt), centre.z + dist * math.sin(tilt))
    cam.rotation_euler = (math.radians(90) - tilt, 0, 0)
    sc.camera = cam

    def light(name, power, loc, size, shadow):
        L = bpy.data.lights.new(name, "AREA")
        L.energy = power * dist**2
        L.size = size * height
        L.use_shadow = shadow  # one shadow only, from the key light
        o = bpy.data.objects.new(name, L)
        sc.collection.objects.link(o)
        o.location = centre + Vector(loc) * dist
        o.rotation_euler = (centre - o.location).to_track_quat("-Z", "Y").to_euler()

    light("key", 9, (-0.45, -0.75, 1.0), 1.4, True)
    light("fill", 4, (0.9, -0.6, 0.15), 1.6, False)
    light("rim", 5, (0.3, 1.0, 0.6), 1.0, False)

    floor = bpy.data.objects.new("floor", bpy.data.meshes.new("floor"))
    s = dist * 3
    floor.data.from_pydata([(-s, -s, 0), (s, -s, 0), (s, s, 0), (-s, s, 0)], [], [(0, 1, 2, 3)])
    sc.collection.objects.link(floor)
    floor.location = (centre.x, centre.y, lo.z - height * 0.06)
    floor.is_shadow_catcher = True
    return pivot


def render(pivot, slug):
    sc = bpy.context.scene
    r = sc.render
    r.engine = "CYCLES"
    sc.cycles.samples = SAMPLES
    sc.cycles.use_denoising = True
    sc.cycles.device = "CPU"
    try:  # use a GPU when there is one (Metal on a Mac)
        prefs = bpy.context.preferences.addons["cycles"].preferences
        for kind in ("METAL", "OPTIX", "CUDA", "HIP", "ONEAPI"):
            try:
                prefs.compute_device_type = kind
            except TypeError:
                continue
            prefs.get_devices()
            gpus = [d for d in prefs.devices if d.type != "CPU"]
            if gpus:
                for d in gpus:
                    d.use = True
                sc.cycles.device = "GPU"
                break
    except Exception:
        pass
    r.resolution_x, r.resolution_y = RES
    r.resolution_percentage = 100
    r.film_transparent = True
    sc.view_settings.view_transform = "Standard"  # keep the photos' colours
    world = bpy.data.worlds.new("world")
    sc.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes["Background"]
    bg.inputs["Color"].default_value = (1, 1, 1, 1)
    bg.inputs["Strength"].default_value = 0.35
    fmt = r.image_settings
    fmt.file_format = "WEBP"
    fmt.color_mode = "RGBA"
    fmt.quality = 86
    out = os.path.join(OUT, slug)
    os.makedirs(out, exist_ok=True)
    for k in range(FRAMES):
        r.filepath = os.path.join(out, f"{k + 1:02d}.webp")
        if os.path.exists(r.filepath) and not os.environ.get("MERCH_REDO"):
            continue  # already rendered: lets an interrupted run pick up where it stopped
        pivot.rotation_euler = (0, 0, 2 * math.pi * k / FRAMES)  # counter-clockwise seen from above
        bpy.ops.render.render(write_still=True)
        print(f"{slug}: {k + 1}/{FRAMES}", flush=True)


def main(slug):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    front_img, front_px = load(os.path.join(PHOTOS, f"{slug}-front.webp"))
    back_img, back_px = load(os.path.join(PHOTOS, f"{slug}-back.webp"))
    cfg = dict(ITEMS[slug])
    if "cap" in cfg:
        ob = build_cap(slug, front_img, back_img, front_px, back_px, cfg["cap"])
        render(stage(ob, slug, look_down=14), slug)
        return
    ob, _ = build(slug, front_px, back_px)
    for k in ("puff", "stiff", "slack", "bend"):  # MERCH_PUFF=... etc. override for tuning
        if os.environ.get(f"MERCH_{k.upper()}"):
            cfg[k] = float(os.environ[f"MERCH_{k.upper()}"])
    inflate(ob, cfg["puff"], cfg["stiff"], cfg["slack"], cfg.get("bend", 0.6))
    ob.data.materials.append(material(slug, front_img, back_img, front_px, back_px))
    render(stage(ob, slug), slug)


if __name__ == "__main__":
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    for slug in argv or ITEMS:
        main(slug)
