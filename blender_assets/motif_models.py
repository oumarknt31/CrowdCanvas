"""Butterfly and pin-nail motif models for the shared atlas pipeline (Blender 5.2).

Both families use the same 5 material slots as the people (top, bottom, skin,
hair, shoes) so palettes and compositing are identical:
  butterflies: top = wing main colour, bottom = wing spots, hair = dark wing
               margin/veins, skin = body, shoes = antennae
  pin nails:   top = nail head, bottom = shank (others unused)
Models are built at a "figure" scale comparable to the people (the atlas is
scale-free: sprites are resampled to the scene's projected height).
"""
import math

import bmesh
import bpy
from mathutils import Matrix, Vector

import human_model as hm

BUTTERFLY_VARIANTS = {
    "swallow": dict(fore=(1.00, 0.62), hind=(0.70, 0.55), tail=0.35, margin=0.16, spots=2),
    "round":   dict(fore=(0.85, 0.66), hind=(0.70, 0.66), tail=0.0, margin=0.12, spots=3),
    "narrow":  dict(fore=(1.05, 0.48), hind=(0.62, 0.45), tail=0.0, margin=0.20, spots=1),
}
BUTTERFLY_POSES = {"open": dict(dihedral=12), "raised": dict(dihedral=32), "flat": dict(dihedral=4)}

NAIL_VARIANTS = {"round": dict(head_r=0.30, dome=0.05), "flat": dict(head_r=0.34, dome=0.015), "small": dict(head_r=0.24, dome=0.04)}
NAIL_POSES = {"tall": dict(h=1.25, tilt=0.0), "mid": dict(h=0.9, tilt=3.0), "short": dict(h=0.6, tilt=5.0)}


def _wing_outline(length, width, tail, n=40):
    """Teardrop wing outline in the wing's local frame (x along the leading edge)."""
    pts = []
    for i in range(n):
        t = 2 * math.pi * i / n
        x = 0.5 * length * (1 - math.cos(t))
        y = width * math.sin(t) * (0.55 + 0.45 * (x / length))
        if tail and math.sin(t) < 0 and 0.55 < x / length < 0.8:
            y -= tail * math.sin(math.pi * (x / length - 0.55) / 0.25)
        pts.append((x, y))
    return pts


def _add_wing(bm, base, angle_deg, length, width, tail, dihedral, flip):
    pts = _wing_outline(length, width, tail)
    verts = []
    a = math.radians(angle_deg)
    rot = Matrix.Rotation(a, 3, "Z")
    dih = Matrix.Rotation(math.radians(dihedral) * (-1 if flip else 1), 3, "Y")
    for x, y in pts:
        v = Vector((x * (-1 if flip else 1), y, 0.0))
        verts.append(bm.verts.new(dih @ (rot @ v) + base))
    f = bm.faces.new(verts)
    r = bmesh.ops.extrude_face_region(bm, geom=[f])
    for v in [e for e in r["geom"] if isinstance(e, bmesh.types.BMVert)]:
        v.co.z += 0.012
    bmesh.ops.triangulate(bm, faces=bm.faces[:])
    return pts


def build_butterfly(name, variant, pose):
    V, P = BUTTERFLY_VARIANTS[variant], BUTTERFLY_POSES[pose]
    bm = bmesh.new()
    lift = Vector((0, 0, 0.18))
    for flip in (False, True):
        _add_wing(bm, lift + Vector((0, 0.05, 0)), 20 if not flip else -20, V["fore"][0], V["fore"][1], 0.0, P["dihedral"], flip)
        _add_wing(bm, lift + Vector((0, -0.05, 0)), -35 if not flip else 35, V["hind"][0], V["hind"][1], V["tail"], P["dihedral"], flip)
    me = bpy.data.meshes.new(name + "_wings")
    bm.to_mesh(me)
    bm.free()
    wings = bpy.data.objects.new(name + "_wings", me)
    bpy.context.scene.collection.objects.link(wings)
    # body + antennae
    bm = bmesh.new()
    hm._add_ellipsoid(bm, lift + Vector((0, 0, 0.02)), (0.07, 0.42, 0.07))
    me = bpy.data.meshes.new(name + "_body")
    bm.to_mesh(me)
    bm.free()
    body = bpy.data.objects.new(name + "_body", me)
    bpy.context.scene.collection.objects.link(body)
    bm = bmesh.new()
    for sx in (-1, 1):
        hm._add_limb(bm, lift + Vector((0.02 * sx, 0.40, 0.04)), lift + Vector((0.22 * sx, 0.78, 0.10)), 0.012, 0.02, seg=6)
    me = bpy.data.meshes.new(name + "_ant")
    bm.to_mesh(me)
    bm.free()
    ant = bpy.data.objects.new(name + "_ant", me)
    bpy.context.scene.collection.objects.link(ant)
    mats = {p: hm.get_part_material(p) for p in hm.PARTS}
    for o in (wings, body, ant):
        o.data.materials.clear()
        for p in hm.PARTS:
            o.data.materials.append(mats[p])
    # wing pattern by radial position from the body: margin band dark, spots secondary
    span = max(V["fore"][0], V["hind"][0])
    for poly in wings.data.polygons:
        c = Vector(poly.center) - lift
        r = math.hypot(c.x, c.y) / span
        ang = math.atan2(c.y, abs(c.x))
        part = "top"
        if r > 1 - V["margin"]:
            part = "hair"
        elif V["spots"] and (0.55 < r < 0.72) and (math.sin(ang * (2 + V["spots"])) > 0.55):
            part = "bottom"
        poly.material_index = hm.PARTS.index(part)
    for poly in body.data.polygons:
        poly.material_index = hm.PARTS.index("skin")
        poly.use_smooth = True
    for poly in ant.data.polygons:
        poly.material_index = hm.PARTS.index("shoes")
    bpy.ops.object.select_all(action="DESELECT")
    for o in (wings, body, ant):
        o.select_set(True)
    bpy.context.view_layer.objects.active = wings
    bpy.ops.object.join()
    wings.name = name
    return wings, {"head": lift + Vector((0, 0.45, 0.1))}


def build_nail(name, variant, pose):
    V, P = NAIL_VARIANTS[variant], NAIL_POSES[pose]
    bm = bmesh.new()
    h = P["h"]
    hm._add_limb(bm, Vector((0, 0, -0.05)), Vector((0, 0, h)), 0.075, 0.075, seg=16)
    me = bpy.data.meshes.new(name + "_shank")
    bm.to_mesh(me)
    bm.free()
    shank = bpy.data.objects.new(name + "_shank", me)
    bpy.context.scene.collection.objects.link(shank)
    bm = bmesh.new()
    r = bmesh.ops.create_cone(bm, cap_ends=True, segments=32, radius1=V["head_r"], radius2=V["head_r"] * 0.92, depth=0.07)
    for v in r["verts"]:
        v.co.z += h + 0.035
        if v.co.z > h + 0.05:
            d = math.hypot(v.co.x, v.co.y) / V["head_r"]
            v.co.z += V["dome"] * (1 - d * d)
    bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
    me = bpy.data.meshes.new(name + "_head")
    bm.to_mesh(me)
    bm.free()
    head = bpy.data.objects.new(name + "_head", me)
    bpy.context.scene.collection.objects.link(head)
    mats = {p: hm.get_part_material(p) for p in hm.PARTS}
    for o, part in ((shank, "bottom"), (head, "top")):
        o.data.materials.clear()
        for p in hm.PARTS:
            o.data.materials.append(mats[p])
        for poly in o.data.polygons:
            poly.material_index = hm.PARTS.index(part)
            poly.use_smooth = True
    bpy.ops.object.select_all(action="DESELECT")
    shank.select_set(True)
    head.select_set(True)
    bpy.context.view_layer.objects.active = head
    bpy.ops.object.join()
    head.name = name
    head.rotation_mode = "XYZ"
    # tilt is applied to the mesh so world heading still rotates the whole nail about Z
    head.data.transform(Matrix.Rotation(math.radians(P["tilt"]), 4, "X"))
    return head, {"head": Vector((0, 0, h + 0.1))}


# ---------------------------------------------------------------------------------------------
# v2 models (2026-11-17, user review against the new butterfly / pin-nail goal images)
#   butterflies: real wing outlines (fore + hind wing, scalloped margin, swallowtail tails),
#   vein pattern, dark margin with white spots, species-like variants; seen nearly from above.
#   pin nails: glossy painted domed heads on metal shanks (only the shank is metallic).
# The size reference ("head" joint) sits on the vertical axis, so every heading of a model has
# the same figure height in the atlas (v1 rotated it with the model).
ELEV = 75.0                      # set by build_atlas before building (camera elevation, degrees)

# outlines: (x, y) with the wing base near the origin, x outward, y toward the head
_FORE = {
    "monarch":  [(0.04, 0.08), (0.30, 0.40), (0.70, 0.62), (1.02, 0.70), (1.12, 0.56), (1.02, 0.30), (0.78, 0.06), (0.46, -0.06), (0.10, -0.03)],
    "swallow":  [(0.04, 0.08), (0.34, 0.46), (0.78, 0.70), (1.10, 0.76), (1.14, 0.60), (0.96, 0.30), (0.70, 0.04), (0.40, -0.06), (0.10, -0.03)],
    "morpho":   [(0.04, 0.08), (0.30, 0.38), (0.66, 0.58), (1.00, 0.66), (1.16, 0.52), (1.12, 0.24), (0.86, 0.00), (0.50, -0.08), (0.10, -0.03)],
    "pieris":   [(0.04, 0.08), (0.28, 0.34), (0.60, 0.52), (0.88, 0.58), (0.98, 0.44), (0.90, 0.20), (0.66, 0.02), (0.40, -0.06), (0.10, -0.03)],
}
_HIND = {
    "monarch":  [(0.05, -0.02), (0.42, -0.06), (0.76, -0.20), (0.86, -0.44), (0.72, -0.70), (0.46, -0.82), (0.22, -0.76), (0.06, -0.44)],
    "swallow":  [(0.05, -0.02), (0.40, -0.06), (0.70, -0.18), (0.78, -0.40), (0.66, -0.62), (0.44, -0.74), (0.36, -1.12), (0.28, -1.14), (0.24, -0.78), (0.06, -0.46)],
    "morpho":   [(0.05, -0.02), (0.46, -0.06), (0.82, -0.22), (0.92, -0.48), (0.78, -0.74), (0.50, -0.86), (0.24, -0.78), (0.06, -0.44)],
    "pieris":   [(0.05, -0.02), (0.38, -0.05), (0.64, -0.16), (0.72, -0.38), (0.60, -0.58), (0.38, -0.66), (0.18, -0.60), (0.06, -0.36)],
}
BUTTERFLY2 = {
    "monarch": dict(margin=0.12, spots=True, veins=(5, 5), vein_w=0.018, band=None, apex=False, scallop=0.025),
    "swallow": dict(margin=0.16, spots=True, veins=(4, 3), vein_w=0.020, band=(0.48, 0.62), apex=False, scallop=0.035),
    "morpho":  dict(margin=0.10, spots=True, veins=(0, 0), vein_w=0.0, band=None, apex=False, scallop=0.015),
    "pieris":  dict(margin=0.0, spots=False, veins=(3, 2), vein_w=0.010, band=None, apex=True, scallop=0.0),
}
BUTTERFLY2_POSES = {"open": dict(dihedral=6, sweep=0.0), "raised": dict(dihedral=30, sweep=6.0)}


def _ray_hit(poly, base, ang):
    """Distance from base along direction ang to the polygon boundary (largest hit)."""
    dx, dy = math.cos(ang), math.sin(ang)
    best = 0.0
    n = len(poly)
    for i in range(n):
        (x1, y1), (x2, y2) = poly[i], poly[(i + 1) % n]
        ex, ey = x2 - x1, y2 - y1
        den = dx * ey - dy * ex
        if abs(den) < 1e-12:
            continue
        t = ((x1 - base[0]) * ey - (y1 - base[1]) * ex) / den
        u = ((x1 - base[0]) * dy - (y1 - base[1]) * dx) / den
        if t > 0 and 0 <= u <= 1:
            best = max(best, t)
    return best


def _wing_grid(bm, poly, base, a0, a1, rings, n_ang, scallop, xform, parts_out, part_fn):
    """Polar grid wing: rays from base between angles a0..a1, clipped by the outline."""
    angs = [a0 + (a1 - a0) * i / n_ang for i in range(n_ang + 1)]
    R = []
    for i, a in enumerate(angs):
        r = _ray_hit(poly, base, a)
        if scallop and 0 < i < n_ang:
            r *= 1.0 - scallop * (0.5 + 0.5 * math.cos(2 * math.pi * i / 4.0))
        R.append(r)
    grid = []
    for i, a in enumerate(angs):
        col = []
        for j in range(rings + 1):
            rr = R[i] * (0.04 + 0.96 * j / rings)
            col.append(bm.verts.new(xform(Vector((base[0] + rr * math.cos(a), base[1] + rr * math.sin(a), 0.0)))))
        grid.append(col)
    for i in range(n_ang):
        for j in range(rings):
            f = bm.faces.new((grid[i][j], grid[i + 1][j], grid[i + 1][j + 1], grid[i][j + 1]))
            parts_out.append((f, part_fn((i + 0.5) / n_ang, (j + 0.5) / rings, 0.5 * (R[i] + R[i + 1]) * (j + 0.5) / rings)))


def build_butterfly_v2(name, variant, pose):
    V, P = BUTTERFLY2[variant], BUTTERFLY2_POSES[pose]
    bm = bmesh.new()
    lift = 0.16
    face_parts = []

    def make_part(nv, wing):
        def fn(fa, fr, rad):
            m = V["margin"]
            if m and fr > 1 - m:
                if V["spots"] and 1 - m + 0.25 * m < fr < 1 - 0.2 * m and (int(fa * (14 if wing == "f" else 10)) % 2 == 0):
                    return "bottom"
                return "hair"
            if V["band"] and wing == "f" and V["band"][0] < fr < V["band"][1]:
                return "hair"
            if V["apex"] and wing == "f" and fr > 0.72 and fa > 0.55:
                return "hair"
            if V["apex"] and wing == "f" and 0.42 < fr < 0.56 and 0.35 < fa < 0.5:
                return "hair"
            if V["spots"] and wing == "f" and 0.70 < fr < 0.84 and 0.62 < fa < 0.82 and int(fa * 30) % 2 == 0:
                return "bottom"
            if nv and fr > 0.12:
                k = fa * (nv + 1)
                if abs(k - round(k)) * (1.0 / (nv + 1)) * max(rad, 0.05) < V["vein_w"] and 0 < round(k) <= nv:
                    return "hair"
            if fr < 0.16:
                return "skin"      # hairy dark wing base
            return "top"
        return fn

    for flip in (False, True):
        s = -1.0 if flip else 1.0
        dih = Matrix.Rotation(math.radians(P["dihedral"]) * (-s), 3, "Y")
        sw = Matrix.Rotation(math.radians(P["sweep"]) * s, 3, "Z")

        def xform(v, s=s, dih=dih, sw=sw):
            return dih @ (sw @ Vector((v.x * s, v.y, 0.0))) + Vector((0, 0, lift))
        fore, hind = _FORE[variant], _HIND[variant]
        _wing_grid(bm, fore, (0.03, 0.03), math.radians(-12), math.radians(98), 12, 30, V["scallop"] * 0.4, xform,
                   face_parts, make_part(V["veins"][0], "f"))
        _wing_grid(bm, hind, (0.04, -0.01), math.radians(-100), math.radians(-6), 12, 26, V["scallop"], xform,
                   face_parts, make_part(V["veins"][1], "h"))
    me = bpy.data.meshes.new(name + "_wings")
    wing_idx = [hm.PARTS.index(part) for _, part in face_parts]   # bmesh face order = polygon order
    bm.to_mesh(me)                          # single-sided thin wings (Cycles shades both sides)
    bm.free()
    wings = bpy.data.objects.new(name + "_wings", me)
    bpy.context.scene.collection.objects.link(wings)
    bm = bmesh.new()
    hm._add_ellipsoid(bm, Vector((0, 0.10, lift + 0.03)), (0.06, 0.16, 0.06))     # thorax
    hm._add_ellipsoid(bm, Vector((0, -0.28, lift + 0.025)), (0.045, 0.30, 0.045))  # abdomen
    hm._add_ellipsoid(bm, Vector((0, 0.29, lift + 0.03)), (0.05, 0.05, 0.05))      # head
    me = bpy.data.meshes.new(name + "_body")
    bm.to_mesh(me)
    bm.free()
    body = bpy.data.objects.new(name + "_body", me)
    bpy.context.scene.collection.objects.link(body)
    bm = bmesh.new()
    for sx in (-1, 1):
        hm._add_limb(bm, Vector((0.02 * sx, 0.32, lift + 0.04)), Vector((0.20 * sx, 0.70, lift + 0.08)), 0.008, 0.016, seg=6)
    me = bpy.data.meshes.new(name + "_ant")
    bm.to_mesh(me)
    bm.free()
    ant = bpy.data.objects.new(name + "_ant", me)
    bpy.context.scene.collection.objects.link(ant)
    mats = {p: hm.get_part_material(p) for p in hm.PARTS}
    for o in (wings, body, ant):
        o.data.materials.clear()
        for p in hm.PARTS:
            o.data.materials.append(mats[p])
    for poly, k in zip(wings.data.polygons, wing_idx):   # (clearing the slots reset the indices)
        poly.material_index = k
    for poly in body.data.polygons:
        poly.material_index = hm.PARTS.index("skin")
        poly.use_smooth = True
    for poly in ant.data.polygons:
        poly.material_index = hm.PARTS.index("shoes")
    bpy.ops.object.select_all(action="DESELECT")
    for o in (wings, body, ant):
        o.select_set(True)
    bpy.context.view_layer.objects.active = wings
    bpy.ops.object.join()
    wings.name = name
    # size reference on the vertical axis: projected "height" = typical wingspan on screen
    span = 2.0 * max(x for x, _ in _FORE[variant])
    hz = 0.75 * span / max(math.cos(math.radians(ELEV)), 0.05) - 0.125
    return wings, {"head": Vector((0, 0, hz))}


NAIL2 = {"dome": dict(head_r=0.34, dome=0.10), "flat": dict(head_r=0.38, dome=0.035), "small": dict(head_r=0.27, dome=0.07)}
NAIL2_POSES = {"tall": dict(h=1.10, tilt=0.0), "mid": dict(h=0.80, tilt=4.0), "short": dict(h=0.55, tilt=8.0)}


def build_nail_v2(name, variant, pose):
    V, P = NAIL2[variant], NAIL2_POSES[pose]
    bm = bmesh.new()
    h = P["h"]
    hm._add_limb(bm, Vector((0, 0, -0.05)), Vector((0, 0, h)), 0.055, 0.06, seg=16)
    me = bpy.data.meshes.new(name + "_shank")
    bm.to_mesh(me)
    bm.free()
    shank = bpy.data.objects.new(name + "_shank", me)
    bpy.context.scene.collection.objects.link(shank)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=40, v_segments=20, radius=1.0)
    for v in bm.verts:
        z = v.co.z
        if z < 0:                                 # flat underside of the head
            v.co.z = -0.04
        else:
            v.co.z = z * V["dome"] + 0.0
        v.co.x *= V["head_r"]
        v.co.y *= V["head_r"]
        v.co.z += h + 0.04
    me = bpy.data.meshes.new(name + "_head")
    bm.to_mesh(me)
    bm.free()
    head = bpy.data.objects.new(name + "_head", me)
    bpy.context.scene.collection.objects.link(head)
    mats = {p: hm.get_part_material(p) for p in hm.PARTS}
    for o, part in ((shank, "bottom"), (head, "top")):
        o.data.materials.clear()
        for p in hm.PARTS:
            o.data.materials.append(mats[p])
        for poly in o.data.polygons:
            poly.material_index = hm.PARTS.index(part)
            poly.use_smooth = True
    bpy.ops.object.select_all(action="DESELECT")
    shank.select_set(True)
    head.select_set(True)
    bpy.context.view_layer.objects.active = head
    bpy.ops.object.join()
    head.name = name
    head.rotation_mode = "XYZ"
    head.data.transform(Matrix.Rotation(math.radians(P["tilt"]), 4, "X"))
    return head, {"head": Vector((0, 0, h + 0.1))}
