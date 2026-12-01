"""Assembly animation: the figures of a finished scene start scattered over the
canvas, walk to their places and form the artwork.

Inputs are the saved PlacementScene, the StylePreset, the Atlas and a few motion
parameters. As with the still compositor, no photograph is involved, and the
last frame is the scene itself (tests/test_core.py checks it against
render_scene).

Motion, per figure (all seeded, so a given scene + params always gives the same film):
  * start   uniform random point on the canvas; the figure stands there facing
            the way it is about to go (stand pose of its own body and camera)
  * path    quadratic Bezier from start to its feet point in the scene, bent
            sideways by `swirl` (mostly to one side, so the crowd circulates)
  * timing  departs in the first part of the gather phase, arrives in the
            second; smoothstep easing. `order` decides who arrives first:
            random, center_out (the middle of the picture forms first) or
            outside_in.
  * gait    while moving it uses the atlas walk poses (walk_c, walk_a, walk_d,
            walk_b = one stride cycle) in the 45 degree heading closest to its
            screen direction, stepping at `cadence` strides per second
  * arrival switches to its own asset in the scene: from then on it is exactly
            the still artwork's figure

Painter order while moving follows the current feet y (plus the scene's own
depth jitter), so it converges to the scene's depth order on arrival.

Frames are composited with the same model as compositor.render_region (paper,
max-combined ground shadows, premultiplied linear "over") by the shared compiled kernel
(fastkernel): about 20 ms per 1350 px frame for 20k-27k figures on an M4. Without
numba a numpy per-figure loop gives the same frames about 30x slower.
"""
from __future__ import annotations

import math
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np

from . import fastkernel
from .compositor import PART_ORDER, output_size, paper, shadow_scale
from .fastkernel import SpriteBank, composite, srgb8_lut, to_srgb8

ANIM_DEFAULTS = dict(fps=30, hold_start=0.6, gather=5.0, hold_end=1.6, order="random", swirl=0.35,
                     cadence=2.2, seed=7, motion="auto", wingbeat=7.0)
ORDERS = ("random", "center_out", "outside_in", "top_down")
MOTIONS = ("auto", "walk", "flutter", "drop", "glide")
# one stride cycle, in gait-phase order (blender_assets/human_model.py: c 0.2pi, a 0.5pi, d 1.2pi, b 1.5pi)
GAIT = ("walk_c", "walk_a", "walk_d", "walk_b")
GAIT_PHASE = np.array([0.2, 0.5, 1.2, 1.5]) * math.pi


def _ease(u):
    """Smoothstep: walkers speed up from rest and slow down into their place."""
    return u * u * (3.0 - 2.0 * u)


def _gait_index(phase):
    """Nearest walk key pose for a gait phase (radians)."""
    d = np.abs(((phase[:, None] - GAIT_PHASE[None, :]) + math.pi) % (2 * math.pi) - math.pi)
    return d.argmin(1)


class Assembly:
    """Precomputed motion plan + sprite bank for one scene at one output size."""

    def __init__(self, scene, preset, atlas, out_long, params=None, log=None):
        t0 = time.time()
        self.p = p = {**ANIM_DEFAULTS, **(params or {})}
        if p["order"] not in ORDERS:
            raise ValueError(f"order must be one of {ORDERS}")
        if p["motion"] not in MOTIONS:
            raise ValueError(f"motion must be one of {MOTIONS}")
        self.scene, self.preset, self.atlas, self.out_long = scene, preset, atlas, int(out_long)
        self.W, self.H = output_size(scene, self.out_long)
        objs = scene.objects
        n = self.n = len(objs)
        ex = np.array(scene.extent)
        rng = np.random.default_rng(p["seed"])

        self.final = np.array([o.anchor_xy for o in objs], np.float64).reshape(n, 2)
        self.height = np.array([o.projected_height for o in objs], np.float64)
        self.depth_off = np.array([o.depth_key for o in objs], np.float64) - self.final[:, 1]
        self.fg = np.array([shadow_scale(o, preset) for o in objs], np.float32)
        self.C = np.array([[o.palette[k] for k in PART_ORDER] for o in objs], np.float32).reshape(n, 5, 3)

        # --- motion kind: people walk, butterflies flutter in from outside, nails drop from above
        poses = {atlas.assets[a]["meta"].get("pose") for a in atlas.ids}
        fam = getattr(preset, "family", "people")
        if p["motion"] == "auto":
            p["motion"] = ("walk" if fam == "people" else "flutter" if {"open", "raised"} <= poses
                           else "drop" if fam == "pin_nails" else "glide")
        self.motion = p["motion"]
        # --- paths
        self.start = rng.uniform(0.0, 1.0, (n, 2)) * ex
        if self.motion == "flutter":         # from a ring just outside the canvas, all around
            ang = rng.uniform(0, 2 * math.pi, n)
            rad = 0.62 * np.hypot(*ex) * rng.uniform(1.0, 1.25, n)
            self.start = ex / 2 + np.stack([np.cos(ang), np.sin(ang)], 1) * rad[:, None]
        elif self.motion == "drop":          # straight down from above the top edge (waiting nails are unseen)
            fin = np.array([o.anchor_xy for o in objs], np.float64).reshape(n, 2)
            self.start = np.stack([fin[:, 0], -ex[1] * rng.uniform(0.04, 0.3, n)], 1)
        d = self.final - self.start
        dist = np.hypot(d[:, 0], d[:, 1])
        perp = np.stack([-d[:, 1], d[:, 0]], 1)
        side = np.where(rng.random(n) < 0.8, 1.0, -1.0)
        swirl = 0.0 if self.motion == "drop" else p["swirl"]
        self.ctrl = 0.5 * (self.start + self.final) + perp * (swirl * side * rng.uniform(0.4, 1.0, n))[:, None]
        self.wobble = rng.uniform(0.004, 0.012, n) * (self.motion == "flutter")   # flight wobble amplitude
        self.wfreq = rng.uniform(0.8, 1.6, n)

        # --- timing: rank in [0, 1] decides who goes (and arrives) first
        if p["order"] == "random":
            rank = rng.random(n)
        else:
            c = self.final - ex / 2
            r = np.hypot(c[:, 0], c[:, 1])
            r = r / max(r.max(), 1e-9)
            rank = r if p["order"] == "center_out" else 1.0 - r
            if p["order"] == "top_down":
                rank = self.final[:, 1] / max(ex[1], 1e-9)
            rank = np.clip(0.8 * rank + 0.2 * rng.random(n), 0, 1)
        g, t_in = p["gather"], p["hold_start"]
        self.depart = t_in + g * 0.3 * np.clip(0.75 * rank + 0.25 * rng.random(n), 0, 1)
        self.arrive = t_in + g * (0.5 + 0.5 * np.clip(0.8 * rank + 0.2 * rng.random(n), 0, 1))
        self.arrive = np.maximum(self.arrive, self.depart + 0.15 * g * np.minimum(1.0, dist / 0.3) + 0.05)
        self.arrive = np.minimum(self.arrive, t_in + g)
        self.phase0 = rng.uniform(0, 2 * math.pi, n)
        self.duration = t_in + g + p["hold_end"]

        # --- sprite bank: own asset, idle stand pose, 4 walk poses x 8 headings
        self.bank = SpriteBank(atlas)
        self._sprite = self.bank.get
        self._sin_elev = np.empty(n)
        self.own = np.empty(n, np.int32)
        self.walk = np.full((n, 4, 8), -1, np.int32)
        self.stand = np.full((n, 8), -1, np.int32)
        # sibling assets of the same body and camera, by (elevation, body, pose, heading)
        sib = {}
        for aid in atlas.ids:
            m = atlas.assets[aid]["meta"]
            sib[(m.get("elevation_deg"), m.get("body"), m.get("pose"), int(round(m.get("heading_deg", 0))) % 360)] = aid
        rows = {}                    # (elevation, body, stand pose, quantised height) -> (stand row, walk table)
        for i, o in enumerate(objs):
            hp = o.projected_height * self.out_long
            j = self.own[i] = self._sprite(o.asset_id, hp)
            m = atlas.assets[o.asset_id]["meta"]
            elev = m.get("elevation_deg", 90.0)
            self._sin_elev[i] = math.sin(math.radians(elev))
            stand_pose = "stand_a" if o.instance_id % 2 else "stand_b"
            key = (elev, m.get("body"), stand_pose, max(1, int(round(hp * 2))))
            if key not in rows:
                names = [[sib.get((elev, m.get("body"), pose, 45 * k)) for k in range(8)] for pose in (stand_pose,) + GAIT]
                if all(a is not None for row in names for a in row):
                    tab = [[self._sprite(a, hp) for a in row] for row in names]
                    rows[key] = (tab[0], tab[1:])
                else:        # no walk cycle in this atlas (butterflies, nails): the motif glides as itself
                    rows[key] = None
            if rows[key] is None:
                self.stand[i], self.walk[i] = j, j
            else:
                self.stand[i], self.walk[i] = rows[key]
        self.walking = bool((self.walk != self.own[:, None, None]).any()) and self.motion == "walk"
        self.flap = None
        if self.motion == "flutter":
            hds = sorted({int(round(atlas.assets[a]["meta"].get("heading_deg", 0))) % 360 for a in atlas.ids})
            self.flap_headings = np.array(hds, np.float64)
            self.flap = np.empty((n, len(hds), 2), np.int32)
            cache = {}
            for i, o in enumerate(objs):
                m = atlas.assets[o.asset_id]["meta"]
                hp = o.projected_height * self.out_long
                key = (m.get("elevation_deg"), m.get("body"), max(1, int(round(hp * 2))))
                if key not in cache:
                    tab = []
                    for h in hds:
                        row = []
                        for pose in ("open", "raised"):
                            a = sib.get((m.get("elevation_deg"), m.get("body"), pose, h)) or o.asset_id
                            row.append(self._sprite(a, hp))
                        tab.append(row)
                    cache[key] = tab
                self.flap[i] = cache[key]
        self.paper = paper(preset.background, scene.extent, self.out_long, (0, 0, self.W, self.H)).astype(np.float32)
        self.k_sh = np.float32(preset.light["shadow_strength"])
        self.lut = srgb8_lut()
        self.setup_s = time.time() - t0
        if log:
            log(f"animation: {n} figures, {self.bank.n} sprites, {self.n_frames} frames, setup {self.setup_s:.1f}s")

    @property
    def n_frames(self):
        return int(round(self.duration * self.p["fps"])) + 1

    def time_of(self, k):
        return min(self.duration, k / self.p["fps"])

    # ---------------------------------------------------------------- motion
    def state(self, t):
        """Per-figure (xy, sprite index, painter key) at time t (seconds)."""
        span = np.maximum(self.arrive - self.depart, 1e-6)
        u = np.clip((t - self.depart) / span, 0.0, 1.0)
        if self.motion == "drop":            # falls (accelerating), lands with a small bounce
            e = np.where(u < 0.82, (u / 0.82) ** 2, 1.0 - 0.06 * np.sin(np.pi * (u - 0.82) / 0.18))
            s = e[:, None]
        else:
            s = _ease(u)[:, None]
        xy = (1 - s) ** 2 * self.start + 2 * (1 - s) * s * self.ctrl + s ** 2 * self.final
        if self.motion == "flutter":         # wavy flight that settles on arrival
            d = self.final - self.start
            nrm = np.stack([-d[:, 1], d[:, 0]], 1) / np.maximum(np.hypot(d[:, 0], d[:, 1]), 1e-9)[:, None]
            w = self.wobble * np.sin(2 * math.pi * self.wfreq * (t - self.depart) + self.phase0) * (1.0 - s[:, 0])
            xy = xy + nrm * w[:, None]
        arrived = u >= 1.0
        xy[arrived] = self.final[arrived]
        spr = self.own.copy()
        if self.flap is not None:
            moving = (u > 0.0) & ~arrived
            tan = self.final - xy
            hd = np.degrees(np.arctan2(tan[:, 0], tan[:, 1] / self._sin_elev)) % 360.0
            dif = np.abs(((hd[:, None] - self.flap_headings[None, :]) + 180.0) % 360.0 - 180.0)
            hk = np.argmin(dif, 1)
            beat = (np.floor(2 * self.p["wingbeat"] * t + self.phase0) % 2).astype(np.int64)
            rows = np.arange(self.n)
            # waiting butterflies (not yet departed) rest with raised wings off-canvas
            spr[moving] = self.flap[rows[moving], hk[moving], beat[moving]]
        if self.walking:          # figures without a walk cycle have walk/stand tables equal to their own sprite
            tan = 2 * (1 - s) * (self.ctrl - self.start) + 2 * s * (self.final - self.ctrl)
            tan = np.where(np.hypot(tan[:, 0], tan[:, 1])[:, None] > 1e-9, tan, self.final - self.start)
            # heading 0 faces the camera (down the screen); 90 faces screen right
            hd = np.degrees(np.arctan2(tan[:, 0], tan[:, 1] / self._sin_elev)) % 360.0
            hk = np.round(hd / 45.0).astype(np.int64) % 8
            moving = (u > 0.0) & ~arrived
            idle = u <= 0.0
            gait = _gait_index(self.phase0 + 2 * math.pi * self.p["cadence"] * np.maximum(t - self.depart, 0.0))
            rows = np.arange(self.n)
            spr[moving] = self.walk[rows[moving], gait[moving], hk[moving]]
            spr[idle] = self.stand[rows[idle], hk[idle]]
        key = xy[:, 1] + self.depth_off
        return xy, spr, key

    # ---------------------------------------------------------------- frames
    def frame(self, t):
        """sRGB8 frame (H, W, 3) at time t."""
        xy, spr, key = self.state(t)
        spr = spr.astype(np.int64)
        order = np.lexsort((np.arange(self.n), key)).astype(np.int64)      # same tie-break as the compositor
        px = np.round(xy[:, 0] * self.out_long - self.bank.ax[spr]).astype(np.int64)
        py = np.round(xy[:, 1] * self.out_long - self.bank.ay[spr]).astype(np.int64)
        if fastkernel.HAVE_NUMBA:
            img = composite(self.bank, self.paper, 0, 0, self.k_sh, order, spr, px, py, self.fg, self.C)["img"]
            return to_srgb8(img, self.lut)
        out = np.empty((self.H, self.W, 3), np.uint8)
        _composite_np(self.paper, self.k_sh, order, spr, px, py, self.fg, self.C, *self.bank.args(), self.lut, out)
        return out

    def frames(self, cancel=None):
        for k in range(self.n_frames):
            if cancel is not None and cancel():
                raise InterruptedError("animation export cancelled")
            yield k, self.frame(self.time_of(k))


# ------------------------------------------------------------- compositing ----

def _composite_np(paper_, k_sh, order, spr, px, py, fg, C, off, bh, bw, Q, A, S, lut, out):
    """Same result with numpy slices per figure (fallback when numba is not installed)."""
    H, W = paper_.shape[:2]
    shadow = np.zeros((H, W), np.float32)
    boxes = []
    for o in order:
        s = spr[o]
        h, w, x0, y0 = int(bh[s]), int(bw[s]), int(px[o]), int(py[o])
        sy0, sx0, sy1, sx1 = max(0, y0), max(0, x0), min(H, y0 + h), min(W, x0 + w)
        if sy0 >= sy1 or sx0 >= sx1:
            continue
        sl = (slice(sy0 - y0, sy1 - y0), slice(sx0 - x0, sx1 - x0))
        base = int(off[s])
        boxes.append((o, base, h, w, sl, (slice(sy0, sy1), slice(sx0, sx1))))
        sub = S[base:base + h * w].reshape(h, w)[sl] * fg[o]
        np.maximum(shadow[sy0:sy1, sx0:sx1], sub, out=shadow[sy0:sy1, sx0:sx1])
    img = paper_ * (np.float32(1.0) - k_sh * shadow)[..., None]
    for o, base, h, w, sl, dst in boxes:
        q = Q[base:base + h * w].reshape(h, w, 5)[sl]
        a = A[base:base + h * w].reshape(h, w)[sl]
        img[dst] = q @ C[o] + (np.float32(1.0) - a)[..., None] * img[dst]
    out[:] = lut[(np.clip(img, 0, 1) * np.float32(65535.0) + np.float32(0.5)).astype(np.int64)]


# ------------------------------------------------------------------ video ----

def export_video(assembly, path, progress=None, cancel=None, crf=17):
    """Encode all frames to `path` (.mp4). H.264 through ffmpeg when it is on PATH,
    otherwise MPEG-4 Part 2 through OpenCV. Returns dict(path, frames, seconds, codec)."""
    t0 = time.time()
    path = Path(path)
    W, H = assembly.W, assembly.H
    fps = assembly.p["fps"]
    ff = shutil.which("ffmpeg")
    if ff:
        cmd = [ff, "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
               "-r", str(fps), "-i", "-", "-vf", "pad=ceil(iw/2)*2:ceil(ih/2)*2", "-c:v", "libx264",
               "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(path)]
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            for k, fr in assembly.frames(cancel):
                proc.stdin.write(fr.tobytes())
                if progress:
                    progress(k + 1, assembly.n_frames)
        except BaseException:
            proc.kill()
            proc.wait()
            path.unlink(missing_ok=True)
            raise
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg failed: {err.strip()}")
        codec = "h264 (ffmpeg)"
    else:
        import cv2
        vw = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (W, H))
        if not vw.isOpened():
            raise RuntimeError("no video encoder available (install ffmpeg)")
        try:
            for k, fr in assembly.frames(cancel):
                vw.write(np.ascontiguousarray(fr[..., ::-1]))
                if progress:
                    progress(k + 1, assembly.n_frames)
        except BaseException:
            vw.release()
            path.unlink(missing_ok=True)
            raise
        vw.release()
        codec = "mpeg4 (opencv)"
    return dict(path=str(path), frames=assembly.n_frames, size=(W, H), fps=fps, codec=codec,
                seconds=time.time() - t0)


# ------------------------------------------------------------- reveal film ----
class Reveal:
    """Camera film on the finished artwork: it opens close on a feature (the eyes), where the
    motifs are seen one by one, and pulls back smoothly until the whole portrait is in view.

    Every frame is a fresh render of the visible region at that zoom (compositor.ViewRenderer),
    so the motifs stay crisp at every scale. Same frames()/n_frames/W/H/p interface as
    Assembly, so export_video and the app's player take either.
    """

    def __init__(self, scene, preset, atlas, out_long, focus=None, params=None, log=None):
        from .compositor import ViewRenderer
        self.p = p = {**dict(fps=30, hold_start=0.8, pull=3.8, hold_end=1.4, zoom0=9.0), **(params or {})}
        self.scene, self.out_long = scene, int(out_long)
        self.W, self.H = output_size(scene, self.out_long)
        ex = np.array(scene.extent, np.float64)
        self.center = ex / 2
        self.focus = np.array(focus if focus is not None else self.center, np.float64)
        self.vr = ViewRenderer(scene, preset, atlas)
        self.duration = p["hold_start"] + p["pull"] + p["hold_end"]
        self.lut = srgb8_lut()
        if log:
            log(f"reveal: {len(scene.objects)} figures, {self.n_frames} frames, zoom {p['zoom0']:g}x -> 1x")

    @property
    def n_frames(self):
        return int(round(self.duration * self.p["fps"])) + 1

    def time_of(self, k):
        return min(self.duration, k / self.p["fps"])

    def zoom_at(self, t):
        u = np.clip((t - self.p["hold_start"]) / self.p["pull"], 0.0, 1.0)
        e = u * u * u * (u * (6 * u - 15) + 10)                 # smootherstep: gentle start and landing
        return float(self.p["zoom0"] ** (1.0 - e))              # exponential: constant perceived speed

    def frame(self, t):
        z = self.zoom_at(t)
        z0 = self.p["zoom0"]
        w = (1.0 - 1.0 / z) / max(1.0 - 1.0 / z0, 1e-9)        # 1 at the close-up, 0 at full view
        c = self.center + (self.focus - self.center) * w
        L = self.out_long * z
        x0 = int(round(c[0] * L - self.W / 2))
        y0 = int(round(c[1] * L - self.H / 2))
        x0 = min(max(x0, 0), int(round(self.scene.extent[0] * L)) - self.W)
        y0 = min(max(y0, 0), int(round(self.scene.extent[1] * L)) - self.H)
        img = self.vr.region(L, (x0, y0, x0 + self.W, y0 + self.H))["rgb"]
        return to_srgb8(img, self.lut)

    def frames(self, cancel=None):
        for k in range(self.n_frames):
            if cancel is not None and cancel():
                raise InterruptedError("reveal export cancelled")
            yield k, self.frame(self.time_of(k))


class Letterbox:
    """Any film (Assembly / Reveal) centred on a paper-coloured canvas of another aspect, e.g. 9:16 for
    social video. Same interface (frames, n_frames, W, H, p, frame, time_of, duration)."""

    def __init__(self, film, aspect=(9, 16), paper_srgb8=(239, 231, 221)):
        self.film, self.p, self.duration = film, film.p, film.duration
        aw, ah = aspect
        self.W = film.W + (film.W % 2)
        self.H = max(film.H, int(round(self.W * ah / aw)))
        self.H += self.H % 2
        if film.W * ah < film.H * aw:              # film is taller than the target aspect: widen instead
            self.H = film.H + (film.H % 2)
            self.W = int(round(self.H * aw / ah)) + int(round(self.H * aw / ah)) % 2
        self.ox, self.oy = (self.W - film.W) // 2, (self.H - film.H) // 2
        self.bg = np.array(paper_srgb8, np.uint8)

    @property
    def n_frames(self):
        return self.film.n_frames

    def time_of(self, k):
        return self.film.time_of(k)

    def _pad(self, fr):
        out = np.empty((self.H, self.W, 3), np.uint8)
        out[:] = self.bg
        out[self.oy:self.oy + fr.shape[0], self.ox:self.ox + fr.shape[1]] = fr
        return out

    def frame(self, t):
        return self._pad(self.film.frame(t))

    def frames(self, cancel=None):
        for k, fr in self.film.frames(cancel):
            yield k, self._pad(fr)
