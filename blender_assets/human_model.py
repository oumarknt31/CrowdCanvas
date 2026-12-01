"""Procedural miniature-adult model for Blender 5.2 (build-time only).

Bodies are exact-size primitives on an FK skeleton, voxel-remeshed into one
mesh, then given per-face part materials (top, bottom, skin, hair, shoes) by
nearest-segment classification. Proportions follow an adult ~7.5-head canon.
Units: meters, Z up, the figure faces -Y at heading 0 (toward the camera).
"""
import math

import bmesh
import bpy
from mathutils import Euler, Quaternion, Vector

PARTS = ["top", "bottom", "skin", "hair", "shoes"]

# Body variants: proportions and wardrobe cut. All share one skeleton topology.
BODIES = {
    "m_avg":  dict(height=1.76, shoulder=0.190, hip=0.090, chest=(0.150, 0.100), waist=(0.130, 0.090),
                   pelvis=(0.140, 0.100), limb=0.95, sleeve="long", legwear="pants", hair="short", bag=False),
    "m_broad": dict(height=1.80, shoulder=0.205, hip=0.095, chest=(0.168, 0.115), waist=(0.148, 0.105),
                    pelvis=(0.150, 0.108), limb=1.05, sleeve="short", legwear="pants", hair="short", bag=False),
    "f_avg":  dict(height=1.66, shoulder=0.165, hip=0.092, chest=(0.138, 0.098), waist=(0.112, 0.080),
                   pelvis=(0.155, 0.105), limb=0.85, sleeve="long", legwear="pants", hair="long", bag=True),
    "f_skirt": dict(height=1.64, shoulder=0.162, hip=0.090, chest=(0.136, 0.098), waist=(0.110, 0.080),
                    pelvis=(0.150, 0.102), limb=0.84, sleeve="short", legwear="skirt", hair="bun", bag=False),
}

# Poses. Walk: gait phase (rad) with hip-flexion amplitude; stand: relaxed variants.
POSES = {
    "walk_a": dict(kind="walk", phase=0.50 * math.pi, amp=15),
    "walk_b": dict(kind="walk", phase=1.50 * math.pi, amp=15),
    "walk_c": dict(kind="walk", phase=0.20 * math.pi, amp=12),
    "walk_d": dict(kind="walk", phase=1.20 * math.pi, amp=12),
    "stand_a": dict(kind="stand", arm_l=(6, 8), arm_r=(4, 10), feet=0.11),
    "stand_b": dict(kind="stand", arm_l=(8, 12), arm_r=(10, 38), feet=0.13, lean=0.02),
}

# Aerial-crowd poses (Stage 23): livelier gestures seen in painted crowd scenes from above.
# Walk/stand keys are identical to POSES (the assembly film's walk cycle needs walk_a..d).
AERIAL_POSES = dict(POSES)
AERIAL_POSES.update({
    "run_a": dict(kind="walk", phase=0.50 * math.pi, amp=25, knee_gain=55, arm_gain=1.3, elbow0=75, fwd=0.06),
    "run_b": dict(kind="walk", phase=1.50 * math.pi, amp=25, knee_gain=55, arm_gain=1.3, elbow0=75, fwd=0.06),
    "wave": dict(kind="stand", arm_l=(6, 8), arm_r=(165, 18), abd_r=22, feet=0.12),
    "cheer": dict(kind="stand", arm_l=(160, 12), arm_r=(160, 12), abd_l=28, abd_r=28, feet=0.16),
    "point": dict(kind="stand", arm_l=(8, 10), arm_r=(88, 4), abd_r=10, feet=0.12),
    "lie_a": dict(kind="lie", arm_l=(10, 6), arm_r=(10, 6), abd_l=40, abd_r=40, feet=0.22),
    "lie_b": dict(kind="lie", arm_l=(150, 30), arm_r=(20, 6), abd_l=20, abd_r=25, feet=0.14),
})


def skeleton(body, pose):
    """Return dict of joint name -> Vector for a figure facing -Y (forward = -Y).

    Angles: hip/shoulder flexion is rotation in the Y-Z plane (positive moves the
    limb forward). The whole body is lowered so the lowest ankle rests on the ground.
    """
    H = body["height"]
    s = H / 1.76
    L = body.get("limb", 1.0)
    lean = pose.get("lean", 0.0) * s
    fwd = pose.get("fwd", 0.0) * s           # forward (-Y) lean of the upper body (running)
    thigh, shin = 0.435 * s, 0.425 * s
    up_arm, fore = 0.29 * s, 0.26 * s
    J = {}
    hip_z = 0.93 * s
    J["pelvis"] = Vector((lean, 0, hip_z + 0.03 * s))
    J["waist"] = Vector((lean, 0, 1.10 * s))
    J["chest"] = Vector((lean * 0.5, -0.6 * fwd, 1.30 * s))
    J["neck"] = Vector((0, -0.9 * fwd, 1.47 * s))
    J["head"] = Vector((0, -0.01 * s - 1.1 * fwd, 1.625 * s))

    def limb_dir(flex, abd, sx):
        f, a = math.radians(flex), math.radians(abd)
        return Vector((sx * math.sin(a), -math.sin(f) * math.cos(a), -math.cos(f) * math.cos(a)))

    for side in ("l", "r"):
        sx = -1 if side == "l" else 1
        if pose["kind"] == "walk":
            ph = pose["phase"] + (0.0 if side == "l" else math.pi)
            th = pose["amp"] * math.sin(ph)
            knee = 6 + pose.get("knee_gain", 28) * max(0.0, math.cos(ph)) ** 1.5      # swing leg bends
            arm = -0.75 * pose.get("arm_gain", 1.0) * th
            elbow_b = pose.get("elbow0", 12) + 18 * max(0.0, math.sin(-ph))
            abd_leg, abd_arm = 2.5, 5.0
            foot_x = 0.0
        else:
            th, knee = (3.0 if side == "l" else -2.0), 4.0
            arm, elbow_b = pose["arm_" + side]
            abd_leg, abd_arm = 4.0 + 6.0 * (pose["feet"] - 0.11), pose.get("abd_" + side, 6.0)
            foot_x = 0.0
        hip = Vector((sx * body["hip"] * s + lean, 0, hip_z))
        kneep = hip + limb_dir(th, abd_leg, sx) * thigh
        ankle = kneep + limb_dir(th - knee, abd_leg * 0.5, sx) * shin
        toe = ankle + Vector((sx * 0.01 * s, -0.135 * s, -0.05 * s))
        J[f"hip_{side}"], J[f"knee_{side}"], J[f"ankle_{side}"], J[f"toe_{side}"] = hip, kneep, ankle, toe
        sh = Vector((sx * body["shoulder"] * s, -0.6 * fwd, 1.43 * s))
        el = sh + limb_dir(arm, abd_arm, sx) * up_arm * L ** 0.15
        wr = el + limb_dir(arm + elbow_b, abd_arm * 0.6, sx) * fore
        hand = wr + limb_dir(arm + elbow_b, abd_arm * 0.6, sx) * 0.08 * s
        J[f"shoulder_{side}"], J[f"elbow_{side}"], J[f"wrist_{side}"], J[f"hand_{side}"] = sh, el, wr, hand
    # Drop the body so the lowest ankle sits at ankle height above the ground.
    lowest = min(J["ankle_l"].z, J["ankle_r"].z)
    dz = 0.075 * s - lowest
    for k in J:
        J[k] = J[k] + Vector((0, 0, dz))
    for side in ("l", "r"):
        J[f"toe_{side}"].z = max(J[f"toe_{side}"].z, 0.03 * s)
    # Center the feet midpoint on the origin (the anchor) in the ground plane.
    mid = (J["ankle_l"] + J["ankle_r"]) / 2
    for k in J:
        J[k] = J[k] - Vector((mid.x, mid.y, 0))
    return J


def _add_ellipsoid(bm, c, radii, seg=(20, 12)):
    r = bmesh.ops.create_uvsphere(bm, u_segments=seg[0], v_segments=seg[1], radius=1.0)
    for v in r["verts"]:
        v.co = Vector((v.co.x * radii[0], v.co.y * radii[1], v.co.z * radii[2])) + Vector(c)


def _add_limb(bm, a, b, r1, r2, seg=14):
    """Tapered tube from a (radius r1) to b (radius r2) with sphere joints."""
    a, b = Vector(a), Vector(b)
    d = b - a
    L = d.length
    if L < 1e-6:
        return
    r = bmesh.ops.create_cone(bm, cap_ends=True, segments=seg, radius1=r1, radius2=r2, depth=L)
    q = Vector((0, 0, 1)).rotation_difference(d.normalized())
    for v in r["verts"]:
        v.co = q @ v.co + (a + b) / 2
    _add_ellipsoid(bm, a, (r1, r1, r1), (12, 8))
    _add_ellipsoid(bm, b, (r2, r2, r2), (12, 8))


def build_body_mesh(name, body, pose, voxel=0.009):
    """Build the figure as one mesh object with part materials. Returns (obj, joints).

    Exact-size primitives (ellipsoid torso segments, tapered limb tubes, joint
    spheres) are unioned by a voxel remesh and smoothed so joints blend.
    """
    J = skeleton(body, pose)
    s = body["height"] / 1.76
    L = body.get("limb", 1.0) ** 0.5
    cw, cd = body["chest"]
    ww, wd = body["waist"]
    pw, pd = body["pelvis"]
    bm = bmesh.new()
    _add_ellipsoid(bm, J["chest"] + Vector((0, 0, 0.02 * s)), (cw * s, cd * s, 0.16 * s))
    _add_ellipsoid(bm, J["waist"], (ww * s, wd * s, 0.12 * s))
    _add_ellipsoid(bm, J["pelvis"], (pw * s, pd * s, 0.11 * s))
    _add_limb(bm, J["chest"] + Vector((0, 0, 0.10 * s)), J["neck"] + Vector((0, 0, 0.06 * s)), 0.052 * s, 0.045 * s)
    for side in ("l", "r"):
        _add_limb(bm, J[f"hip_{side}"], J[f"knee_{side}"], 0.078 * s * L, 0.055 * s * L)
        _add_limb(bm, J[f"knee_{side}"], J[f"ankle_{side}"], 0.052 * s * L, 0.036 * s)
        foot_c = (J[f"ankle_{side}"] + J[f"toe_{side}"]) / 2
        _add_limb(bm, J[f"ankle_{side}"] + Vector((0, 0.03 * s, -0.03 * s)), J[f"toe_{side}"], 0.036 * s, 0.03 * s)
        _add_limb(bm, J[f"shoulder_{side}"] * 0.6 + J["chest"] * 0.4 + Vector((0, 0, 0.09 * s)),
                  J[f"shoulder_{side}"], 0.062 * s * L, 0.058 * s * L)
        _add_limb(bm, J[f"shoulder_{side}"], J[f"elbow_{side}"], 0.050 * s * L, 0.040 * s * L)
        _add_limb(bm, J[f"elbow_{side}"], J[f"wrist_{side}"], 0.038 * s * L, 0.030 * s)
        _add_limb(bm, J[f"wrist_{side}"], J[f"hand_{side}"], 0.032 * s, 0.026 * s)
    me = bpy.data.meshes.new(name + "_body")
    bm.to_mesh(me)
    bm.free()
    obj = bpy.data.objects.new(name, me)
    bpy.context.scene.collection.objects.link(obj)
    rm = obj.modifiers.new("remesh", "REMESH")
    rm.mode = "VOXEL"
    rm.voxel_size = voxel * s
    sm = obj.modifiers.new("smooth", "SMOOTH")
    sm.factor = 0.6
    sm.iterations = 6
    dg = bpy.context.evaluated_depsgraph_get()
    baked = bpy.data.meshes.new_from_object(obj.evaluated_get(dg))
    obj.modifiers.clear()
    obj.data = baked
    bpy.data.meshes.remove(me)

    # Head + hair as separate smooth ellipsoids.
    head_c = J["head"]
    hr = (0.078 * s, 0.092 * s, 0.112 * s)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=1.0)
    for v in bm.verts:
        v.co = Vector((v.co.x * hr[0], v.co.y * hr[1], v.co.z * hr[2])) + head_c
    head_me = bpy.data.meshes.new(name + "_head")
    bm.to_mesh(head_me)
    bm.free()
    head = bpy.data.objects.new(name + "_head", head_me)
    bpy.context.scene.collection.objects.link(head)

    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=1.0)
    style = body["hair"]
    for v in bm.verts:
        x, y, z = v.co
        # hair cap: covers the top and back of the head; front hairline above the brow
        k = 1.10 if style != "short" else 1.06
        co = Vector((x * hr[0] * k, y * hr[1] * k, z * hr[2] * k))
        v.co = co + head_c + Vector((0, 0.012 * s, 0.012 * s))
    # remove the face region (front-lower) from the cap
    kill = [v for v in bm.verts if (v.co - head_c).y < -0.035 * s and (v.co - head_c).z < 0.035 * s]
    bmesh.ops.delete(bm, geom=kill, context="VERTS")
    if style == "long":
        lh = bmesh.ops.create_uvsphere(bm, u_segments=16, v_segments=10, radius=1.0)
        for v in lh["verts"]:
            v.co = Vector((v.co.x * 0.085 * s, v.co.y * 0.05 * s, v.co.z * 0.15 * s)) + head_c + Vector((0, 0.055 * s, -0.08 * s))
    if style == "bun":
        bun = bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=0.045 * s)
        for v in bun["verts"]:
            v.co += head_c + Vector((0, 0.085 * s, 0.07 * s))
    hair_me = bpy.data.meshes.new(name + "_hair")
    bm.to_mesh(hair_me)
    bm.free()
    hair = bpy.data.objects.new(name + "_hair", hair_me)
    bpy.context.scene.collection.objects.link(hair)

    extra = []
    if body["legwear"] == "skirt":
        bm = bmesh.new()
        top_z = J["pelvis"].z + 0.06 * s
        bot_z = (J["knee_l"].z + J["knee_r"].z) / 2 - 0.02 * s
        bmesh.ops.create_cone(bm, cap_ends=True, segments=24, radius1=0.20 * s, radius2=0.15 * s,
                              depth=top_z - bot_z)
        for v in bm.verts:
            v.co.y *= 0.75
            v.co.z += (top_z + bot_z) / 2
        sk = bpy.data.meshes.new(name + "_skirt")
        bm.to_mesh(sk)
        bm.free()
        so = bpy.data.objects.new(name + "_skirt", sk)
        bpy.context.scene.collection.objects.link(so)
        extra.append(("bottom", so))
    if body.get("bag"):
        bm = bmesh.new()
        bmesh.ops.create_cube(bm, size=1.0)
        for v in bm.verts:
            v.co = Vector((v.co.x * 0.06 * s, v.co.y * 0.20 * s, v.co.z * 0.22 * s))
            v.co += J["pelvis"] + Vector((0.20 * s, 0.0, 0.05 * s))
        bg = bpy.data.meshes.new(name + "_bag")
        bm.to_mesh(bg)
        bm.free()
        bo = bpy.data.objects.new(name + "_bag", bg)
        bpy.context.scene.collection.objects.link(bo)
        extra.append(("shoes", bo))   # bag shares the accessory/shoes palette slot

    # Classify body faces into parts by nearest skeleton segment.
    segs = []
    sleeve_long = body["sleeve"] == "long"
    for side in ("l", "r"):
        segs += [("bottom", J[f"hip_{side}"], J[f"knee_{side}"]),
                 ("bottom" if body["legwear"] == "pants" else "skin", J[f"knee_{side}"], J[f"ankle_{side}"]),
                 ("shoes", J[f"ankle_{side}"], J[f"toe_{side}"]),
                 ("top", J[f"shoulder_{side}"], J[f"elbow_{side}"]),
                 ("top" if sleeve_long else "skin", J[f"elbow_{side}"], J[f"wrist_{side}"]),
                 ("skin", J[f"wrist_{side}"], J[f"hand_{side}"])]
    segs += [("top", J["waist"], J["chest"]), ("top", J["chest"], J["neck"] - Vector((0, 0, 0.04 * s))),
             ("skin", J["neck"] - Vector((0, 0, 0.0)), J["head"]),
             ("bottom", J["pelvis"], J["waist"] - Vector((0, 0, 0.04 * s)))]
    for side in ("l", "r"):
        segs.append(("bottom", J["pelvis"], J[f"hip_{side}"]))
        segs.append(("top", J["chest"], J[f"shoulder_{side}"]))

    def nearest_part(p):
        best, bd = "top", 1e9
        for part, a, b in segs:
            ab = b - a
            t = 0.0 if ab.length_squared < 1e-12 else max(0.0, min(1.0, (p - a).dot(ab) / ab.length_squared))
            d = (a + ab * t - p).length
            if d < bd:
                best, bd = part, d
        return best

    mats = {p: get_part_material(p) for p in PARTS}
    for o in [obj, head, hair] + [e[1] for e in extra]:
        o.data.materials.clear()
        for p in PARTS:
            o.data.materials.append(mats[p])
    for poly in obj.data.polygons:
        poly.material_index = PARTS.index(nearest_part(Vector(poly.center)))
        poly.use_smooth = True
    for poly in head.data.polygons:
        poly.material_index = PARTS.index("skin")
        poly.use_smooth = True
    for poly in hair.data.polygons:
        poly.material_index = PARTS.index("hair")
        poly.use_smooth = True
    for part, o in extra:
        for poly in o.data.polygons:
            poly.material_index = PARTS.index(part)
            poly.use_smooth = True
    objs = [obj, head, hair] + [e[1] for e in extra]
    # join into one object
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.join()
    obj.name = name
    return obj, J


def get_part_material(part):
    name = "part_" + part
    m = bpy.data.materials.get(name)
    if m is None:
        m = bpy.data.materials.new(name)
        m.use_nodes = True
    return m


def set_material_mode(mode, metallic=False):
    """mode: 'shade' (white diffuse), 'id1' (top,bottom,skin -> RGB emission),
    'id2' (hair,shoes -> RG emission)."""
    idmap = {
        "id1": {"top": (1, 0, 0), "bottom": (0, 1, 0), "skin": (0, 0, 1), "hair": (0, 0, 0), "shoes": (0, 0, 0)},
        "id2": {"top": (0, 0, 0), "bottom": (0, 0, 0), "skin": (0, 0, 0), "hair": (1, 0, 0), "shoes": (0, 1, 0)},
    }
    for p in PARTS:
        m = get_part_material(p)
        nt = m.node_tree
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        if mode == "shade":
            bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
            bsdf.inputs["Base Color"].default_value = (0.8, 0.8, 0.8, 1)
            bsdf.inputs["Roughness"].default_value = 0.45 if p in ("skin", "hair", "shoes") else 0.75
            if metallic is True or (metallic and p in metallic):
                bsdf.inputs["Metallic"].default_value = 1.0
                bsdf.inputs["Roughness"].default_value = 0.32
            elif metallic:                          # v2 pin nails: glossy painted heads
                bsdf.inputs["Roughness"].default_value = 0.28
                if "Coat Weight" in bsdf.inputs:
                    bsdf.inputs["Coat Weight"].default_value = 0.6
            nt.links.new(bsdf.outputs[0], out.inputs["Surface"])
        else:
            em = nt.nodes.new("ShaderNodeEmission")
            c = idmap[mode][p]
            em.inputs["Color"].default_value = (c[0], c[1], c[2], 1)
            em.inputs["Strength"].default_value = 1.0
            nt.links.new(em.outputs[0], out.inputs["Surface"])


def build_aerial_mesh(name, body_id, pose_id):
    """Aerial-crowd figure (Stage 23). 'lie' poses are built upright, then laid on their back.

    Lying: rotate -90 deg about X (the front, -Y, turns up; the head goes to +Y), rest the
    lowest point on the ground and put the body's midpoint on the origin (the anchor).
    """
    from mathutils import Matrix
    body, pose = BODIES[body_id], AERIAL_POSES[pose_id]
    obj, J = build_body_mesh(name, body, pose)
    if pose["kind"] != "lie":
        return obj, J
    R = Matrix.Rotation(math.radians(-90.0), 4, "X")
    obj.data.transform(R)
    zmin = min(v.co.z for v in obj.data.vertices)
    ys = [v.co.y for v in obj.data.vertices]
    T = Matrix.Translation(Vector((0.0, -(min(ys) + max(ys)) / 2, -zmin)))
    obj.data.transform(T)
    obj.data.update()
    M = T @ R
    J = {k: M @ v for k, v in J.items()}
    return obj, J
