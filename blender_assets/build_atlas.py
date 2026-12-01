"""Render the miniature-people atlas (build-time, Blender 5.2 + Cycles).

Usage:
  blender -b --factory-startup --python blender_assets/build_atlas.py -- \
      --out blender_assets/out/people_pilot --elevations 50 58 65 \
      --bodies m_avg f_skirt --poses walk_a stand_a --headings 0 90 180 270

For every (camera elevation, body, pose, heading) it writes four PNGs:
  shade.png   RGBA16, white-albedo body lit by the shared sun + sky (straight alpha)
  id1.png     RGB16 emission coverage: R=top, G=bottom, B=skin
  id2.png     RGB16 emission coverage: R=hair, G=shoes/accessory
  shadow.png  RGBA16 shadow-catcher pass; alpha = shadow opacity on the ground
and meta.json with the projected feet anchor and camera/light parameters.
The figure is rotated in WORLD space for each heading; the light never moves.
Color management: view transform 'Standard' (sRGB OETF, no tone curve).
"""
import argparse
import json
import math
import os
import sys
import time

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import human_model as hm  # noqa: E402
import motif_models as mm  # noqa: E402

FAMILIES = {
    "people": (hm.BODIES, hm.POSES, lambda name, b, p: hm.build_body_mesh(name, hm.BODIES[b], hm.POSES[p]), False),
    "butterflies": (mm.BUTTERFLY_VARIANTS, mm.BUTTERFLY_POSES, mm.build_butterfly, False),
    "pin_nails": (mm.NAIL_VARIANTS, mm.NAIL_POSES, mm.build_nail, True),
    # v2 motif models (--family butterflies --model 2): the atlas family stays "butterflies"
    "butterflies@2": (mm.BUTTERFLY2, mm.BUTTERFLY2_POSES, mm.build_butterfly_v2, False),
    "pin_nails@2": (mm.NAIL2, mm.NAIL2_POSES, mm.build_nail_v2, {"bottom"}),
    # Stage 23 aerial crowd: same bodies, livelier poses (run, wave, cheer, point, lying)
    "aerial": (hm.BODIES, hm.AERIAL_POSES, hm.build_aerial_mesh, False),
}

ATLAS_VERSION = "people_atlas_v1"
CAMERA_VERSION = "ortho_v1"
LIGHT_VERSION = "sun_v3_screen48_len082"


def parse():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--elevations", type=float, nargs="+", default=[58.0])
    ap.add_argument("--family", default="people", choices=sorted({k.split("@")[0] for k in FAMILIES}))
    ap.add_argument("--model", type=int, default=1, help="motif model version (2: butterflies / pin nails v2)")
    ap.add_argument("--atlas-version", default=None)
    ap.add_argument("--bodies", nargs="+", default=None, help="body / variant ids (default: all of the family)")
    ap.add_argument("--poses", nargs="+", default=None)
    ap.add_argument("--headings", type=float, nargs="+", default=[0, 45, 90, 135, 180, 225, 270, 315])
    ap.add_argument("--res", type=int, default=256)
    ap.add_argument("--ortho", type=float, default=3.0)
    ap.add_argument("--samples", type=int, default=48)
    ap.add_argument("--shadow_angle", type=float, default=35.0, help="screen deg, 0=right 90=down")
    ap.add_argument("--shadow_len", type=float, default=0.72, help="screen shadow length / projected height")
    ap.add_argument("--sun_angle", type=float, default=3.0, help="sun disc angle (deg): shadow penumbra softness")
    ap.add_argument("--light_version", default=None)
    ap.add_argument("--target_x", type=float, default=0.42, help="camera aim x (m); negative when shadows fall left")
    ap.add_argument("--passes", default="all", choices=["all", "shadow"],
                    help="'shadow' re-renders only the sun-dependent shadow pass of existing assets")
    return ap.parse_args(argv)


def setup_scene(args):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    prefs = bpy.context.preferences.addons["cycles"].preferences
    try:
        prefs.compute_device_type = "METAL"
        # Background kernel specialization crashed Blender 5.2.3 (MTLBinaryArchive
        # serialize); generic kernels are stable and fast enough for small sprites.
        if hasattr(prefs, "kernel_optimization_level"):
            prefs.kernel_optimization_level = "OFF"
        prefs.get_devices()
        for d in prefs.devices:
            d.use = True
        sc.cycles.device = "GPU"
    except Exception as e:  # CPU fallback keeps the build reproducible
        print("GPU unavailable, using CPU:", e)
    sc.cycles.samples = args.samples
    sc.cycles.use_denoising = False
    sc.cycles.max_bounces = 4
    sc.render.resolution_x = args.res
    sc.render.resolution_y = args.res
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = True
    sc.render.filter_size = 1.2
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.look = "None"
    sc.view_settings.exposure = 0.0
    sc.view_settings.gamma = 1.0
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGBA"
    sc.render.image_settings.color_depth = "16"
    world = bpy.data.worlds.new("world")
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    bg.inputs["Color"].default_value = (0.95, 0.95, 1.0, 1)
    bg.inputs["Strength"].default_value = 0.45
    sc.world = world
    # ground shadow catcher
    bpy.ops.mesh.primitive_plane_add(size=20, location=(0, 0, 0))
    ground = bpy.context.active_object
    ground.name = "ground"
    ground.is_shadow_catcher = True
    return sc, ground


def setup_camera(sc, elev_deg, args):
    e = math.radians(elev_deg)
    cam_data = bpy.data.cameras.new("cam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = args.ortho
    cam = bpy.data.objects.new("cam", cam_data)
    sc.collection.objects.link(cam)
    target = Vector((args.target_x, -0.30, 0.55))
    d = Vector((0, -math.cos(e), math.sin(e)))
    cam.location = target + d * 10
    cam.rotation_euler = (-d).to_track_quat("-Z", "Y").to_euler()
    cam_data.clip_end = 40
    sc.camera = cam
    return cam


def setup_sun(sc, elev_deg, args):
    """Choose the sun so the projected shadow has the measured screen angle and length."""
    e = math.radians(elev_deg)
    a = math.radians(args.shadow_angle)
    # ground direction (x right, y away from camera) whose screen projection points at angle a
    ux, uy = math.cos(a), -math.sin(a) / math.sin(e)
    n = math.hypot(ux, uy)
    ux, uy = ux / n, uy / n
    screen_per_ground = math.sqrt(ux ** 2 + (uy * math.sin(e)) ** 2)
    H = 1.76
    h_screen = H * math.cos(e)
    Lg = args.shadow_len * h_screen / screen_per_ground
    sun_el = math.atan2(H, Lg)
    light_dir = Vector((ux * math.cos(sun_el), uy * math.cos(sun_el), -math.sin(sun_el)))
    ld = bpy.data.lights.new("sun", type="SUN")
    ld.energy = 3.2
    ld.angle = math.radians(args.sun_angle)    # penumbra softness (3 deg = short soft penumbra)
    sun = bpy.data.objects.new("sun", ld)
    sc.collection.objects.link(sun)
    sun.rotation_euler = light_dir.to_track_quat("-Z", "Y").to_euler()
    return sun, dict(sun_elevation_deg=math.degrees(sun_el), ground_dir=[ux, uy],
                     light_dir=list(light_dir), energy=ld.energy, angle_deg=args.sun_angle)


def project(sc, cam, p):
    v = world_to_camera_view(sc, cam, Vector(p))
    return (v.x * sc.render.resolution_x, (1 - v.y) * sc.render.resolution_y)


def render_to(path):
    bpy.context.scene.render.filepath = path
    bpy.ops.render.render(write_still=True)


def main():
    global LIGHT_VERSION
    args = parse()
    LIGHT_VERSION = args.light_version or LIGHT_VERSION
    variants, poses, builder, metallic = FAMILIES[args.family if args.model == 1 else f"{args.family}@{args.model}"]
    args.bodies = args.bodies or list(variants)
    args.poses = args.poses or list(poses)
    atlas_version = args.atlas_version or (ATLAS_VERSION if args.family == "people" else f"{args.family}_atlas_v1")
    os.makedirs(args.out, exist_ok=True)
    t0 = time.time()
    index = []
    for elev in args.elevations:
        mm.ELEV = elev
        sc, ground = setup_scene(args)
        cam = setup_camera(sc, elev, args)
        sun, sun_meta = setup_sun(sc, elev, args)
        for body_id in args.bodies:
            for pose_id in args.poses:
                obj, J = builder(f"{body_id}_{pose_id}", body_id, pose_id)
                body = hm.BODIES.get(body_id, {})
                for heading in args.headings:
                    obj.rotation_euler = (0, 0, math.radians(heading))
                    bpy.context.view_layer.update()
                    aid = f"e{int(elev)}_{body_id}_{pose_id}_h{int(heading):03d}"
                    d = os.path.join(args.out, aid)
                    shadow_only = args.passes == "shadow"
                    marker = os.path.join(d, "shadow_" + LIGHT_VERSION + ".done")
                    if (not shadow_only and os.path.exists(os.path.join(d, "meta.json"))) or \
                            (shadow_only and os.path.exists(marker)):
                        index.append(aid)     # resumable: finished assets are kept
                        continue
                    os.makedirs(d, exist_ok=True)
                    if shadow_only:
                        hm.set_material_mode("shade", metallic)
                        sun.hide_render = False
                        sc.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.45
                        ground.hide_render = False
                        obj.visible_camera = False
                        sc.cycles.samples = args.samples
                        render_to(os.path.join(d, "shadow.png"))
                        obj.visible_camera = True
                        with open(os.path.join(d, "meta.json")) as f:
                            meta = json.load(f)
                        meta["sun"] = sun_meta
                        meta["light_version"] = LIGHT_VERSION
                        with open(os.path.join(d, "meta.json"), "w") as f:
                            json.dump(meta, f, indent=1)
                        open(marker, "w").close()
                        index.append(aid)
                        print("rendered shadow", aid, f"{time.time() - t0:.1f}s", flush=True)
                        continue
                    # shade pass: ground hidden
                    ground.hide_render = True
                    obj.visible_camera = True
                    hm.set_material_mode("shade", metallic)
                    sc.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.45
                    sun.hide_render = False
                    sc.cycles.samples = args.samples
                    render_to(os.path.join(d, "shade.png"))
                    # id passes: emission only
                    sun.hide_render = True
                    sc.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.0
                    sc.cycles.samples = 16
                    for m in ("id1", "id2"):
                        hm.set_material_mode(m)
                        render_to(os.path.join(d, f"{m}.png"))
                    # shadow pass: figure invisible to camera, still casting
                    hm.set_material_mode("shade", metallic)
                    sun.hide_render = False
                    sc.world.node_tree.nodes["Background"].inputs["Strength"].default_value = 0.45
                    ground.hide_render = False
                    obj.visible_camera = False
                    sc.cycles.samples = args.samples
                    render_to(os.path.join(d, "shadow.png"))
                    obj.visible_camera = True
                    # metadata
                    head_top = obj.matrix_world @ (J["head"] + Vector((0, 0, 0.125 * body.get("height", 1.76) / 1.76)))
                    meta = dict(
                        asset_id=aid, atlas_version=atlas_version, camera_version=CAMERA_VERSION,
                        light_version=LIGHT_VERSION, family=args.family, body=body_id, pose=pose_id,
                        model_id=f"{body_id}_{pose_id}", heading_deg=heading, elevation_deg=elev,
                        res=args.res, ortho_scale=args.ortho, px_per_m=args.res / args.ortho,
                        anchor_px=project(sc, cam, (0, 0, 0)),
                        head_top_px=project(sc, cam, head_top),
                        body_height_m=body.get("height"), sun=sun_meta,
                        wardrobe=dict(sleeve=body.get("sleeve"), legwear=body.get("legwear"), hair=body.get("hair")),
                        color="Standard view transform: sRGB-encoded PNG16, straight alpha",
                        blender=bpy.app.version_string,
                    )
                    with open(os.path.join(d, "meta.json"), "w") as f:
                        json.dump(meta, f, indent=1)
                    index.append(aid)
                    print("rendered", aid, f"{time.time() - t0:.1f}s", flush=True)
                bpy.data.objects.remove(obj)
    with open(os.path.join(args.out, "index.json"), "w") as f:
        json.dump(dict(assets=index, atlas_version=atlas_version, args=vars(args),
                       seconds=time.time() - t0), f, indent=1)
    print("DONE", len(index), "assets in", round(time.time() - t0, 1), "s")


if __name__ == "__main__":
    main()
