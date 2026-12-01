// Assembly animation plan (port of the ideas in crowd_art/rendering/animation.py), derived only
// from the scene + atlas + a seed: no photograph is involved and the last frame is the still.
//   people       start scattered over the canvas standing, walk curved paths with the atlas walk
//                cycle (walk_c, walk_a, walk_d, walk_b) in the 45-degree heading nearest their
//                screen direction, then switch to their own pose on arrival
//   butterflies  start outside / around the canvas and flutter in: heading follows the flight
//                direction, wings cycle raised -> open -> flat -> open, the body flies above its
//                ground shadow and lands softly
//   pin nails    drop straight down onto their spot (staggered from the centre), with a small
//                bounce; the shadow tightens as the nail lands
import 'dart:math' as math;
import 'dart:typed_data';

import 'rng.dart';
import 'scene.dart';
import 'style.dart';

enum Motion { walk, flutter, drop }

class AnimParams {
  final double holdStart, gather, holdEnd, swirl, cadence;
  final String order; // random | center_out | outside_in
  final int seed;
  const AnimParams({
    this.holdStart = 0.4,
    this.gather = 5.0,
    this.holdEnd = 1.2,
    this.swirl = 0.35,
    this.cadence = 2.2,
    this.order = 'outside_in',
    this.seed = 7,
  });
}

const _gait = ['walk_c', 'walk_a', 'walk_d', 'walk_b'];
const _gaitPhase = [0.2 * math.pi, 0.5 * math.pi, 1.2 * math.pi, 1.5 * math.pi];
const _wing = ['raised', 'open', 'flat', 'open'];
const _wing2 = ['raised', 'open', 'raised', 'open'];

/// Walkers enter at speed and slow down into their place (ease-out with a short ease-in).
double _easeOut(double u) {
  final v = 1 - u;
  return 1 - v * v * (1 + 0.6 * u);
}

class Assembly {
  final Scene scene;
  final AtlasMeta atlas;
  final AnimParams p;
  final Motion motion;
  final int n;
  late final Float32List sx, sy, cx, cy, depart, arrive, phase0, alt0;
  late final Int32List stand; // n x H (H headings in the atlas)
  late final Int32List cycle; // n x 4 x H (walk poses / wing poses by heading)
  late final int H;
  late final double hStep;
  late final double duration;
  late final double shadowDirX, shadowDirY;
  final double _sinElev = math.sin(55 * math.pi / 180);

  Assembly(this.scene, this.atlas, {this.p = const AnimParams()})
    : n = scene.n,
      motion = atlas.family == 'butterflies'
          ? Motion.flutter
          : atlas.family == 'pin_nails'
          ? Motion.drop
          : Motion.walk {
    final rng = Rng(p.seed);
    final ex = scene.extentX, ey = scene.extentY;
    sx = Float32List(n);
    sy = Float32List(n);
    cx = Float32List(n);
    cy = Float32List(n);
    depart = Float32List(n);
    arrive = Float32List(n);
    phase0 = Float32List(n);
    alt0 = Float32List(n);
    // ground-shadow direction (feet -> shadow centre), from the atlas
    final a0 = atlas.assets.first;
    final s = a0.shadow;
    if (s != null) {
      final dx = (s[4] + s[2] / 2) / atlas.shadowScale - a0.ax, dy = (s[5] + s[3] / 2) / atlas.shadowScale - a0.ay;
      final l = math.sqrt(dx * dx + dy * dy);
      shadowDirX = l > 0 ? dx / l : 0.6;
      shadowDirY = l > 0 ? dy / l : 0.8;
    } else {
      shadowDirX = 0.6;
      shadowDirY = 0.8;
    }
    final g = p.gather, tIn = p.holdStart;
    for (var i = 0; i < n; i++) {
      final fx = scene.x[i], fy = scene.y[i];
      double stx, sty;
      final fringe = scene.layer[i] == 1;
      // direction from the canvas centre to the figure's place (the crowd streams in radially)
      final ang0 = math.atan2(fy - ey * 0.45, fx - ex / 2);
      if (fringe && motion != Motion.drop) {
        // onlookers: already on the paper, they only stroll a few steps into place
        final a = rng.next() * 2 * math.pi;
        final r = 0.02 + 0.05 * rng.next();
        stx = fx + math.cos(a) * r;
        sty = fy + math.sin(a) * r;
      } else if (motion == Motion.flutter) {
        // fly in from just beyond the edges
        final ang = ang0 + (rng.next() - 0.5) * 1.6;
        final r = 0.5 + 0.25 * rng.next();
        stx = ex / 2 + math.cos(ang) * r;
        sty = ey * 0.45 + math.sin(ang) * r * 1.1;
      } else if (motion == Motion.drop) {
        stx = fx;
        sty = fy;
      } else {
        // walk in from outside the frame, roughly from the side they will stand on
        final ang = ang0 + (rng.next() - 0.5) * 1.2;
        final r = 0.56 + 0.22 * rng.next();
        stx = ex / 2 + math.cos(ang) * r;
        sty = ey * 0.45 + math.sin(ang) * r * 1.15;
      }
      sx[i] = stx;
      sy[i] = sty;
      final dx = fx - stx, dy = fy - sty;
      final dist = math.sqrt(dx * dx + dy * dy);
      final side = rng.next() < 0.8 ? 1.0 : -1.0;
      final bend = p.swirl * side * (0.4 + 0.6 * rng.next());
      cx[i] = 0.5 * (stx + fx) - dy * bend;
      cy[i] = 0.5 * (sty + fy) + dx * bend;
      double rank;
      if (p.order == 'random' && motion != Motion.drop) {
        rank = rng.next();
      } else {
        final ccx = fx - ex / 2, ccy = fy - ey * 0.45;
        var r = math.sqrt(ccx * ccx + ccy * ccy) / 0.7;
        r = r.clamp(0.0, 1.0);
        rank = (p.order == 'outside_in' && motion != Motion.drop) ? 1 - r : r;
        rank = (0.8 * rank + 0.2 * rng.next()).clamp(0.0, 1.0);
      }
      if (fringe && motion != Motion.drop) {
        depart[i] = tIn * rng.next();
        arrive[i] = depart[i] + 1.2 + 1.5 * rng.next();
        alt0[i] = motion == Motion.flutter ? 0.01 : 0;
        phase0[i] = rng.next() * 2 * math.pi;
        continue;
      }
      if (motion == Motion.drop) {
        depart[i] = tIn + g * 0.8 * rank;
        arrive[i] = depart[i] + 0.35 + 0.25 * rng.next();
        alt0[i] = 0.05 + 0.05 * rng.next();
      } else {
        var dep = tIn + g * 0.3 * (0.75 * rank + 0.25 * rng.next()).clamp(0.0, 1.0);
        var arr = tIn + g * (0.5 + 0.5 * (0.8 * rank + 0.2 * rng.next()).clamp(0.0, 1.0));
        arr = math.max(arr, dep + 0.15 * g * math.min(1.0, dist / 0.3) + 0.05);
        arr = math.min(arr, tIn + g);
        depart[i] = dep;
        arrive[i] = arr;
        alt0[i] = motion == Motion.flutter ? (0.02 + 0.03 * rng.next()) : 0;
      }
      phase0[i] = rng.next() * 2 * math.pi;
    }
    duration = tIn + g + p.holdEnd;
    // pose tables
    final hs = {for (final a in atlas.assets) a.heading.round() % 360};
    H = math.max(1, hs.length);
    hStep = 360.0 / H;
    final hasFlat = atlas.assets.any((a) => a.pose == 'flat');
    final wing = hasFlat ? _wing : _wing2;
    stand = Int32List(n * H);
    cycle = Int32List(n * 4 * H);
    final cache = <String, List<int>>{};
    for (var i = 0; i < n; i++) {
      final aid = scene.asset[i];
      final a = atlas.assets[aid];
      final key = '${a.elev.round()}|${a.body}|${i.isOdd}';
      final tab = cache.putIfAbsent(key, () {
        final out = List<int>.filled(5 * H, aid);
        if (motion == Motion.walk) {
          final standPose = i.isOdd ? 'stand_a' : 'stand_b';
          for (var k = 0; k < H; k++) {
            final hd = (hStep * k).round();
            out[k] = atlas.sibling(aid, standPose, hd) ?? -1;
            for (var gi = 0; gi < 4; gi++) {
              out[H + gi * H + k] = atlas.sibling(aid, _gait[gi], hd) ?? -1;
            }
          }
        } else if (motion == Motion.flutter) {
          for (var k = 0; k < H; k++) {
            final hd = (hStep * k).round();
            out[k] = atlas.sibling(aid, 'open', hd) ?? -1;
            for (var gi = 0; gi < 4; gi++) {
              out[H + gi * H + k] = atlas.sibling(aid, wing[gi], hd) ?? -1;
            }
          }
        }
        return out;
      });
      final ok = !tab.contains(-1);
      for (var k = 0; k < H; k++) {
        stand[i * H + k] = ok ? tab[k] : aid;
      }
      for (var k = 0; k < 4 * H; k++) {
        cycle[i * 4 * H + k] = ok ? tab[H + k] : aid;
      }
    }
  }

  /// Fill per-figure state at time t: feet position (canvas units), asset, altitude (canvas
  /// units, body lifted above its ground shadow) and shadow opacity factor.
  void state(double t, Float32List x, Float32List y, Int32List asset, Float32List alt, Float32List shadowF) {
    for (var i = 0; i < n; i++) {
      final dep = depart[i], arr = arrive[i];
      final u = ((t - dep) / math.max(arr - dep, 1e-6)).clamp(0.0, 1.0);
      if (u >= 1.0) {
        x[i] = scene.x[i];
        y[i] = scene.y[i];
        asset[i] = scene.asset[i];
        alt[i] = 0;
        shadowF[i] = 1;
        continue;
      }
      switch (motion) {
        case Motion.drop:
          // free fall, then a small bounce in the last 25 %
          double z;
          if (u < 0.75) {
            final v = u / 0.75;
            z = alt0[i] * (1 - v * v);
          } else {
            final v = (u - 0.75) / 0.25;
            z = alt0[i] * 0.12 * math.sin(math.pi * v);
          }
          x[i] = scene.x[i];
          y[i] = scene.y[i];
          asset[i] = scene.asset[i];
          alt[i] = t < dep ? -1 : z; // -1: not yet visible
          shadowF[i] = t < dep ? 0 : (1 - z / math.max(alt0[i], 1e-6)).clamp(0.0, 1.0);
        case Motion.walk:
        case Motion.flutter:
          final s = _easeOut(u);
          final a = 1 - s;
          final px = a * a * sx[i] + 2 * a * s * cx[i] + s * s * scene.x[i];
          final py = a * a * sy[i] + 2 * a * s * cy[i] + s * s * scene.y[i];
          x[i] = px;
          y[i] = py;
          var tx = 2 * a * (cx[i] - sx[i]) + 2 * s * (scene.x[i] - cx[i]);
          var ty = 2 * a * (cy[i] - sy[i]) + 2 * s * (scene.y[i] - cy[i]);
          if (tx * tx + ty * ty < 1e-18) {
            tx = scene.x[i] - sx[i];
            ty = scene.y[i] - sy[i];
          }
          final hd = (math.atan2(tx, ty / _sinElev) * 180 / math.pi) % 360.0;
          final hk = ((hd / hStep).round()) % H;
          if (u <= 0) {
            asset[i] = stand[i * H + hk];
            alt[i] = motion == Motion.flutter ? alt0[i] * 0.0 : 0;
            shadowF[i] = 1;
          } else {
            final ph = phase0[i] + 2 * math.pi * (motion == Motion.flutter ? 7.0 : p.cadence) * (t - dep);
            var gi = 0;
            var bd = 1e9;
            for (var k = 0; k < 4; k++) {
              var d = (ph - _gaitPhase[k] + math.pi) % (2 * math.pi) - math.pi;
              d = d.abs();
              if (d < bd) {
                bd = d;
                gi = k;
              }
            }
            asset[i] = cycle[i * 4 * H + gi * H + hk];
            if (motion == Motion.flutter) {
              // lift off, cruise, land: altitude follows a smooth arch
              final z = alt0[i] * math.sin(math.pi * u) * (1 + 0.15 * math.sin(ph * 0.5));
              alt[i] = z;
              shadowF[i] = (1 - 6 * z).clamp(0.25, 1.0);
            } else {
              alt[i] = 0;
              shadowF[i] = 1;
            }
          }
      }
    }
  }
}
