// Seeded variable-density placement (port of crowd_art/sampling/placement.py): density from the
// measured coverage lookup (or explicit densities), weighted sampling, partial Lloyd relaxation
// (blue-noise spacing, damped on important features), footprint thinning, size law, tone-matched
// palettes, asset pools per palette group, visual-mass anchor correction, fringe scatter layer.
import 'dart:math' as math;
import 'dart:typed_data';

import 'prof.dart';

import 'raster.dart';
import 'rng.dart';
import 'scene.dart';
import 'style.dart';
import 'target.dart';

class _Grid {
  final double cell;
  final int gw, gh;
  final Int32List head, next;
  _Grid(Float64List px, Float64List py, int n, this.cell, double w, double h)
    : gw = math.max(1, (w / cell).ceil() + 1),
      gh = math.max(1, (h / cell).ceil() + 1),
      head = Int32List(math.max(1, ((w / cell).ceil() + 1) * ((h / cell).ceil() + 1)))
        ..fillRange(0, math.max(1, ((w / cell).ceil() + 1) * ((h / cell).ceil() + 1)), -1),
      next = Int32List(math.max(1, n)) {
    for (var i = 0; i < n; i++) {
      final c = _cell(px[i], py[i]);
      next[i] = head[c];
      head[c] = i;
    }
  }
  int _cell(double x, double y) {
    final cx = (x / cell).floor().clamp(0, gw - 1), cy = (y / cell).floor().clamp(0, gh - 1);
    return cy * gw + cx;
  }
}

/// Weighted point sampling of a density raster (expected count per pixel).
(Float64List, Float64List, int) _samplePoints(Float64List p, int w, int h, Rng rng) {
  final n = w * h;
  final cdf = Float64List(n);
  var acc = 0.0;
  for (var i = 0; i < n; i++) {
    acc += p[i];
    cdf[i] = acc;
  }
  final N = acc > 0 ? rng.poisson(acc) : 0;
  final xs = Float64List(N), ys = Float64List(N);
  for (var k = 0; k < N; k++) {
    final u = rng.next() * acc;
    var lo = 0, hi = n - 1;
    while (lo < hi) {
      final m = (lo + hi) >> 1;
      if (cdf[m] <= u) {
        lo = m + 1;
      } else {
        hi = m;
      }
    }
    xs[k] = (lo % w) + rng.next();
    ys[k] = (lo ~/ w) + rng.next();
  }
  return (xs, ys, N);
}

/// Partial weighted-centroid (Lloyd) relaxation on the raster, step-capped at half the nearest
/// neighbour distance and damped by importance (thin features are not smeared).
void _lloyd(
  Float64List px,
  Float64List py,
  int N,
  Float64List weight,
  int w,
  int h,
  int iters,
  double step,
  Float64List damp,
) {
  if (N < 2) return;
  final sw = Float64List(N), cx = Float64List(N), cy = Float64List(N);
  final bestD = Float32List(w * h);
  final owner = Int32List(w * h);
  for (var it = 0; it < iters; it++) {
    // cell ~ 2x the typical spacing of the densest third of points
    final grid = _Grid(px, py, N, 4.0, w.toDouble(), h.toDouble());
    sw.fillRange(0, N, 0);
    cx.fillRange(0, N, 0);
    cy.fillRange(0, N, 0);
    // Voronoi ownership by splatting: each point claims the pixels within ~1.6 local spacings
    // that are closer to it than to any point seen so far (exact wherever cells are smaller
    // than the splat radius, i.e. everywhere the density is meaningful)
    bestD.fillRange(0, w * h, double.infinity);
    owner.fillRange(0, w * h, -1);
    for (var j = 0; j < N; j++) {
      final xi = px[j].floor().clamp(0, w - 1), yi = py[j].floor().clamp(0, h - 1);
      final dens = weight[yi * w + xi];
      final sp = (1.0 / math.sqrt(math.max(dens, 1e-4))).clamp(1.0, 14.0);
      final R = 1.6 * sp + 1;
      final x0 = math.max(0, (px[j] - R).floor()), x1 = math.min(w - 1, (px[j] + R).ceil());
      final y0 = math.max(0, (py[j] - R).floor()), y1 = math.min(h - 1, (py[j] + R).ceil());
      for (var y = y0; y <= y1; y++) {
        final dy = y + 0.5 - py[j];
        final row = y * w;
        for (var x = x0; x <= x1; x++) {
          final dx = x + 0.5 - px[j];
          final d = dx * dx + dy * dy;
          if (d < bestD[row + x]) {
            bestD[row + x] = d;
            owner[row + x] = j;
          }
        }
      }
    }
    for (var i = 0; i < w * h; i++) {
      final j = owner[i];
      final wt = weight[i];
      if (j < 0 || wt <= 0) continue;
      sw[j] += wt;
      cx[j] += wt * (i % w + 0.5);
      cy[j] += wt * (i ~/ w + 0.5);
    }
    // nearest-neighbour distance per point (cap)
    for (var i = 0; i < N; i++) {
      if (sw[i] <= 0) continue;
      var dx = cx[i] / sw[i] - px[i], dy = cy[i] / sw[i] - py[i];
      final nn = _nnDist(grid, px, py, i);
      final cap = 0.5 * nn;
      final L = math.sqrt(dx * dx + dy * dy);
      if (L > cap) {
        dx *= cap / math.max(L, 1e-9);
        dy *= cap / math.max(L, 1e-9);
      }
      px[i] += step * dx * damp[i];
      py[i] += step * dy * damp[i];
    }
  }
}

double _nnDist(_Grid g, Float64List px, Float64List py, int i) {
  final c0x = (px[i] / g.cell).floor(), c0y = (py[i] / g.cell).floor();
  var bd = double.infinity;
  for (var ring = 0; ring <= 8; ring++) {
    for (var dy = -ring; dy <= ring; dy++) {
      final cyy = c0y + dy;
      if (cyy < 0 || cyy >= g.gh) continue;
      for (var dx = -ring; dx <= ring; dx++) {
        if (dx.abs() != ring && dy.abs() != ring) continue;
        final cxx = c0x + dx;
        if (cxx < 0 || cxx >= g.gw) continue;
        var j = g.head[cyy * g.gw + cxx];
        while (j >= 0) {
          if (j != i) {
            final ddx = px[j] - px[i], ddy = py[j] - py[i];
            final d = ddx * ddx + ddy * ddy;
            if (d < bd) bd = d;
          }
          j = g.next[j];
        }
      }
    }
    if (bd < double.infinity && math.sqrt(bd) <= ring * g.cell) break;
  }
  return bd == double.infinity ? 0.0 : math.sqrt(bd);
}

/// Greedy footprint thinning in a random order: no two feet closer than minSep * h.
List<int> _thin(Float64List x, Float64List y, Float64List h, int n, double minSep, List<int> order) {
  if (n == 0) return const [];
  var maxR = 0.0;
  final rs = Float64List(n);
  for (var i = 0; i < n; i++) {
    rs[i] = minSep * h[i];
    maxR = math.max(maxR, rs[i]);
  }
  if (maxR <= 0) return List<int>.generate(n, (i) => i);
  // grid cell ~ the median radius (micro figures are tiny, tail figures large): each query scans
  // ceil(r / cell) rings, so dense areas stay cheap
  final sorted = Float64List.fromList(rs)..sort();
  final cell = math.max(sorted[n ~/ 2], maxR / 8);
  var minX = double.infinity, minY = double.infinity, maxX = -double.infinity, maxY = -double.infinity;
  for (var i = 0; i < n; i++) {
    minX = math.min(minX, x[i]);
    minY = math.min(minY, y[i]);
    maxX = math.max(maxX, x[i]);
    maxY = math.max(maxY, y[i]);
  }
  final gw = ((maxX - minX) / cell).floor() + 1, gh = ((maxY - minY) / cell).floor() + 1;
  final head = Int32List(gw * gh)..fillRange(0, gw * gh, -1);
  final nxt = Int32List(n);
  for (var i = 0; i < n; i++) {
    final c = ((y[i] - minY) / cell).floor() * gw + ((x[i] - minX) / cell).floor();
    nxt[i] = head[c];
    head[c] = i;
  }
  final alive = Uint8List(n)..fillRange(0, n, 1);
  for (final i in order) {
    if (alive[i] == 0) continue;
    final r = rs[i], r2 = r * r;
    final rings = (r / cell).ceil();
    final cx = ((x[i] - minX) / cell).floor(), cy = ((y[i] - minY) / cell).floor();
    for (var gy = math.max(0, cy - rings); gy <= math.min(gh - 1, cy + rings); gy++) {
      for (var gx = math.max(0, cx - rings); gx <= math.min(gw - 1, cx + rings); gx++) {
        var j = head[gy * gw + gx];
        while (j >= 0) {
          if (j != i && alive[j] != 0) {
            final dx = x[j] - x[i], dy = y[j] - y[i];
            if (dx * dx + dy * dy <= r2) alive[j] = 0;
          }
          j = nxt[j];
        }
      }
    }
  }
  return [for (var i = 0; i < n; i++) if (alive[i] != 0) i];
}

double _drawHeight(double lo, double hi, Rng rng, Map? law, {bool noTail = false}) {
  final u = rng.next();
  if (law == null) return lo + (hi - lo) * u;
  var h = lo * math.exp(math.log(math.max(hi, 1e-9) / math.max(lo, 1e-9)) * u);
  final tp = ((law['tail_p'] ?? 0.0) as num).toDouble();
  final v = rng.next(), ww = rng.next();
  if (tp > 0 && v < tp && !noTail) {
    final ts = dl(law['tail_scale'] ?? [1.4, 2.0]);
    h *= ts[0] + (ts[1] - ts[0]) * ww;
  }
  return h;
}

class _Pools {
  final Map<int, List<int>> byGroup = {};
  List<int>? detailPool;
  _Pools(AtlasMeta atlas, Style style) {
    final d = style.placement['detail'] as Map?;
    if (d != null && style.placement['group_assets'] != null) {
      final p = atlas.pool(d['prefix'] as String);
      if (p.isNotEmpty) detailPool = p;
    }
    final gmap = style.placement['group_assets'] as Map?;
    for (var g = 0; g < groupNames.length; g++) {
      if (gmap == null) {
        byGroup[g] = List<int>.generate(atlas.assets.length, (i) => i);
      } else {
        final prefix = (gmap[groupNames[g]] ?? gmap['*'] ?? '') as String;
        final pool = atlas.pool(prefix);
        byGroup[g] = pool.isEmpty ? List<int>.generate(atlas.assets.length, (i) => i) : pool;
      }
    }
  }
  int draw(int g, double u, {bool detail = false}) {
    final p = (detail && detailPool != null) ? detailPool! : byGroup[g]!;
    return p[math.min((u * p.length).floor(), p.length - 1)];
  }
}

Scene placeScene(Target t, Style style, AtlasMeta atlas, UserSettings user, {bool scatter = true}) {
  final P = style.placement;
  final w = t.w, h = t.h, A = math.max(w, h);
  final seed = user.seed;
  final rng = Rng(seed), prng = Rng(seed + 1);
  final pxArea = 1.0 / (A * A);
  // ---- density (expected figures per raster pixel)
  final p = Float64List(w * h);
  final dens = user.density;
  final tg = style.toneGamma;
  for (var i = 0; i < w * h; i++) {
    if (t.active[i] == 0 || t.group[i] == gNone) continue;
    var nu = t.nuFix[i];
    if (nu.isNaN) nu = style.lut.nuFor(groupNames[t.group[i]], math.pow(t.tRel[i], tg).toDouble());
    final hm = 0.5 * (t.hLo[i] + t.hHi[i]);
    if (hm <= 0) continue;
    p[i] = nu * dens / (hm * hm) * pxArea;
  }
  Prof.mark('pl.density');
  var (px, py, N) = _samplePoints(p, w, h, rng);
  Prof.mark('pl.sample');
  final iters = ((P['relax_iters'] ?? 3) as num).toInt();
  if (iters > 0 && N > 1) {
    final damp = Float64List(N);
    for (var k = 0; k < N; k++) {
      final xi = px[k].floor().clamp(0, w - 1), yi = py[k].floor().clamp(0, h - 1);
      damp[k] = 1.0 / math.max(1.0, t.W[yi * w + xi]);
    }
    _lloyd(px, py, N, p, w, h, iters, ((P['relax_step'] ?? 0.6) as num).toDouble(), damp);
  }
  Prof.mark('pl.lloyd');
  final law = P['size_law'] as Map?;
  final D = P['detail'] as Map?;
  final dGroups = D == null ? const <int>{} : {for (final g in (D['groups'] as List)) groupIndex(g as String)};
  final dW = D == null ? double.infinity : (D['W_above'] as num).toDouble();
  final dScale = D == null ? 1.0 : ((D['height_scale'] ?? 1.0) as num).toDouble();
  final kx = <double>[], ky = <double>[], kh = <double>[];
  final kg = <int>[];
  final kd = <bool>[];
  for (var k = 0; k < N; k++) {
    final xi = px[k].floor().clamp(0, w - 1), yi = py[k].floor().clamp(0, h - 1);
    final i = yi * w + xi;
    if (t.active[i] == 0 || t.group[i] == gNone) continue;
    kx.add(px[k] / A);
    ky.add(py[k] / A);
    final det = t.W[i] >= dW && dGroups.contains(t.group[i]);
    var hh = _drawHeight(t.hLo[i], t.hHi[i], rng, law, noTail: det);
    if (det) hh *= dScale;
    kh.add(hh);
    kg.add(t.group[i]);
    kd.add(det);
  }
  final nk = kx.length;
  final fx = Float64List.fromList(kx), fy = Float64List.fromList(ky), fh = Float64List.fromList(kh);
  Prof.mark('pl.heights');
  final keep = _thin(fx, fy, fh, nk, ((P['min_sep'] ?? 0.18) as num).toDouble(), rng.permutation(nk));
  Prof.mark('pl.thin');
  final groups = style.paletteGroups(t.accentRgb8);
  final pools = _Pools(atlas, style);
  final b = SceneBuilder(atlas);
  for (final k in keep) {
    final g = kg[k];
    final tone = t.tRel[(fy[k] * A).floor().clamp(0, h - 1) * w + (fx[k] * A).floor().clamp(0, w - 1)];
    final aid = pools.draw(g, prng.next(), detail: kd[k]);
    b.add(aid, fx[k], fy[k], fh[k], g, groups[groupNames[g]]!, prng, tone, rng.next(), style, false);
  }
  Prof.mark('pl.palettes_assets');
  if (scatter) _scatterLayer(t, style, atlas, Rng(seed + 2), Rng(seed + 3), groups, pools, b);
  Prof.mark('pl.scatter');
  return b.build(style);
}

void _scatterLayer(
  Target t,
  Style style,
  AtlasMeta atlas,
  Rng rng,
  Rng prng,
  Map<String, PaletteGroup> groups,
  _Pools pools,
  SceneBuilder b,
) {
  final S = style.scatter;
  final w = t.w, h = t.h, A = math.max(w, h);
  final (ex0, ex1) = style.extent;
  final sil = Uint8List(w * h);
  for (var i = 0; i < w * h; i++) {
    sil[i] = t.active[i] != 0 && t.disp[i] > 0.5 ? 1 : 0;
  }
  final dist = edt(sil, w, h);
  final near = (S['near_density'] as num).toDouble(), far = (S['far_density'] as num).toDouble();
  final decay = (S['decay'] as num).toDouble();
  final insideF = ((S['inside_fraction'] ?? 0.0) as num).toDouble();
  Uint8List? light;
  if (S['inside_min_T'] != null) {
    final r = math.max(1, (((S['inside_clear'] ?? 0.0) as num).toDouble() * A).round());
    final mf = minFilter(t.tRel, w, h, r);
    final thr = (S['inside_min_T'] as num).toDouble();
    light = Uint8List(w * h);
    for (var i = 0; i < w * h; i++) {
      light[i] = mf[i] >= thr ? 1 : 0;
    }
  }
  final nb = S['near_boost'] as Map?;
  final nbY0 = nb == null ? 0.0 : (nb['y0'] as num).toDouble(), nbY1 = nb == null ? 1.0 : (nb['y1'] as num).toDouble();
  final nbGain = nb == null ? 0.0 : (nb['gain'] as num).toDouble();
  final nbDecay = nb == null ? decay : ((nb['decay'] ?? decay) as num).toDouble();
  final pxArea = 1.0 / (A * A);
  final lam = Float64List(w * h);
  for (var i = 0; i < w * h; i++) {
    double rho;
    if (sil[i] != 0) {
      rho = near * insideF;
      if (light != null && light[i] == 0) rho = 0;
    } else {
      rho = near * math.exp(-(dist[i] / A) / decay) + far;
      if (nb != null) {
        // v8.5: the bust breaks up into more walkers around it
        final yy = ((i ~/ w) + 0.5) / A;
        var tt = ((yy - nbY0) / math.max(nbY1 - nbY0, 1e-6)).clamp(0.0, 1.0);
        tt = tt * tt * (3 - 2 * tt);
        rho += nbGain * near * math.exp(-(dist[i] / A) / nbDecay) * tt;
      }
    }
    if (t.blocked != null && t.blocked![i] != 0) rho = 0;
    lam[i] = rho * pxArea;
  }
  final (px, py, N) = _samplePoints(lam, w, h, rng);
  final hs = dl(S['heights']);
  final x = Float64List(N), y = Float64List(N), hh = Float64List(N);
  for (var k = 0; k < N; k++) {
    x[k] = px[k] / A;
    y[k] = py[k] / A;
    hh[k] = hs[0] + (hs[1] - hs[0]) * rng.next();
  }
  final keep = _thin(x, y, hh, N, ((S['min_sep'] ?? 1.2) as num).toDouble(), rng.permutation(N));
  for (final k in keep) {
    if (!(x[k] > 0.01 && x[k] < ex0 - 0.01 && y[k] > 0.015 && y[k] < ex1 - 0.01)) continue;
    final aid = pools.draw(gFringe, prng.next());
    b.add(aid, x[k], y[k], hh[k], gFringe, groups['fringe']!, prng, null, rng.next(), style, true);
  }
}
