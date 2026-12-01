// Aerial-crowd engine (Craig Alan Populus manner): Dart port of crowd_art/sampling/aerial.py (v5) and
// crowd_art/sampling/aerial_effects.py. The portrait is DRAWN by a sparse crowd seen from above:
//   drawing map D (0 = bare ground, 1 = packed crowd) from the face's own landmarks (lids, irises, brows,
//   nose, lips, beard, jaw, ears, marks), the hair and clothing tone, and the silhouette;
//   feature lines laid as files of walkers (chains); irises and nostrils as small clusters;
//   variable-radius blue-noise darts for the rest; headings along the strokes; Craig Alan effects
//   (breaking away, trail in / out, open lit side, bottom drift); strays on the open ground.
// Deterministic for a seed. The result is an ordinary Scene, drawn by the same GPU renderer.
import 'dart:math' as math;
import 'dart:typed_data';

import 'aerial_geom.dart';
import 'analysis.dart';
import 'landmarks.dart' as lmk;
import 'prof.dart';
import 'raster.dart';
import 'rng.dart';
import 'scene.dart';
import 'style.dart';
import 'target.dart';

class AerialResult {
  final Scene scene;
  final List<Map<String, dynamic>> effects;
  final int nChain;
  AerialResult(this.scene, this.effects, this.nChain);
}

double _ss(double e0, double e1, double x) {
  final t = ((x - e0) / (e1 - e0)).clamp(0.0, 1.0);
  return t * t * (3 - 2 * t);
}

/// Percentile from at most ~160k samples (stride over the masked values): the normalisations only need
/// a robust range, and sorting a million values per call is too slow on a phone.
double _pct50(Float32List v, [Uint8List? mask]) => _pct(v, 50, mask);

double _pct(Float32List v, double q, [Uint8List? mask]) {
  var m = 0;
  for (var i = 0; i < v.length; i++) {
    if (mask == null || mask[i] != 0) m++;
  }
  if (m == 0) return double.nan;
  final stride = math.max(1, m ~/ 160000);
  final vals = Float32List((m + stride - 1) ~/ stride);
  var k = 0, c = 0;
  for (var i = 0; i < v.length; i++) {
    if (mask == null || mask[i] != 0) {
      if (c % stride == 0 && k < vals.length) vals[k++] = v[i];
      c++;
    }
  }
  final a = Float32List.sublistView(vals, 0, k)..sort();
  final pos = (k - 1) * q / 100.0;
  final lo = pos.floor(), hi = pos.ceil();
  return a[lo] + (a[hi] - a[lo]) * (pos - lo);
}

Float32List _norm01(Float32List x, Uint8List? m, double lo, double hi) {
  final mm = m != null && any(m) ? m : null;
  final a = _pct(x, lo, mm), b = _pct(x, hi, mm);
  final out = Float32List(x.length);
  final d = math.max(b - a, 1e-6);
  for (var i = 0; i < x.length; i++) {
    out[i] = ((x[i] - a) / d).clamp(0.0, 1.0);
  }
  return out;
}

class _Chain {
  final String kind;
  final Pts p;
  final Float64List w;
  final double step, scale;
  final int rows;
  final double? minW, lie;
  final bool exact;
  _Chain(this.kind, this.p, this.w, this.step, this.rows, this.scale, this.minW, this.lie, {this.exact = false});
  _Chain withW(Float64List nw) => _Chain(kind, p, nw, step, rows, scale, minW, lie, exact: exact);
}

Float64List _full(int n, double v) => Float64List(n)..fillRange(0, n, v);

class _P {
  final Map m;
  _P(this.m);
  double d(String k, double def) => (m[k] as num?)?.toDouble() ?? def;
  bool b(String k, bool def) => (m[k] as bool?) ?? def;
}

// ------------------------------------------------------------------ the engine ----

class _Aerial {
  final Fields f;
  final Style st;
  final _P P;
  final UserSettings user;
  late final int w = f.w, h = f.h, n = f.w * f.h, A = math.max(f.w, f.h);
  late final Geo g = Geo(w, h);
  late final double iod = f.iodCanvas * A;
  late final double hPx = P.d('height', 0.0145) * user.size * A;
  late final Float32List L, Y, faceA, faceB, rgbS; // rgbS: sRGB 0..1, 3 channels
  late final Uint8List subj, face, hair0, clothing;
  final Map<String, Float32List> dbg = {};

  _Aerial(this.f, this.st, this.user) : P = _P((st.placement['aerial'] as Map?) ?? const {}) {
    Y = f.Y;
    L = Float32List(n);
    for (var i = 0; i < n; i++) {
      L[i] = math.pow(math.max(Y[i], 1e-5), 1 / 3).toDouble();
    }
    subj = f.subject;
    face = f.face;
    hair0 = f.hair;
    clothing = f.clothing;
    rgbS = Float32List(n * 3);
    for (var i = 0; i < n * 3; i++) {
      rgbS[i] = f.rgb8[i] / 255.0;
    }
    faceA = Float32List(n);
    faceB = Float32List(n);
    if (f.mode == 'portrait') {
      final elx = f.eyeLx * A, ely = f.eyeLy * A, erx = f.eyeRx * A, ery = f.eyeRy * A;
      final d2 = math.sqrt((erx - elx) * (erx - elx) + (ery - ely) * (ery - ely));
      final ux = (erx - elx) / d2, uy = (ery - ely) / d2;
      var nx = -uy, ny = ux;
      if (ny < 0) {
        nx = -nx;
        ny = -ny;
      }
      final mx = (elx + erx) / 2, my = (ely + ery) / 2;
      for (var y = 0; y < h; y++) {
        for (var x = 0; x < w; x++) {
          final i = y * w + x;
          faceA[i] = ((x - mx) * ux + (y - my) * uy) / iod;
          faceB[i] = ((x - mx) * nx + (y - my) * ny) / iod;
        }
      }
    }
  }

  Float32List blur(Float32List x, double s) => s > 0.05 ? gaussianBlur(x, w, h, s) : Float32List.fromList(x);
  /// Gaussian derivative as central differences of the (fast) Gaussian blur.
  Float32List deriv(Float32List x, double s, int oy, int ox) => diff(blur(x, s), oy, ox);

  /// (d/dx, d/dy) of the Gaussian-blurred field, sharing one blur.
  (Float32List, Float32List) grads(Float32List x, double s) {
    final b = blur(x, s);
    return (diff(b, 0, 1), diff(b, 1, 0));
  }

  Float32List diff(Float32List g1, int oy, int ox) {
    var g0 = g1;
    for (var k = 0; k < ox; k++) {
      final o = Float32List(n);
      for (var y = 0; y < h; y++) {
        final r = y * w;
        for (var xx = 0; xx < w; xx++) {
          final a = g0[r + (xx > 0 ? xx - 1 : 0)], b = g0[r + (xx < w - 1 ? xx + 1 : w - 1)];
          o[r + xx] = 0.5 * (b - a);
        }
      }
      g0 = o;
    }
    for (var k = 0; k < oy; k++) {
      final o = Float32List(n);
      for (var y = 0; y < h; y++) {
        final ra = (y > 0 ? y - 1 : 0) * w, rb = (y < h - 1 ? y + 1 : h - 1) * w;
        for (var xx = 0; xx < w; xx++) {
          o[y * w + xx] = 0.5 * (g0[rb + xx] - g0[ra + xx]);
        }
      }
      g0 = o;
    }
    return g0;
  }
  double samp1(Float32List img, double x, double y) =>
      img[y.round().clamp(0, h - 1) * w + x.round().clamp(0, w - 1)];
  Float64List samp(Float32List img, Pts p) {
    final o = Float64List(p.length);
    for (var i = 0; i < p.length; i++) {
      o[i] = samp1(img, p.x[i], p.y[i]);
    }
    return o;
  }

  Float32List darkRidges(Float32List logY, double sigma) {
    final b = blur(logY, sigma);
    final lxx = diff(b, 0, 2), lyy = diff(b, 2, 0), lxy = diff(b, 1, 1);
    final out = Float32List(n);
    for (var i = 0; i < n; i++) {
      final a = lxx[i], b = lyy[i], c = lxy[i];
      final lam = 0.5 * (a + b + math.sqrt((a - b) * (a - b) + 4 * c * c));
      out[i] = math.max(lam, 0) * sigma * sigma;
    }
    return out;
  }

  // ---------------------------------------------------------------- skin measures ----
  late Float32List lf, rel, relBig, texR;
  late Uint8List cheek;

  void skinMeasures() {
    lf = _norm01(L, face, 2, 99.5);
    final q = _pct(lf, P.d('skin_ref_pct', 40), face);
    final wgt = Float32List(n), lw = Float32List(n);
    for (var i = 0; i < n; i++) {
      wgt[i] = face[i] != 0 ? 1.0 / (1.0 + math.exp(-(lf[i] - q) / 0.04)) : 0.0;
      lw[i] = lf[i] * wgt[i];
    }
    final s = P.d('skin_ref_sigma_iod', 0.18) * iod;
    final num = blur(lw, s), den = blur(wgt, s);
    relBig = Float32List(n);
    for (var i = 0; i < n; i++) {
      relBig[i] = (num[i] / math.max(den[i], 1e-4) - lf[i]).clamp(0.0, 1.0);
    }
    final kd = math.max(3, (P.d('mark_close_iod', 0.25) * iod).round() | 1);
    final c = blur(g.greyClose(lf, kd ~/ 2), 0.03 * iod);
    rel = Float32List(n);
    for (var i = 0; i < n; i++) {
      rel[i] = (c[i] - lf[i]).clamp(0.0, 1.0);
    }
    final lb = blur(lf, math.max(0.6, 0.02 * iod));
    final hp2 = Float32List(n);
    for (var i = 0; i < n; i++) {
      final v = lf[i] - lb[i];
      hp2[i] = v * v;
    }
    final tex = blur(hp2, 0.05 * iod);
    for (var i = 0; i < n; i++) {
      tex[i] = math.sqrt(tex[i]);
    }
    cheek = Uint8List(n);
    for (var i = 0; i < n; i++) {
      final a = faceA[i].abs(), b = faceB[i];
      cheek[i] = face[i] != 0 && a > 0.3 && a < 0.8 && b > 0.3 && b < 0.65 && rel[i] < 0.1 ? 1 : 0;
    }
    final tRef = count(cheek) > 50 ? _pct50(tex, cheek) : _pct50(tex, face);
    texR = Float32List(n);
    for (var i = 0; i < n; i++) {
      texR[i] = tex[i] / math.max(tRef, 1e-4);
    }
  }

  // ------------------------------------------------------------- face from landmarks ----
  late Float32List eyez;
  Float32List? lips;

  /// Port of aerial._face_drawing_lm. Returns (D_face, zone, keep, domain, chains).
  (Float32List, Float32List, Float32List, Float32List, List<_Chain>) faceDrawing(Float32List rid, Float32List lmc) {
    skinMeasures();
    Prof.mark('ae.skin');
    Pts gp(List<int> idx) => Pts.idx(lmc, idx);
    (double, double) pt(int i) => (lmc[i * 2], lmc[i * 2 + 1]);
    final wl = P.d('lm_line_h', 0.42) * hPx;
    final D = Float32List(n), zone = Float32List(n), keep = Float32List(n), protect = Float32List(n);
    void mx(Float32List a, [double k = 1.0]) {
      for (var i = 0; i < n; i++) {
        final v = a[i] * k;
        if (v > D[i]) D[i] = v;
      }
    }

    void maxInto(Float32List dst, Float32List a, [double k = 1.0]) {
      for (var i = 0; i < n; i++) {
        final v = a[i] * k;
        if (v > dst[i]) dst[i] = v;
      }
    }

    final oval = g.fillPoly(gp(lmk.faceOval));
    final chains = <_Chain>[];
    // marks on the bare skin
    {
      final sk = P.d('skin_weight', 0.7), skr = P.d('skin_ridge_weight', 0.4);
      final lo = P.d('skin_rel_lo', 0.30), hi = P.d('skin_rel_hi', 0.55), rlo = P.d('skin_ridge_lo', 0.8);
      for (var i = 0; i < n; i++) {
        if (face[i] == 0) continue;
        D[i] = math.max(_ss(lo, hi, rel[i]) * sk, _ss(rlo, 1.0, rid[i]) * skr);
      }
    }
    // eyes
    var sunAny = false;
    final lidLines = <Float32List>[];
    eyez = Float32List(n);
    final relB = blur(rel, 0.03 * iod), relBigB = blur(relBig, 0.03 * iod);
    final es = P.d('eye_scale', 1.0);
    for (final (up, lo, iris) in [(lmk.eyeLUp, lmk.eyeLLo, lmk.irisL), (lmk.eyeRUp, lmk.eyeRLo, lmk.irisR)]) {
      final U = smoothPts(gp(up)), Lo = smoothPts(gp(lo));
      final opening = g.fillPoly(U.concat(Lo.reversed()));
      final (cx, cy) = pt(iris[0]);
      var rIris = 0.0;
      for (var k = 1; k < 5; k++) {
        final (x, y) = pt(iris[k]);
        rIris += math.sqrt((x - cx) * (x - cx) + (y - cy) * (y - cy)) / 4;
      }
      final (ux4, uy4) = pt(up[4]);
      final (lx4, ly4) = pt(lo[4]);
      final openH = math.sqrt((ux4 - lx4) * (ux4 - lx4) + (uy4 - ly4) * (uy4 - ly4));
      final around = g.grow(opening, (0.14 * iod).toInt());
      var arS = 0.0, arR = 0.0, opS = 0.0, opL = 0.0;
      for (var i = 0; i < n; i++) {
        final a = around[i] * face[i];
        arS += a;
        arR += relBig[i] * a;
        if (opening[i] > 0.5) {
          opS += 1;
          opL += lf[i];
        }
      }
      final sun = arS > 20 && arR / arS > P.d('sunglass_rel', 0.42) && (opS > 0 ? opL / opS : 1) < P.d('sunglass_L', 0.22);
      maxInto(zone, g.grow(opening, (0.12 * iod).toInt()));
      maxInto(eyez, g.grow(opening, math.max(1, (0.3 * hPx).toInt())));
      if (sun) {
        sunAny = true;
        final lens0 = g.grow(opening, (0.3 * iod).toInt());
        final lb = Uint8List(n);
        for (var i = 0; i < n; i++) {
          lb[i] = lens0[i] > 0.5 && relBig[i] > 0.25 && subj[i] != 0 ? 1 : 0;
        }
        final lc = closing(lb, w, h, 3);
        final lens = Float32List(n);
        for (var i = 0; i < n; i++) {
          lens[i] = lc[i] * 0.85;
        }
        mx(lens);
        mx(g.polyline(U, wl));
        continue;
      }
      final lidU = g.polyline(U, wl);
      lidLines.add(g.polyline(U, 1.0));
      maxInto(protect, lidU);
      // upper lid as a file of small walkers a little past the outer corner; lower lid sparse
      final d0x = U.x[0] - U.x[math.min(3, U.length - 1)], d0y = U.y[0] - U.y[math.min(3, U.length - 1)];
      final dl0 = math.max(math.sqrt(d0x * d0x + d0y * d0y), 1e-6);
      final wing = P.d('lid_wing_iod', 0.05) * iod;
      final uw = Pts.of([U.x[0] + d0x / dl0 * wing, ...U.x], [U.y[0] + d0y / dl0 * wing, ...U.y]);
      var dark = 0.0;
      final du = samp(relBigB, U);
      for (final v in du) {
        dark += v / du.length;
      }
      final rows = dark > P.d('lid_two_rows_rel', 0.22) && openH > 0.9 * hPx ? 2 : 1;
      chains.add(_Chain('lid', uw, _full(uw.length, P.d('lid_upper', 1.0)), P.d('lid_step_h', 0.34), rows, es, null,
          P.d('line_lie_share', 0.22)));
      final wlo = samp(relB, Lo);
      final loIn = Lo.sub(1, Lo.length - 1);
      final ww = Float64List(loIn.length);
      for (var i = 0; i < ww.length; i++) {
        ww[i] = _ss(0.04, 0.22, wlo[i + 1]) * P.d('lid_lower', 0.35);
      }
      chains.add(_Chain('lid_lower', loIn, ww, P.d('lid_lower_step_h', 0.55), 1, es, P.d('lid_lower_min_w', 0.12), 0.2));
      // iris cluster (a narrow or smiling eye still gets its small clump under the lid)
      final ist = P.d('iris_step_h', 0.3) * hPx * es;
      chains.add(_hexCluster('iris', cx, cy, rIris * P.d('iris_scale', 0.95), ist, g.grow(opening, math.max(1, (0.1 * hPx).toInt())),
          es, openH > 0.25 * hPx ? 2 : 1, null));
      if (openH > P.d('eye_open_min_h', 0.35) * hPx) {
        final ir = g.disc(cx, cy, rIris * P.d('iris_scale', 0.95));
        final og = g.grow(opening, math.max(1, (0.08 * hPx).toInt()));
        final irisM = Float32List(n);
        for (var i = 0; i < n; i++) {
          irisM[i] = ir[i] * og[i];
        }
        maxInto(protect, irisM);
        final sh = g.shrink(opening, math.max(1, (P.d('sclera_margin_h', 0.22) * hPx).toInt()));
        final ig = g.grow(irisM, math.max(1, (P.d('iris_margin_h', 0.18) * hPx).toInt()));
        for (var i = 0; i < n; i++) {
          final v = sh[i] * (1 - ig[i]);
          if (v > keep[i]) keep[i] = v;
        }
      }
      // crease above the eye only (under-eye shadows and bags are not drawn)
      final band0 = g.grow(opening, (0.22 * iod).toInt());
      final (ax, ay) = pt(up[up.length - 1]);
      final (bx, by) = pt(up[0]);
      var nex = -(ay - by), ney = ax - bx;
      final nl = math.max(math.sqrt(nex * nex + ney * ney), 1e-6);
      nex /= nl;
      ney /= nl;
      if (ney < 0) {
        nex = -nex;
        ney = -ney;
      }
      final eb = P.d('eye_band', 0.8), elo = P.d('eye_band_lo', 0.14), ehi = P.d('eye_band_hi', 0.36);
      final ring0 = g.grow(opening, (0.45 * iod).toInt());
      for (var y = 0; y < h; y++) {
        for (var x = 0; x < w; x++) {
          final i = y * w + x;
          if (ring0[i] <= 0) continue;
          final inv = 1 - opening[i];
          if (band0[i] > 0 && face[i] != 0 && ((x - cx) * nex + (y - cy) * ney) < -0.2 * openH) {
            final v = band0[i] * inv * _ss(elo, ehi, rel[i]) * eb;
            if (v > D[i]) D[i] = v;
          }
          final v2 = ring0[i] * inv * _ss(0.2, 0.42, rel[i]) * 0.85; // glasses frames
          if (v2 > D[i]) D[i] = v2;
        }
      }
    }
    Prof.mark('ae.eyes');
    // brows
    for (final (up, lo) in [(lmk.browLUp, lmk.browLLo), (lmk.browRUp, lmk.browRLo)]) {
      final m = g.grow(g.fillPoly(smoothPts(gp(up)).concat(smoothPts(gp(lo)).reversed())), (0.1 * hPx).toInt());
      var s = 0.0, sr = 0.0;
      for (var i = 0; i < n; i++) {
        s += m[i];
        sr += relBig[i] * m[i];
      }
      final dark = sr / math.max(s, 1);
      final bm = P.d('brow_min', 0.3);
      final dens = bm + (1 - bm) * _ss(0.03, 0.25, dark);
      for (var i = 0; i < n; i++) {
        final v = m[i] * dens * (0.45 + 0.55 * _ss(0.02, 0.2, relBig[i]));
        if (v > D[i]) D[i] = v;
      }
      maxInto(zone, m);
    }
    // open lid band above the upper lids (brow and eye never merge)
    if (P.d('brow_gap', 0) > 0 && !sunAny && lidLines.length == 2) {
      final sets = [(lmk.browLLo, lmk.eyeLUp, lmk.browLUp), (lmk.browRLo, lmk.eyeRUp, lmk.browRUp)];
      for (var e = 0; e < 2; e++) {
        final (bl, eu, bu) = sets[e];
        final lidArea = g.fillPoly(smoothPts(gp(bl)).concat(smoothPts(gp(eu)).reversed()));
        final browA = g.fillPoly(smoothPts(gp(bu)).concat(smoothPts(gp(bl)).reversed()));
        final g1 = g.grow(lidLines[e], (P.d('brow_gap_h', 0.8) * hPx).toInt());
        final g2 = g.grow(lidLines[e], math.max(1, (0.24 * hPx).toInt()));
        final lidS = g.shrink(lidArea, math.max(1, (0.3 * hPx).toInt()));
        final bg = P.d('brow_gap', 1.0);
        for (var i = 0; i < n; i++) {
          final above = math.max(lidArea[i], browA[i]);
          final band = (g1[i] - g2[i]) * above;
          final v = math.max(band, lidS[i]) * (1 - _ss(0.45, 0.7, rel[i])) * bg;
          if (v > keep[i]) keep[i] = v;
        }
      }
    }
    Prof.mark('ae.brows_gap');
    // nose
    double sideL(List<int> idx, double out) {
      final p = gp(idx);
      var nx = p.y[p.length - 1] - p.y[0], ny = -(p.x[p.length - 1] - p.x[0]);
      final l = math.max(math.sqrt(nx * nx + ny * ny), 1e-6);
      nx = nx / l * out;
      ny = ny / l * out;
      var s = 0.0, c = 0;
      for (var k = p.length ~/ 2; k < p.length; k++) {
        s += samp1(lf, p.x[k] + nx * 0.15 * iod, p.y[k] + ny * 0.15 * iod);
        c++;
      }
      return s / c;
    }
    final (tipX, _) = pt(lmk.noseTip);
    final lL = sideL(lmk.noseSideL, pt(lmk.noseSideL.last).$1 < tipX ? -1 : 1);
    final lR = sideL(lmk.noseSideR, pt(lmk.noseSideR.last).$1 > tipX ? 1 : -1);
    final diff = lR - lL;
    final wb = P.d('nose_side_base', 0.5), wr = P.d('nose_side_range', 0.3);
    final wsL = wb + (diff * 4).clamp(-0.25, wr), wsR = wb + (-diff * 4).clamp(-0.25, wr);
    final nss = P.d('nose_side_start', 5).toInt();
    for (final (idx, ws) in [(lmk.noseSideL, wsL), (lmk.noseSideR, wsR)]) {
      final p = smoothPts(gp(idx.sublist(nss)));
      final sv = samp(relB, p);
      final wv = Float64List(p.length);
      for (var i = 0; i < p.length; i++) {
        wv[i] = (ws * P.d('nose_side', 1.0) * (0.55 + 0.45 * _ss(0.02, 0.18, sv[i]))).clamp(0.0, 1.0);
      }
      chains.add(_Chain('nose_side', p, wv, P.d('nose_step_h', 0.4), 1, 1.0, null, null));
    }
    final base = smoothPts(gp(lmk.noseBase));
    {
      final sv = samp(relB, base);
      final wv = Float64List(base.length);
      for (var i = 0; i < base.length; i++) {
        wv[i] = (0.45 + 0.55 * _ss(0.03, 0.2, sv[i])).clamp(0.0, 1.0);
      }
      chains.add(_Chain('nose_base', base, wv, P.d('nose_step_h', 0.4), 1, 1.0, null, null));
    }
    final (subX, subY) = pt(lmk.subnasale);
    final (tipX2, tipY2) = pt(lmk.noseTip);
    for (final al in [lmk.alaL, lmk.alaR]) {
      final (ax, ay) = pt(al);
      final cxn = 0.5 * (ax + subX) + 0.15 * (tipX2 - subX), cyn = 0.5 * (ay + subY) + 0.15 * (tipY2 - subY);
      final rN = 0.32 * math.sqrt((ax - subX) * (ax - subX) + (ay - subY) * (ay - subY));
      final nm = g.disc(cxn, cyn, rN);
      var s = 0.0, c = 0;
      for (var i = 0; i < n; i++) {
        if (nm[i] > 0.5) {
          s += rel[i];
          c++;
        }
      }
      final dk = c > 0 ? s / c : 0.0;
      if (dk > P.d('nostril_min_rel', 0.04)) {
        final nMax = (P.d('nostril_max', 2) + 2 * _ss(0.08, 0.3, dk)).round();
        chains.add(_hexCluster('nostril', cxn, cyn, rN * P.d('nostril_scale', 0.7), P.d('nostril_step_h', 0.36) * hPx, null, 1.0, 1,
            nMax));
      }
    }
    final nsl = gp(lmk.noseSideL), nsr = gp(lmk.noseSideR), nb = gp(lmk.noseBase);
    final nosePoly = nsl.sub(2).concat(nb.reversed().sub(1, nb.length - 1)).concat(nsr.sub(2).reversed());
    final noseFill = g.fillPoly(nosePoly);
    maxInto(zone, g.grow(noseFill, (0.1 * hPx).toInt()));
    Prof.mark('ae.nose');
    // mouth
    final uo = smoothPts(gp(lmk.lipUpOut)), lo_ = smoothPts(gp(lmk.lipLoOut));
    final ui = smoothPts(gp(lmk.lipUpIn)), li = smoothPts(gp(lmk.lipLoIn));
    final (m61x, m61y) = pt(61);
    final (m291x, m291y) = pt(291);
    final (m13x, m13y) = pt(13);
    final (m14x, m14y) = pt(14);
    final mw = math.sqrt(math.pow(m61x - m291x, 2) + math.pow(m61y - m291y, 2));
    final gap = math.sqrt(math.pow(m13x - m14x, 2) + math.pow(m13y - m14y, 2));
    final lipsM = g.fillPoly(uo.concat(lo_.reversed()));
    lips = lipsM;
    final upLip = g.fillPoly(uo.concat(ui.reversed())), loLip = g.fillPoly(li.concat(lo_.reversed()));
    final isOpen = gap > P.d('mouth_open_ratio', 0.12) * mw;
    chains.add(_Chain('lip_line', ui, _full(ui.length, P.d('lip_line', 1.0)), P.d('lip_step_h', 0.34), 1, 1.0, null,
        P.d('line_lie_share', 0.22)));
    if (isOpen) {
      chains.add(_Chain('lip_line', li, _full(li.length, 0.85), P.d('lip_step_h', 0.34), 1, 1.0, null, P.d('line_lie_share', 0.22)));
      final inner = g.fillPoly(ui.concat(li.reversed()));
      if (inner.any((v) => v > 0.5)) {
        // teeth are the light part of the opening (kept open), gums and cavity the dark part (drawn)
        final skinQ = count(cheek) > 50 ? _pct(lf, 50, cheek) : 0.5;
        final tl = blur(lf, 0.02 * iod);
        final thr = math.min(skinQ + P.d('teeth_over_skin', 0.0), P.d('teeth_L', 0.5));
        final teeth0 = Uint8List(n);
        for (var i = 0; i < n; i++) {
          teeth0[i] = inner[i] > 0.5 && tl[i] > thr ? 1 : 0;
        }
        final teethB = closing(teeth0, w, h, 2);
        final teeth = Float32List(n);
        for (var i = 0; i < n; i++) {
          teeth[i] = teethB[i].toDouble();
        }
        final tg = g.grow(teeth, math.max(1, (0.1 * hPx).toInt()));
        final tg2 = g.grow(teeth, math.max(1, (0.25 * hPx).toInt()));
        for (var i = 0; i < n; i++) {
          final kv = tg[i] * inner[i];
          if (kv > keep[i]) keep[i] = kv;
          final v = inner[i] * (1 - tg2[i]) * 0.8 * _ss(0.1, 0.3, relBig[i]);
          if (v > D[i]) D[i] = v;
        }
      }
    }
    for (final c in [(m61x, m61y), (m291x, m291y)]) {
      mx(g.disc(c.$1, c.$2, 0.35 * hPx), P.d('mouth_corner', 0.7));
    }
    for (final (m, wg) in [(upLip, P.d('upper_lip', 0.7)), (loLip, P.d('lower_lip', 0.35))]) {
      var s = 0.0, sr = 0.0;
      for (var i = 0; i < n; i++) {
        s += m[i];
        sr += relBig[i] * m[i];
      }
      final dark = sr / math.max(s, 1);
      final k = wg * _ss(0.04, 0.25, dark);
      if (k <= 0) continue;
      for (var i = 0; i < n; i++) {
        final v = m[i] * k * (0.5 + 0.5 * _ss(0.02, 0.2, relBig[i]));
        if (v > D[i]) D[i] = v;
      }
    }
    {
      final sh = lo_.sub(2, lo_.length - 2).shift(0, 0.22 * hPx);
      final sv = samp(relB, sh);
      final wv = Float64List(sh.length);
      for (var i = 0; i < sh.length; i++) {
        wv[i] = (P.d('lip_shadow', 0.45) * (0.4 + 0.6 * _ss(0.03, 0.2, sv[i]))).clamp(0.0, 1.0);
      }
      chains.add(_Chain('lip_lower', sh, wv, P.d('lip_lower_step_h', 0.45), 1, 1.0, P.d('lip_lower_min_w', 0.2), null));
    }
    maxInto(zone, g.grow(lipsM, (0.12 * hPx).toInt()));
    Prof.mark('ae.mouth');
    // beard / moustache / goatee / stubble (hair grain + darker or greyer than the skin)
    {
      final bSub = samp1(faceB, subX, subY);
      final ovalG = g.grow(oval, (0.35 * iod).toInt());
      final lipG = g.grow(lipsM, (P.d('beard_lip_gap_h', 0.35) * hPx).toInt());
      final region = Uint8List(n);
      for (var i = 0; i < n; i++) {
        region[i] = faceB[i] > bSub + 0.03 && ovalG[i] > 0.5 && subj[i] != 0 && lipG[i] <= 0.5 ? 1 : 0;
      }
      for (final al in [lmk.alaL, lmk.alaR]) {
        final (ax, ay) = pt(al);
        final dsk = g.disc(0.5 * (ax + subX), 0.5 * (ay + subY), 0.4 * math.sqrt(math.pow(ax - subX, 2) + math.pow(ay - subY, 2)));
        for (var i = 0; i < n; i++) {
          if (dsk[i] > 0.5) region[i] = 0;
        }
      }
      // skin reference colour (cheeks) in OpenCV 8-bit Lab
      final labL = Float32List(n), labA = Float32List(n), labB = Float32List(n);
      for (var i = 0; i < n; i++) {
        final (l0, a0, b0) = lab8(f.rgb8[i * 3], f.rgb8[i * 3 + 1], f.rgb8[i * 3 + 2]);
        labL[i] = l0;
        labA[i] = a0;
        labB[i] = b0;
      }
      final refM = count(cheek) > 50 ? cheek : face;
      final r0 = _pct50(labL, refM), r1 = _pct50(labA, refM), r2 = _pct50(labB, refM);
      final dE = Float32List(n), cdrop0 = Float32List(n);
      final refC = math.sqrt((r1 - 128) * (r1 - 128) + (r2 - 128) * (r2 - 128));
      for (var i = 0; i < n; i++) {
        final d0 = 0.6 * (labL[i] - r0), d1 = labA[i] - r1, d2 = labB[i] - r2;
        dE[i] = math.sqrt(d0 * d0 + d1 * d1 + d2 * d2);
        cdrop0[i] = refC - math.sqrt((labA[i] - 128) * (labA[i] - 128) + (labB[i] - 128) * (labB[i] - 128));
      }
      final dEb = blur(dE, 0.03 * iod), cdrop = blur(cdrop0, 0.03 * iod);
      final bt = P.d('beard_tex', 1.6);
      final hairPx = Float32List(n);
      for (var i = 0; i < n; i++) {
        hairPx[i] = region[i] != 0 &&
                texR[i] > bt &&
                (cdrop[i] > P.d('beard_chroma_drop', 7.0) || relBig[i] > P.d('beard_rel', 0.16))
            ? 1
            : 0;
      }
      final bfrac = blur(hairPx, 0.07 * iod);
      final thickS = blur(texR, 0.1 * iod), strS = blur(dEb, 0.08 * iod);
      final bd = P.d('beard_density', 0.55);
      for (var i = 0; i < n; i++) {
        if (region[i] == 0) continue;
        final beard = _ss(0.3, 0.55, bfrac[i]);
        if (beard <= 0) continue;
        final v = beard * bd * (0.3 + 0.7 * _ss(bt, 2.5 * bt, thickS[i])) * (0.55 + 0.45 * _ss(6, 30, strS[i]));
        if (v > D[i]) D[i] = v;
      }
      dbg['dE'] = dEb;
    }
    Prof.mark('ae.beard');
    // face contour: jaw, cheeks, temples (below the brows), weighted by the photo's edge
    {
      final ov = gp(lmk.faceOval);
      final low = [for (var k = 0; k < ov.length; k++) samp1(faceB, ov.x[k], ov.y[k]) > P.d('contour_from_b', -0.45)];
      final (gx, gy) = grads(lf, 0.03 * iod);
      final gm0 = Float32List(n);
      for (var i = 0; i < n; i++) {
        gm0[i] = math.sqrt(gx[i] * gx[i] + gy[i] * gy[i]);
      }
      final gm = g.grow(gm0, math.min(3, (0.06 * iod).toInt()));
      final g95 = math.max(_pct(gm, 95, face), 1e-4);
      final featStop = g.grow(
          (() {
            final o = Float32List(n);
            for (var i = 0; i < n; i++) {
              o[i] = math.max(math.max(lipsM[i], noseFill[i]), eyez[i]);
            }
            return o;
          })(),
          math.max(1, (P.d('contour_feature_gap_h', 0.5) * hPx).toInt()));
      final cf = P.d('contour_floor', 0.4);
      var start = 0;
      for (var k = 0; k < ov.length; k++) {
        if (!low[k]) {
          start = k;
          break;
        }
      }
      var run = <int>[];
      void flush() {
        if (run.length > 1) {
          final rp = smoothPts(Pts.of([for (final k in run) ov.x[k]], [for (final k in run) ov.y[k]]), 4);
          final gv = samp(gm, rp), fs = samp(featStop, rp);
          final wv = Float64List(rp.length);
          for (var i = 0; i < rp.length; i++) {
            wv[i] = (P.d('contour', 0.8) * (cf + (1 - cf) * (gv[i] / g95).clamp(0.0, 1.0)) * (1 - fs[i])).clamp(0.0, 1.0);
          }
          chains.add(_Chain('contour', rp, wv, P.d('contour_step_h', 0.42), 1, 1.0, P.d('contour_min_w', 0.3), null));
          final imw = P.d('contour_inner_min_w', 0);
          if (imw > 0) {
            final (ocx, ocy) = ov.mean();
            final gapPx = P.d('chain_row_gap_h', 0.36) * hPx;
            final ix = Float64List(rp.length), iy = Float64List(rp.length);
            for (var i = 0; i < rp.length; i++) {
              final dx = ocx - rp.x[i], dy = ocy - rp.y[i];
              final l = math.max(math.sqrt(dx * dx + dy * dy), 1e-6);
              ix[i] = rp.x[i] + dx / l * gapPx;
              iy[i] = rp.y[i] + dy / l * gapPx;
            }
            chains.add(_Chain('contour', Pts(ix, iy), Float64List.fromList(wv), P.d('contour_step_h', 0.42), 1, 1.0, imw, null));
          }
        }
        run = <int>[];
      }

      for (var k = 0; k <= ov.length; k++) {
        final i0 = (start + k) % ov.length;
        if (k < ov.length && low[i0]) {
          run.add(i0);
        } else {
          flush();
        }
      }
    }
    Prof.mark('ae.contour');
    // ears: skin outside the face oval at ear height
    {
      final og = g.grow(oval, (0.06 * iod).toInt());
      final ear0 = Uint8List(n);
      for (var i = 0; i < n; i++) {
        ear0[i] = face[i] != 0 && og[i] <= 0.5 && faceB[i] > -0.45 && faceB[i] < 0.95 ? 1 : 0;
      }
      final earB = opening(ear0, w, h, 2);
      if (count(earB) > 30) {
        final ear = Float32List(n);
        for (var i = 0; i < n; i++) {
          ear[i] = earB[i].toDouble();
        }
        final es2 = g.shrink(ear, math.max(1, (0.35 * hPx).toInt()));
        for (var i = 0; i < n; i++) {
          if (ear[i] == 0) continue;
          final v = math.max(ear[i] * (1 - es2[i]) * P.d('ear_rim', 0.6), ear[i] * _ss(0.1, 0.32, rel[i]) * 0.85);
          if (v > D[i]) D[i] = v;
          if (ear[i] > zone[i]) zone[i] = ear[i];
        }
      }
    }
    for (var i = 0; i < n; i++) {
      keep[i] = (keep[i] * (1 - (protect[i] * 1.5).clamp(0.0, 1.0))).clamp(0.0, 1.0);
      D[i] = D[i].clamp(0.0, 1.0);
      zone[i] = zone[i].clamp(0.0, 1.0);
    }
    final og4 = g.grow(oval, (0.4 * iod).toInt());
    final domain = Float32List(n);
    for (var i = 0; i < n; i++) {
      domain[i] = math.max(og4[i] * subj[i], face[i].toDouble());
    }
    dbg['keep'] = keep;
    return (D, zone, keep, domain, chains);
  }

  _Chain _hexCluster(String kind, double cx, double cy, double r, double step, Float32List? inside, double scale, int minPts,
      int? maxPts) {
    final xs = <double>[], ys = <double>[];
    final nn = (r / math.max(step, 1e-3)).ceil() + 1;
    for (var j = -nn; j <= nn; j++) {
      for (var i = -nn; i <= nn; i++) {
        final qx = cx + (i + 0.5 * (j % 2).abs()) * step, qy = cy + j * step * 0.866;
        if (math.sqrt((qx - cx) * (qx - cx) + (qy - cy) * (qy - cy)) <= r + 1e-6) {
          if (inside == null || samp1(inside, qx, qy) > 0.5) {
            xs.add(qx);
            ys.add(qy);
          }
        }
      }
    }
    if (xs.length < minPts) {
      xs.clear();
      ys.clear();
      for (var k = 0; k < minPts; k++) {
        xs.add(cx + (k - 0.5 * (minPts - 1)) * step);
        ys.add(cy);
      }
    }
    if (maxPts != null && xs.length > maxPts) {
      final ord = List<int>.generate(xs.length, (i) => i)
        ..sort((a, b) => (math.pow(xs[a] - cx, 2) + math.pow(ys[a] - cy, 2))
            .compareTo(math.pow(xs[b] - cx, 2) + math.pow(ys[b] - cy, 2)));
      final nx = [for (final k in ord.take(maxPts)) xs[k]], ny = [for (final k in ord.take(maxPts)) ys[k]];
      xs
        ..clear()
        ..addAll(nx);
      ys
        ..clear()
        ..addAll(ny);
    }
    return _Chain(kind, Pts.of(xs, ys), _full(xs.length, 1.0), 0, 1, scale, 0, 0, exact: true);
  }

  // ------------------------------------------------------------------- chains ----

  Float32List chainBand(List<_Chain> chains) {
    final band = Float32List(n);
    for (final ch in chains) {
      if (ch.p.length < 2 || ch.exact) continue;
      final wd = ((ch.rows - 1) * P.d('chain_row_gap_h', 0.36) + 2 * P.d('chain_clear_h', 0.32)) * hPx * ch.scale;
      g.polylineInto(band, ch.p, wd);
    }
    return band;
  }

  /// Walkers stepped along each chain; returns (x, y, tangent, lie share, kind).
  (List<double>, List<double>, List<double>, List<double>, List<String>) chainPoints(List<_Chain> chains, Rng rng) {
    final ox = <double>[], oy = <double>[], ot = <double>[], ol = <double>[];
    final ok = <String>[];
    final pw = P.d('chain_weight_power', 0.8);
    for (final ch in chains) {
      final q = ch.p;
      if (ch.exact) {
        for (var i = 0; i < q.length; i++) {
          ox.add(q.x[i]);
          oy.add(q.y[i]);
          ot.add(rng.uniform(-math.pi, math.pi));
          ol.add(0);
          ok.add(ch.kind);
        }
        continue;
      }
      if (q.length < 2) continue;
      final seg = Float64List(q.length - 1), sl = Float64List(q.length);
      for (var i = 0; i < q.length - 1; i++) {
        seg[i] = math.sqrt(math.pow(q.x[i + 1] - q.x[i], 2) + math.pow(q.y[i + 1] - q.y[i], 2));
        sl[i + 1] = sl[i] + seg[i];
      }
      if (sl.last < 0.3 * hPx) continue;
      final step0 = ch.step * hPx * ch.scale;
      final minW = ch.minW ?? P.d('chain_min_w', 0.22);
      final lie = ch.lie ?? P.d('chain_lie_share', 0.3);
      final gap = P.d('chain_row_gap_h', 0.36) * hPx * ch.scale;
      var t = 0.5 * step0 * rng.next();
      while (t <= sl.last) {
        var k = 0;
        while (k < seg.length - 1 && sl[k + 1] < t) {
          k++;
        }
        final u = (t - sl[k]) / math.max(seg[k], 1e-9);
        final px = q.x[k] + u * (q.x[k + 1] - q.x[k]), py = q.y[k] + u * (q.y[k + 1] - q.y[k]);
        final wt = ch.w[k] + u * (ch.w[k + 1] - ch.w[k]);
        final dx = (q.x[k + 1] - q.x[k]) / math.max(seg[k], 1e-9), dy = (q.y[k + 1] - q.y[k]) / math.max(seg[k], 1e-9);
        if (wt >= minW) {
          for (var r = 0; r < ch.rows; r++) {
            final off = (r - 0.5 * (ch.rows - 1)) * gap;
            final shift = 0.5 * step0 * (r % 2);
            ox.add(px - dy * off + dx * shift);
            oy.add(py + dx * off + dy * shift);
            ot.add(math.atan2(dy, dx));
            ol.add(lie);
            ok.add(ch.kind);
          }
          t += step0 / math.pow(math.max(wt, 1e-3), pw);
        } else {
          t += step0;
        }
      }
    }
    // where two files meet, drop walkers that would stand on each other
    final dmin = P.d('chain_min_dist_h', 0.2) * hPx;
    final cell = <int, List<int>>{};
    final kx = <double>[], ky = <double>[], kt = <double>[], kl = <double>[];
    final kk = <String>[];
    for (var i = 0; i < ox.length; i++) {
      final cx = (ox[i] / dmin).floor(), cy = (oy[i] / dmin).floor();
      var hit = false;
      for (var gx = cx - 1; gx <= cx + 1 && !hit; gx++) {
        for (var gy = cy - 1; gy <= cy + 1 && !hit; gy++) {
          for (final j in cell[gx * 100003 + gy] ?? const <int>[]) {
            if (math.pow(kx[j] - ox[i], 2) + math.pow(ky[j] - oy[i], 2) < dmin * dmin) {
              hit = true;
              break;
            }
          }
        }
      }
      if (!hit) {
        cell.putIfAbsent(cx * 100003 + cy, () => []).add(kx.length);
        kx.add(ox[i]);
        ky.add(oy[i]);
        kt.add(ot[i]);
        kl.add(ol[i]);
        kk.add(ok[i]);
      }
    }
    return (kx, ky, kt, kl, kk);
  }

  List<_Chain> headOutline(Float32List L0, Uint8List hair, List<_Chain> chains) {
    final valid = f.valid;
    final nearHair = g.grow(Float32List.fromList([for (final v in hair) v.toDouble()]),
        math.max(1, (P.d('head_outline_hair_gap_h', 0.6) * hPx).toInt()));
    final cb = chainBand([for (final c in chains) if (c.kind == 'contour') c]);
    final drawn = g.grow(Float32List.fromList([for (final v in cb) v > 0.05 ? 1.0 : 0.0]), math.max(1, (0.6 * hPx).toInt()));
    final dv = edt(not(valid), w, h);
    final ls = blur(L0, 0.6 * hPx);
    final (gx, gy) = grads(ls, 1.0);
    final gm = Float32List(n);
    for (var i = 0; i < n; i++) {
      gm[i] = math.sqrt(gx[i] * gx[i] + gy[i] * gy[i]);
    }
    final out = <_Chain>[];
    for (final c in g.contours(subj)) {
      final m = c.length;
      final ok = List<bool>.filled(m, false);
      final gv = Float64List(m);
      for (var k = 0; k < m; k++) {
        final x = c.x[k], y = c.y[k];
        ok[k] = samp1(faceB, x, y) < P.d('head_outline_to_b', 1.0) &&
            samp1(faceA, x, y).abs() < P.d('head_outline_half_width', 1.9) &&
            samp1(nearHair, x, y) <= 0.5 &&
            samp1(drawn, x, y) <= 0.5 &&
            samp1(dv, x, y) > 2.5 * hPx;
        gv[k] = samp1(gm, x, y);
      }
      final okv = [for (var k = 0; k < m; k++) if (ok[k]) gv[k]]..sort();
      final ref = okv.length > 10 ? okv[(0.9 * (okv.length - 1)).round()] : 1.0;
      final wv = [for (var k = 0; k < m; k++) P.d('head_outline', 0.8) * (0.45 + 0.55 * (gv[k] / math.max(ref, 1e-6)).clamp(0.0, 1.0))];
      var k0 = 0;
      if (!ok.every((v) => v)) {
        k0 = ok.indexOf(false);
      }
      var run = <int>[];
      final stride = math.max(1, (0.25 * hPx).toInt());
      for (var s = 0; s <= m; s++) {
        final k = (k0 + s) % m;
        if (s < m && ok[k]) {
          run.add(k);
        } else {
          if (run.length > 2.5 * hPx) {
            final sel = [for (var i = 0; i < run.length; i += stride) run[i]];
            var xs = [for (final k in sel) c.x[k]], ys = [for (final k in sel) c.y[k]];
            if (xs.length > 5) {
              xs = _smooth1d(xs, 1.5);
              ys = _smooth1d(ys, 1.5);
            }
            out.add(_Chain('head', Pts.of(xs, ys), Float64List.fromList([for (final k in sel) wv[k]]),
                P.d('head_step_h', 0.42), 1, 1.0, 0.2, null));
          }
          run = <int>[];
        }
      }
    }
    return out;
  }

  static List<double> _smooth1d(List<double> v, double sigma) {
    final r = (3 * sigma).ceil();
    final k = [for (var i = -r; i <= r; i++) math.exp(-0.5 * i * i / (sigma * sigma))];
    final ks = k.reduce((a, b) => a + b);
    return [
      for (var i = 0; i < v.length; i++)
        () {
          var s = 0.0;
          for (var j = -r; j <= r; j++) {
            s += v[(i + j).clamp(0, v.length - 1)] * k[j + r];
          }
          return s / ks;
        }()
    ];
  }

  // -------------------------------------------------------------- strand field ----
  Float32List strandField(Float32List theta, Rng rng) {
    // streaky noise along the local contour direction (a line integral of isotropically blurred noise:
    // the desktop's oriented anisotropic kernels, at a cost a phone can afford)
    final sl = math.max(1.0, P.d('strand_len_h', 2.2) * hPx / 2.5), sw = math.max(0.6, P.d('strand_width_h', 0.45) * hPx / 2.5);
    final noise = Float32List(n);
    for (var i = 0; i < n; i++) {
      noise[i] = rng.normal();
    }
    final nb = blur(noise, sw);
    final out = Float32List(n);
    final r = (3 * sl).ceil();
    final stepT = 2.0;
    final ts = <double>[], ws = <double>[];
    for (var t = -r.toDouble(); t <= r; t += stepT) {
      ts.add(t);
      ws.add(math.exp(-0.5 * (t / sl) * (t / sl)));
    }
    var ss = 0.0;
    for (var y = 0; y < h; y++) {
      for (var x = 0; x < w; x++) {
        final i = y * w + x;
        final a = (theta[i] / (math.pi / 8)).round() * (math.pi / 8);
        final ca = math.cos(a), sa = math.sin(a);
        var acc = 0.0;
        for (var k = 0; k < ts.length; k++) {
          final sx = (x + ts[k] * ca).round(), sy = (y + ts[k] * sa).round();
          if (sx < 0 || sy < 0 || sx >= w || sy >= h) continue;
          acc += nb[sy * w + sx] * ws[k];
        }
        out[i] = acc;
        ss += acc * acc;
      }
    }
    final sd = math.sqrt(ss / n) + 1e-9;
    for (var i = 0; i < n; i++) {
      final v = out[i] / sd;
      out[i] = 0.5 + 0.5 * (2 / (1 + math.exp(-2 * v)) - 1);
    }
    return out;
  }

  // ---------------------------------------------------------------- drawing map ----
  late Float32List D, theta, coh, lineM, dissolve, zone;
  late Uint8List hair;
  late List<_Chain> chains;
  Map<String, dynamic>? openSide;

  void drawingMap(Rng rng) {
    final logY = Float32List(n);
    for (var i = 0; i < n; i++) {
      logY[i] = math.log(math.max(Y[i], 1e-4));
    }
    var ln = _norm01(L, subj, 3, 99);
    if (count(face) > 200 && P.d('face_exposure', 1.0) > 0) {
      final lfx = _norm01(L, face, P.d('face_lo_pct', 2), P.d('face_hi_pct', 99.5));
      final wf = blur(Float32List.fromList([for (final v in face) v.toDouble()]), 0.08 * iod);
      final fe = P.d('face_exposure', 1.0);
      for (var i = 0; i < n; i++) {
        final wv = (wf[i] * 1.6).clamp(0.0, 1.0) * fe;
        ln[i] = ln[i] * (1 - wv) + lfx[i] * wv;
      }
    }
    final loc = blur(ln, P.d('local_sigma_iod', 0.22) * iod);
    final lg = P.d('local_gain', 0.55), gm = user.gamma, ct = user.contrast;
    final tDark = P.d('tone_dark', 0.18), tLight = P.d('tone_light', 0.56);
    final mid = 0.5 * (tDark + tLight), half = 0.5 * (tLight - tDark) / math.max(ct, 1e-3);
    final tone = Float32List(n);
    final tp = P.d('tone_power', 1.25);
    for (var i = 0; i < n; i++) {
      var lc = (ln[i] + lg * (ln[i] - loc[i])).clamp(0.0, 1.0);
      lc = math.pow(lc, 1.0 / math.max(gm, 1e-3)).toDouble();
      tone[i] = math.pow(1.0 - _ss(mid - half, mid + half, lc), tp).toDouble();
    }
    Prof.mark('ae.tone');
    // dark lines at figure scale
    final rid = Float32List(n);
    final scales = (P.m['ridge_scales'] as List?) ?? const [[0.18, 1.0], [0.32, 0.8]];
    for (final sw in scales) {
      final s = (sw as List)[0] as num, wv = (sw[1] as num).toDouble();
      final r = _norm01(darkRidges(logY, math.max(0.7, s * hPx)), subj, 50, 99.5);
      for (var i = 0; i < n; i++) {
        final v = wv * r[i];
        if (v > rid[i]) rid[i] = v;
      }
    }
    final rlo = P.d('ridge_lo', 0.35), rhi = P.d('ridge_hi', 0.85);
    for (var i = 0; i < n; i++) {
      rid[i] = _ss(rlo, rhi, rid[i]);
    }
    // outline on the silhouette, stronger on the shadow side
    var sil = Float32List(n);
    if (P.d('outline', 0) > 0) {
      final er = erode(subj, w, h, math.max(1, (0.25 * hPx).toInt()));
      final band = Uint8List(n);
      for (var i = 0; i < n; i++) {
        band[i] = subj[i] != 0 && er[i] == 0 ? 1 : 0;
      }
      final (gx, gy) = grads(L, 1.2);
      final gmg = Float32List(n);
      for (var i = 0; i < n; i++) {
        gmg[i] = math.sqrt(gx[i] * gx[i] + gy[i] * gy[i]);
      }
      final gmn = _norm01(gmg, band, 20, 98);
      final dsd = _norm01(blur(L, 0.08 * iod), subj, 5, 95);
      for (var i = 0; i < n; i++) {
        sil[i] = band[i] * gmn[i] * (0.35 + 0.65 * (1 - dsd[i])) * P.d('outline', 0);
      }
      sil = blur(sil, 0.18 * hPx);
      final sn = _norm01(sil, band, 5, 99);
      for (var i = 0; i < n; i++) {
        sil[i] = sn[i] * band[i];
      }
    }
    Prof.mark('ae.ridges_sil');
    hair = Uint8List.fromList(hair0);
    final ftw = P.d('face_tone_weight', 0.85);
    D = Float32List(n);
    for (var i = 0; i < n; i++) {
      final t = tone[i] * (face[i] != 0 ? ftw : 1.0);
      D[i] = math.max(math.max(t, rid[i] * P.d('ridge_weight', 1.0)), sil[i]);
    }
    zone = Float32List(n);
    var keepout = Float32List(n);
    eyez = Float32List(n);
    chains = [];
    final lmc = f.lm;
    if (P.b('landmarks', false) && f.mode == 'portrait' && lmc != null && count(face) > 200) {
      final (dface, z, ko, domain0, ch) = faceDrawing(rid, lmc);
      zone = z;
      keepout = ko;
      chains = ch;
      var domain = domain0;
      if (P.b('hair_outside_face_model', false)) {
        final bf = P.d('beard_from_b', 0.2);
        domain = Float32List(n);
        for (var i = 0; i < n; i++) {
          domain[i] = domain0[i] * (1 - ((hair[i] != 0 && faceB[i] < bf) ? 1 : 0));
        }
      }
      final wf = blur(domain, 0.04 * iod);
      for (var i = 0; i < n; i++) {
        final wv = (wf[i] * 1.4).clamp(0.0, 1.0);
        D[i] = D[i] * (1 - wv) + dface[i] * wv;
        if (domain[i] > 0.5 && faceB[i] > 0.2) hair[i] = 0; // beards are drawn by the face model
      }
    }
    Prof.mark('ae.face');
    if (any(hair)) {
      final nl = Float32List(n);
      for (var i = 0; i < n; i++) {
        nl[i] = -L[i];
      }
      final hn = _norm01(nl, hair, 2, 98);
      final hf = P.d('hair_floor', 0.35);
      for (var i = 0; i < n; i++) {
        if (hair[i] != 0) D[i] = math.max(D[i], hf * (0.5 + 0.5 * hn[i]));
      }
    }
    final cw = P.d('clothing_weight', 0.9);
    for (var i = 0; i < n; i++) {
      if (clothing[i] != 0) D[i] *= cw;
    }
    final reach = dilate(subj, w, h, math.max(1, (0.3 * hPx).toInt()));
    for (var i = 0; i < n; i++) {
      if (reach[i] == 0) D[i] = 0;
    }
    dissolve = Float32List(n)..fillRange(0, n, 1.0);
    if (f.mode == 'portrait') {
      final chinY = f.chinY * A;
      final y0 = chinY + P.d('dissolve_start_iod', 1.1) * iod, ld = P.d('dissolve_len_iod', 1.4) * iod;
      final fl = P.d('dissolve_floor', 0.0);
      for (var y = 0; y < h; y++) {
        final v = (1.0 - (y - y0) / math.max(ld, 1.0)).clamp(fl, 1.0);
        for (var x = 0; x < w; x++) {
          dissolve[y * w + x] = v;
          D[y * w + x] *= v;
        }
      }
    }
    final keepFull = Float32List(n);
    for (var i = 0; i < n; i++) {
      keepFull[i] = math.max(rid[i], zone[i] * face[i]);
    }
    final cap = P.d('mass_cap', 0.72);
    for (var i = 0; i < n; i++) {
      D[i] = math.min(D[i], cap + (1 - cap) * keepFull[i]);
    }
    if (P.d('strand_amp', 0) > 0) {
      final sg0 = math.max(0.8, P.d('flow_sigma_h', 0.9) * hPx);
      final (tx, ty) = grads(L, 1.0);
      final jxx = Float32List(n), jyy = Float32List(n), jxy = Float32List(n);
      for (var i = 0; i < n; i++) {
        jxx[i] = tx[i] * tx[i];
        jyy[i] = ty[i] * ty[i];
        jxy[i] = tx[i] * ty[i];
      }
      final a = blur(jxx, sg0), b = blur(jyy, sg0), c = blur(jxy, sg0);
      final th0 = Float32List(n);
      for (var i = 0; i < n; i++) {
        th0[i] = 0.5 * math.atan2(2 * c[i], a[i] - b[i]) + math.pi / 2;
      }
      Prof.mark('ae.misc');
      final stf = strandField(th0, rng);
      Prof.mark('ae.strands');
      final mass0 = Float32List(n);
      for (var i = 0; i < n; i++) {
        mass0[i] = tone[i] * (1 - keepFull[i]);
      }
      final mass = blur(mass0, 0.6 * hPx);
      final sa = P.d('strand_amp', 0);
      for (var i = 0; i < n; i++) {
        final amp = sa * (mass[i] * 1.3).clamp(0.0, 1.0);
        D[i] *= (1 - amp + amp * 2.0 * stf[i]).clamp(0.0, 1.25);
      }
    }
    if (P.d('photo_edge_fade_h', 0) > 0) {
      final dv = edt(not(f.valid), w, h);
      final fh = P.d('photo_edge_fade_h', 0) * hPx;
      for (var i = 0; i < n; i++) {
        D[i] *= math.pow((dv[i] / fh).clamp(0.0, 1.0), 1.5).toDouble();
      }
    }
    D = blur(D, P.d('blur_h', 0.12) * hPx);
    final fg = P.d('feature_gain', 0.0), floor = P.d('floor', 0.06);
    if (fg != 0) {
      for (var i = 0; i < n; i++) {
        if (D[i] > floor) D[i] *= 1.0 + fg * zone[i];
      }
    }
    for (var i = 0; i < n; i++) {
      D[i] = (D[i] * P.d('gain', 1.0)).clamp(0.0, 1.0) * (1 - keepout[i]);
    }
    // open lit side (effects)
    if (f.mode == 'portrait' && P.b('effects', false)) {
      final eff = resolveEffects(user.effects);
      final o = eff['open_side'] as Map;
      if (eff['mode'] != 'off' && o['on'] == true) {
        var (side, contrast) = lightSide();
        if (o['side'] != 'auto') {
          side = o['side'] as String;
          contrast = 1.0;
        }
        if (side != null && (contrast >= P.d('effect_open_side_contrast', 0.12) || eff['mode'] == 'custom')) {
          openSide = {'kind': 'open_side', 'side': side, 'amount': (o['amount'] as num).toDouble(), 'contrast': contrast,
            'auto': o['side'] == 'auto'};
          applyOpenSide(openSide!);
        }
      }
    }
    if (P.b('chains', false) && f.mode == 'portrait' && P.d('head_outline', 0) > 0 && chains.isNotEmpty) {
      chains = [...chains, ...headOutline(L, hair, chains)];
      if (openSide != null) applyOpenSide(openSide!, chainsOnly: true);
    }
    if (chains.isNotEmpty) {
      final band = chainBand(chains);
      for (var i = 0; i < n; i++) {
        D[i] *= 1 - band[i];
      }
    }
    for (var i = 0; i < n; i++) {
      if (D[i] < floor) D[i] = 0;
    }
    Prof.mark('ae.headline_band');
    // contour direction: structure tensor of the drawing
    final sg = math.max(0.8, P.d('flow_sigma_h', 0.9) * hPx);
    final (dx, dy) = grads(D, 1.0);
    final jxx = Float32List(n), jyy = Float32List(n), jxy = Float32List(n);
    for (var i = 0; i < n; i++) {
      jxx[i] = dx[i] * dx[i];
      jyy[i] = dy[i] * dy[i];
      jxy[i] = dx[i] * dy[i];
    }
    final a = blur(jxx, sg), b = blur(jyy, sg), c = blur(jxy, sg);
    theta = Float32List(n);
    coh = Float32List(n);
    lineM = Float32List(n);
    for (var i = 0; i < n; i++) {
      theta[i] = 0.5 * math.atan2(2 * c[i], a[i] - b[i]) + math.pi / 2;
      final rt = math.sqrt((a[i] - b[i]) * (a[i] - b[i]) + 4 * c[i] * c[i]);
      final l1 = 0.5 * (a[i] + b[i] + rt), l2 = 0.5 * (a[i] + b[i] - rt);
      coh[i] = l1 > 1e-9 ? math.pow((l1 - l2) / math.max(l1 + l2, 1e-12), 2).toDouble() : 0.0;
      lineM[i] = (rid[i] * (1 - tone[i] * 0.6)).clamp(0.0, 1.0);
    }
  }

  // ---------------------------------------------------------------- effects ----
  static const dirs = [0.0, 22.5, 45.0, 67.5, 90.0, 112.5, 135.0, 157.5, 180.0, 202.5, 225.0, 247.5, 270.0, 292.5, 315.0, 337.5];
  static const compass = {'right': 0.0, 'bottom_right': 45.0, 'bottom': 90.0, 'bottom_left': 135.0, 'left': 180.0,
    'top_left': 225.0, 'top': 270.0, 'top_right': 315.0};

  static dynamic _dirVal(dynamic v) {
    if (v == null || v == 'auto') return 'auto';
    if (v is String) return compass[v] ?? 'auto';
    return (v as num).toDouble() % 360.0;
  }

  static Map<String, dynamic> resolveEffects(Map<String, dynamic>? eff) {
    final e = eff ?? const {};
    final defs = {
      'disperse': {'on': true, 'dir': 'auto', 'amount': 0.7},
      'stream': {'on': true, 'dir': 'auto', 'kind': 'exit', 'amount': 0.7},
      'open_side': {'on': true, 'side': 'auto', 'amount': 1.0},
    };
    final out = <String, dynamic>{'mode': e['mode'] ?? 'auto'};
    for (final k in defs.keys) {
      final m = {...defs[k]!, ...((e[k] as Map?) ?? const {})};
      if (m.containsKey('dir')) m['dir'] = _dirVal(m['dir']);
      out[k] = m;
    }
    return out;
  }

  (String?, double) lightSide() {
    final lft = <double>[], rgt = <double>[], fv = <double>[];
    for (var i = 0; i < n; i++) {
      if (face[i] == 0) continue;
      fv.add(L[i]);
      final b = faceB[i], a = faceA[i];
      if (b > 0.15 && b < 0.9) {
        if (a < -0.35 && a > -1.0) lft.add(L[i]);
        if (a > 0.35 && a < 1.0) rgt.add(L[i]);
      }
    }
    if (lft.length < 30 || rgt.length < 30) return (null, 0.0);
    double med(List<double> v) => (v..sort())[v.length ~/ 2];
    fv.sort();
    final lo = fv[(0.05 * (fv.length - 1)).round()], hi = fv[(0.95 * (fv.length - 1)).round()];
    final d = (med(rgt) - med(lft)) / math.max(hi - lo, 1e-3);
    return (d > 0 ? 'right' : 'left', d.abs());
  }

  void applyOpenSide(Map<String, dynamic> e, {bool chainsOnly = false}) {
    final sgn = e['side'] == 'right' ? 1.0 : -1.0;
    final amt = (e['amount'] as double).clamp(0.0, 1.0);
    chains = [
      for (final ch in chains)
        if ((ch.kind == 'contour' || ch.kind == 'head') && ch.p.length > 0)
          ch.withW(Float64List.fromList([
            for (var k = 0; k < ch.p.length; k++)
              ch.w[k] * (1 - amt * (sgn * samp1(faceA, ch.p.x[k], ch.p.y[k]) / 0.35).clamp(0.0, 1.0))
          ]))
        else
          ch
    ];
    if (chainsOnly) return;
    final lit = Float32List(n);
    for (var i = 0; i < n; i++) {
      lit[i] = (sgn * faceA[i] / 0.35).clamp(0.0, 1.0) * face[i];
    }
    final lb = blur(lit, 2 * hPx);
    for (var i = 0; i < n; i++) {
      if (D[i] < 0.5) D[i] *= 1 - 0.6 * amt * lb[i];
    }
  }

  late double headCx, headCy;
  late Uint8List mass;

  List<Map<String, dynamic>?> analyseSpots() {
    final lmc = f.lm;
    if (lmc != null) {
      var sx = 0.0, sy = 0.0;
      for (var i = 0; i < 478; i++) {
        sx += lmc[i * 2];
        sy += lmc[i * 2 + 1];
      }
      headCx = sx / 478;
      headCy = sy / 478;
    } else {
      headCx = (f.eyeLx + f.eyeRx) / 2 * A;
      headCy = (f.eyeLy + f.eyeRy) / 2 * A + 0.45 * iod;
    }
    final m0 = Uint8List(n);
    for (var i = 0; i < n; i++) {
      m0[i] = D[i] > 0.05 ? 1 : 0;
    }
    mass = fillHoles(closing(m0, w, h, math.max(1, (1.2 * hPx).toInt())), w, h);
    final faceKeep = any(face) ? dilate(face, w, h, math.max(1, (0.15 * iod).toInt())) : face;
    final out = <Map<String, dynamic>?>[];
    for (final th in dirs) {
      final ux = math.cos(th * math.pi / 180), uy = math.sin(th * math.pi / 180);
      final lenR = _rayToEdge(headCx, headCy, ux, uy, 2);
      final step = math.max(1.0, 0.5 * hPx);
      final ts = <double>[for (var t = 0.0; t < lenR; t += step) t];
      if (ts.length < 4) {
        out.add(null);
        continue;
      }
      var kEdge = -1;
      final inside = <bool>[];
      for (final t in ts) {
        final x = (headCx + t * ux).toInt().clamp(0, w - 1), y = (headCy + t * uy).toInt().clamp(0, h - 1);
        final v = mass[y * w + x] != 0;
        inside.add(v);
        if (v) kEdge = inside.length - 1;
      }
      if (kEdge < 0) {
        out.add(null);
        continue;
      }
      final ex = headCx + ts[kEdge] * ux, ey = headCy + ts[kEdge] * uy;
      final openLen = (lenR - ts[kEdge]) / A;
      var fr = 0, fc = 0;
      for (var k = kEdge + 1; k < inside.length; k++) {
        fc++;
        if (!inside[k]) fr++;
      }
      final free = fc > 0 ? fr / fc : 0.0;
      final br = 1.2 * iod;
      var sd = 0.0, cntA = 0, hairN = 0, drawN = 0, faceN = 0;
      for (var y = math.max(0, (ey - br).toInt()); y < math.min(h, (ey + br).toInt()); y++) {
        for (var x = math.max(0, (ex - br).toInt()); x < math.min(w, (ex + br).toInt()); x++) {
          final i = y * w + x;
          sd += D[i];
          cntA++;
          if (D[i] > 0.05) {
            drawN++;
            if (hair[i] != 0) hairN++;
          }
          if (faceKeep[i] != 0) faceN++;
        }
      }
      out.add({
        'dir': th, 'ex': ex, 'ey': ey, 'open': openLen, 'free': free, 'massiness': cntA > 0 ? sd / cntA : 0.0,
        'hair': hairN / math.max(drawN, 1), 'face': cntA > 0 ? faceN / cntA : 1.0,
        'feat_d': math.sqrt((ex - headCx) * (ex - headCx) + (ey - headCy) * (ey - headCy)) / math.max(iod, 1),
      });
    }
    return out;
  }

  double _rayToEdge(double cx, double cy, double ux, double uy, double margin) {
    final ts = <double>[];
    if (ux.abs() > 1e-9) {
      for (final b in [margin, w - margin]) {
        final t = (b - cx) / ux;
        if (t > 0) ts.add(t);
      }
    }
    if (uy.abs() > 1e-9) {
      for (final b in [margin, h - margin]) {
        final t = (b - cy) / uy;
        if (t > 0) ts.add(t);
      }
    }
    return ts.isEmpty ? 0.0 : ts.reduce(math.min);
  }

  static double _scoreDisperse(Map<String, dynamic>? c) {
    if (c == null) return 0;
    final s = ((c['open'] as double) / 0.18).clamp(0.0, 1.0) * (c['free'] as double) *
        ((c['massiness'] as double) / 0.25).clamp(0.0, 1.0) * (0.45 + 0.55 * (c['hair'] as double)) * (1 - (c['face'] as double)) *
        (((c['feat_d'] as double) - 1.0) / 0.8).clamp(0.0, 1.0);
    final a = (c['dir'] as double) * math.pi / 180;
    final up = -math.sin(a), side = math.cos(a).abs();
    final wv = 0.2 + 0.8 * math.max(up, 0) + (up > -0.3 ? 0.35 * side : 0.0);
    return s * math.min(wv, 1.0);
  }

  static double _scoreStream(Map<String, dynamic>? c) {
    if (c == null) return 0;
    final s = (((c['open'] as double) - 0.1) / 0.15).clamp(0.0, 1.0) * (c['free'] as double) *
        ((c['massiness'] as double) / 0.12).clamp(0.0, 1.0) * (1 - (c['face'] as double)) *
        (((c['feat_d'] as double) - 1.0) / 0.8).clamp(0.0, 1.0);
    final down = math.sin((c['dir'] as double) * math.pi / 180);
    return s * (0.7 + 0.3 * math.max(down, 0));
  }

  List<Map<String, dynamic>> planEffects(Rng rng, List<Map<String, dynamic>?> cands) {
    final eff = resolveEffects(user.effects);
    if (eff['mode'] == 'off' || f.mode != 'portrait') return [];
    final auto = eff['mode'] == 'auto';
    final sd = [for (final c in cands) _scoreDisperse(c)], ssc = [for (final c in cands) _scoreStream(c)];
    int? pick(List<double> scores, double? avoid, double thresh) {
      final s = List<double>.from(scores);
      if (avoid != null) {
        for (var k = 0; k < dirs.length; k++) {
          final d = ((dirs[k] - avoid + 180) % 360 - 180).abs();
          if (d < 90) s[k] *= d < 45 ? 0.0 : 0.4;
        }
      }
      final order = List<int>.generate(s.length, (i) => i)..sort((a, b) => s[b].compareTo(s[a]));
      if (s[order[0]] < thresh) return null;
      final top = [for (final k in order.take(3)) if (s[k] >= math.max(thresh, 0.5 * s[order[0]])) k];
      if (top.isEmpty) return null;
      final wts = [for (final k in top) s[k] * s[k]];
      final tot = wts.reduce((a, b) => a + b);
      var u = rng.next() * tot;
      for (var i = 0; i < top.length; i++) {
        u -= wts[i];
        if (u <= 0) return top[i];
      }
      return top.last;
    }

    int nearest(double deg) {
      var best = 0;
      var bd = 1e9;
      for (var k = 0; k < dirs.length; k++) {
        final d = ((dirs[k] - deg + 180) % 360 - 180).abs();
        if (d < bd) {
          bd = d;
          best = k;
        }
      }
      return best;
    }

    final chosen = <Map<String, dynamic>>[];
    double? dDir;
    final de = eff['disperse'] as Map;
    if (de['on'] == true) {
      final k = de['dir'] == 'auto' ? pick(sd, null, auto ? P.d('effect_min_score_disperse', 0.18) : 0.0) : nearest(de['dir'] as double);
      if (k != null && cands[k] != null) {
        dDir = dirs[k];
        chosen.add({'kind': 'disperse', 'dir': dirs[k], 'amount': (de['amount'] as num).toDouble(), 'score': sd[k],
          'ex': cands[k]!['ex'], 'ey': cands[k]!['ey'], 'auto': de['dir'] == 'auto'});
      }
    }
    final se = eff['stream'] as Map;
    if (se['on'] == true) {
      final k = se['dir'] == 'auto' ? pick(ssc, dDir, auto ? P.d('effect_min_score_stream', 0.18) : 0.0) : nearest(se['dir'] as double);
      if (k != null && cands[k] != null) {
        chosen.add({'kind': 'stream', 'dir': dirs[k], 'amount': (se['amount'] as num).toDouble(), 'score': ssc[k],
          'ex': cands[k]!['ex'], 'ey': cands[k]!['ey'], 'stream_kind': se['kind'] ?? 'exit', 'auto': se['dir'] == 'auto'});
      }
    }
    return chosen;
  }

  // ---------------------------------------------------------------- the scene ----
  AerialResult build(AtlasMeta atlas) {
    final seed = user.seed;
    final rng = Rng(seed), prng = Rng(seed + 1), srng = Rng(seed + 2);
    drawingMap(Rng(seed + 11));
    final dens = user.density;
    final sMin = P.d('pack_spacing', 0.42) * hPx / math.sqrt(dens);
    final sPow = P.d('spacing_power', 0.75), sCap = P.d('spacing_cap', 4.5) * hPx;
    final es = P.d('eye_scale', 1.0);
    // --- blue-noise darts on D
    var tot = 0.0;
    final cdf = Float64List(n);
    for (var i = 0; i < n; i++) {
      tot += D[i];
      cdf[i] = tot;
    }
    final px = <double>[], py = <double>[];
    if (tot > 0) {
      final rMin0 = math.min(sMin, sCap);
      final est = tot / (math.pi * rMin0 * rMin0 / 2.3);
      final nc = math.min(math.max(est * 14, 2000), 300000).toInt();
      final cx = Float64List(nc), cy = Float64List(nc), key = Float64List(nc), rr = Float64List(nc);
      for (var k = 0; k < nc; k++) {
        final u = rng.next() * tot;
        var lo = 0, hi = n - 1;
        while (lo < hi) {
          final mid = (lo + hi) >> 1;
          if (cdf[mid] < u) {
            lo = mid + 1;
          } else {
            hi = mid;
          }
        }
        cx[k] = lo % w + rng.next();
        cy[k] = lo ~/ w + rng.next();
        final dv = D[lo];
        key[k] = -(dv + 0.35 * rng.next());
        var r = math.min(sMin / math.pow(math.max(dv, 1e-3), sPow), sCap);
        if (es != 1.0) r *= 1.0 - (1.0 - es) * eyez[lo].clamp(0.0, 1.0);
        rr[k] = r;
      }
      final order = List<int>.generate(nc, (i) => i)..sort((a, b) => key[a].compareTo(key[b]));
      var rMin = rMin0;
      for (final v in rr) {
        if (v < rMin) rMin = v;
      }
      final cell = math.max(rMin, 1.0);
      final gw = (w / cell).floor() + 2, gh = (h / cell).floor() + 2;
      var rMax = 0.0;
      for (final v in rr) {
        if (v > rMax) rMax = v;
      }
      final kk = (rMax / cell).ceil();
      final grid = List<List<int>?>.filled(gw * gh, null);
      final maxN = (P.d('max_figures', 9000) * dens).toInt();
      final accR = <double>[];
      for (final i in order) {
        final x = cx[i], y = cy[i];
        final gx = (x / cell).floor(), gy = (y / cell).floor();
        var ok = true;
        for (var yy = math.max(0, gy - kk); yy <= math.min(gh - 1, gy + kk) && ok; yy++) {
          for (var xx = math.max(0, gx - kk); xx <= math.min(gw - 1, gx + kk) && ok; xx++) {
            final lst = grid[yy * gw + xx];
            if (lst == null) continue;
            for (final j in lst) {
              final r2 = math.min(rr[i], accR[j]);
              final dx = px[j] - x, dy = py[j] - y;
              if (dx * dx + dy * dy < r2 * r2) {
                ok = false;
                break;
              }
            }
          }
        }
        if (ok) {
          (grid[gy * gw + gx] ??= <int>[]).add(px.length);
          px.add(x);
          py.add(y);
          accR.add(rr[i]);
          if (px.length >= maxN) break;
        }
      }
    }
    Prof.mark('ae.darts');
    final jit = P.d('jitter_h', 0.06) * hPx;
    for (var i = 0; i < px.length; i++) {
      px[i] += rng.normal() * jit;
      py[i] += rng.normal() * jit;
    }
    // --- feature files first
    var nc = 0;
    var ct = <double>[], cl = <double>[], ck = <String>[];
    if (chains.isNotEmpty) {
      final crng = Rng(seed + 23);
      final (cxs, cys, cts, cls, cks) = chainPoints(chains, crng);
      final cj = P.d('chain_jitter_h', 0.03) * hPx;
      for (var i = 0; i < cxs.length; i++) {
        cxs[i] += crng.normal() * cj;
        cys[i] += crng.normal() * cj;
      }
      nc = cxs.length;
      px.insertAll(0, cxs);
      py.insertAll(0, cys);
      ct = cts;
      cl = cls;
      ck = cks;
    }
    for (var i = 0; i < px.length; i++) {
      px[i] = px[i].clamp(0.0, w - 1e-3);
      py[i] = py[i].clamp(0.0, h - 1e-3);
    }
    // --- effects: breaking away, trail in / out
    final fxList = <Map<String, dynamic>>[if (openSide != null) openSide!];
    var relIdx = <int>[];
    var relDir = <(double, double)>[];
    var stDir = <(double, double)>[];
    var nSt = 0;
    var anReady = false;
    if (f.mode == 'portrait' && P.b('effects', false)) {
      final erng = Rng(seed + 41);
      final cands = analyseSpots();
      anReady = true;
      final plans = planEffects(erng, cands);
      for (final e in plans.where((e) => e['kind'] == 'disperse')) {
        final fg = any(face) ? dilate(face, w, h, math.max(1, (0.2 * iod).toInt())) : face;
        final protect = List<bool>.generate(px.length, (i) => i < nc || fg[py[i].toInt() * w + px[i].toInt()] != 0);
        final (rel2, dirs2, drop) = _disperse(px, py, protect, e, erng);
        if (drop.isNotEmpty) {
          final dropS = drop.toSet();
          final remap = <int, int>{};
          final nx = <double>[], ny = <double>[];
          for (var i = 0; i < px.length; i++) {
            if (dropS.contains(i)) continue;
            remap[i] = nx.length;
            nx.add(px[i]);
            ny.add(py[i]);
          }
          px
            ..clear()
            ..addAll(nx);
          py
            ..clear()
            ..addAll(ny);
          relIdx = [for (final r in rel2) remap[r]!];
        } else {
          relIdx = rel2;
        }
        relDir = dirs2;
        e['n_figures'] = relIdx.length;
        fxList.add(e);
      }
      for (final e in plans.where((e) => e['kind'] == 'stream')) {
        final (sx, sy, sdirs) = _stream(e, px, py, erng);
        nSt = sx.length;
        px.addAll(sx);
        py.addAll(sy);
        stDir = sdirs;
        e['n_figures'] = nSt;
        fxList.add(e);
      }
    }
    Prof.mark('ae.chains_effects');
    final nAll = px.length;
    // --- headings along the strokes
    final elev = P.d('elevation', 60);
    final assetBy = <String, int>{};
    final bodies = <String>{};
    final headings = <double>{};
    for (var i = 0; i < atlas.assets.length; i++) {
      final a = atlas.assets[i];
      if ((a.elev - elev).abs() > 1e-6) continue;
      assetBy['${a.body}|${a.pose}|${a.heading.round() % 360}'] = i;
      bodies.add(a.body);
      headings.add(a.heading);
    }
    final bodyList = bodies.toList()..sort();
    final hav = headings.toList()..sort();
    double hdg(double dx, double dy) {
      final gy = dy / math.max(math.sin(elev * math.pi / 180), 0.3);
      return (math.atan2(dx, gy) * 180 / math.pi + 360) % 360;
    }

    double nearestH(double hh) {
      var best = hav[0];
      var bd = 1e9;
      for (final a in hav) {
        final d = ((hh - a + 180) % 360 - 180).abs();
        if (d < bd) {
          bd = d;
          best = a;
        }
      }
      return best;
    }

    final sfw = math.max(2, h ~/ 24), sfh = math.max(2, w ~/ 24);
    final sfn = Float32List(sfw * sfh);
    for (var i = 0; i < sfn.length; i++) {
      sfn[i] = rng.normal();
    }
    final sf = gaussianBlur(sfn, sfh, sfw, 1.2);
    final poseMix = (P.m['pose_mix'] as List?) ??
        const [['walk_a', 3], ['walk_b', 3], ['walk_c', 3], ['walk_d', 3], ['stand_a', 2], ['stand_b', 2], ['run_a', 0.8],
          ['run_b', 0.8], ['wave', 0.4], ['cheer', 0.3], ['point', 0.3]];
    String pickPose(Rng r, List mix) {
      var t = 0.0;
      for (final e in mix) {
        t += ((e as List)[1] as num).toDouble();
      }
      var u = r.next() * t;
      for (final e in mix) {
        u -= ((e as List)[1] as num).toDouble();
        if (u <= 0) return e[0] as String;
      }
      return (mix.last as List)[0] as String;
    }

    final fxIdx = <int, (double, double)>{};
    for (var k = 0; k < relIdx.length; k++) {
      fxIdx[relIdx[k]] = relDir[k];
    }
    for (var k = 0; k < nSt; k++) {
      fxIdx[nAll - nSt + k] = stDir[k];
    }
    final frng = Rng(seed + 43), drng = Rng(seed + 47);
    final heading = Float64List(nAll);
    final pose = List<String>.filled(nAll, 'walk_a');
    final ff = P.d('flow_follow', 0.85);
    for (var i = 0; i < nAll; i++) {
      final xi = px[i].toInt(), yi = py[i].toInt(), ii = yi * w + xi;
      var th = theta[ii];
      var co = coh[ii];
      if (i < nc) {
        th = ct[i];
        co = 1.0;
      }
      final sgv = sf[math.min(yi ~/ 24, sfw - 1) * sfh + math.min(xi ~/ 24, sfh - 1)];
      final sgn = sgv < 0 ? -1.0 : 1.0;
      final dx = math.cos(th) * sgn, dy = math.sin(th) * sgn;
      final follow = i < nc || rng.next() < (ff * math.sqrt(co)).clamp(0.0, 1.0);
      var hh = follow ? hdg(dx, dy) + rng.normal() * 14 : rng.uniform(0, 360);
      var ps = pickPose(rng, poseMix);
      final horiz = math.cos(th).abs() > 0.8;
      var lie = (lineM[ii] > 0.45 && horiz && rng.next() < P.d('lie_share_on_lines', 0.3)) || rng.next() < P.d('lie_share', 0.01);
      if (i < nc) lie = rng.next() < cl[i];
      final fx = fxIdx[i];
      if (fx != null) lie = false;
      if (lie) {
        ps = rng.next() < 0.6 ? 'lie_a' : 'lie_b';
        hh = hdg(dx, dy) + rng.normal() * 8;
      }
      if (fx != null) {
        hh = hdg(fx.$1, fx.$2) + frng.normal() * 12;
        ps = pickPose(frng, const [['walk_a', 3], ['walk_b', 3], ['walk_c', 3], ['walk_d', 3], ['run_a', 1], ['run_b', 1]]);
      } else if (anReady && P.b('effect_drift', true) && i >= nc && !lie && dissolve[ii] < 0.97) {
        // the bust's bottom dissolve walks away, down and outward
        if (drng.next() < P.d('effect_drift_share', 0.7)) {
          var vx = px[i] - headCx, vy = py[i] - headCy;
          final ln = math.sqrt(vx * vx + vy * vy);
          vy = vy.abs() + 0.5 * ln;
          hh = hdg(vx, vy) + drng.normal() * 18;
        }
      }
      heading[i] = nearestH(hh % 360);
      pose[i] = ps;
    }
    // --- palettes, sizes, groups
    final (lipMask, lipCol) = user.accent ? lipAccent() : (null, null);
    final accentCol = lipCol ?? (user.accent ? f.accentRgb8 : null);
    final gj = st.groupsJson;
    final groups = <String, PaletteGroup>{
      'ink': PaletteGroup.fromJson(gj['ink']!),
      'shirt': PaletteGroup.fromJson(gj['shirt']!),
      'colour': PaletteGroup.fromJson(gj['colour']!),
    };
    if (accentCol != null) {
      final r = accentCol[0], gg = accentCol[1], b = accentCol[2];
      final ink = gj['ink']!;
      groups['accent'] = PaletteGroup.fromJson({
        'top': [[r, gg, b, 4], [r * 0.82, gg * 0.82, b * 0.82, 2], [math.min(255, r * 1.1), math.min(255, gg * 1.1), math.min(255, b * 1.1), 2]],
        'bottom': [[r * 0.7, gg * 0.7, b * 0.7, 3], [26, 26, 30, 1]],
        'skin': ink['skin'], 'hair': ink['hair'],
        'shoes': [[r * 0.6, gg * 0.6, b * 0.6, 2], [24, 24, 26, 2]],
      });
    }
    Uint8List? accMask;
    if (accentCol != null) {
      final am = lipMask ?? f.accent;
      if (any(am)) accMask = dilate(am, w, h, math.max(1, (0.15 * hPx).toInt()));
    }
    final sb = SceneBuilder(atlas);
    final shirtShare = P.d('shirt_share', 0.10), colourShare = P.d('colour_share', 0.06);
    final darkK = (P.m['ink_only_kinds'] as List?)?.cast<String>().toSet() ?? {'lid', 'iris', 'lip_line', 'nostril'};
    final sz = P.d('size_sigma', 0.07), fineS = P.d('fine_scale', 0.92), featS = P.d('feature_scale', 1.0);
    final suffix = P.m['feature_group_suffix'] as String?;
    for (var i = 0; i < nAll; i++) {
      final xi = px[i].toInt(), yi = py[i].toInt(), ii = yi * w + xi;
      var hs = hPx / A * math.exp(rng.normal() * sz);
      if (lineM[ii] > 0.6) hs *= fineS;
      final inZone = zone[ii] > 0.5;
      if (inZone) hs *= featS;
      if (es != 1.0 && eyez[ii] > 0.5) hs *= es / math.max(featS, 1e-3);
      final u = prng.next();
      var gname = u < shirtShare ? 'shirt' : (u < shirtShare + colourShare ? 'colour' : 'ink');
      if (accMask != null && accMask[ii] != 0 && prng.next() < P.d('accent_purity', 0.9)) gname = 'accent';
      if (i < nc && darkK.contains(ck[i]) && gname != 'accent') gname = 'ink';
      final shadowName = (inZone && suffix != null) ? '$gname$suffix' : gname;
      final body = bodyList[rng.nextInt(bodyList.length)];
      final key = '$body|${pose[i]}|${heading[i].round() % 360}';
      final aid = assetBy[key] ?? assetBy['$body|walk_a|${heading[i].round() % 360}'] ?? 0;
      final gi = groupIndex(gname == 'shirt' ? 'shirt' : gname);
      sb.add(aid, px[i] / A, py[i] / A, hs, gi < 0 ? gInk : gi, groups[gname]!, prng, null, rng.next(), st, false,
          shadowK: st.shadowScaleFor(shadowName, false), jitter: 5.0);
    }
    Prof.mark('ae.scene');
    _strays(sb, atlas, groups, srng, assetBy, bodyList, hav, hdg);
    return AerialResult(sb.build(st), fxList, nc);
  }

  (List<int>, List<(double, double)>, List<int>) _disperse(
      List<double> px, List<double> py, List<bool> protect, Map<String, dynamic> e, Rng rng) {
    final a0 = (e['dir'] as double) * math.pi / 180;
    final u0x = math.cos(a0), u0y = math.sin(a0);
    final amt = (e['amount'] as double).clamp(0.0, 1.0);
    final ex = e['ex'] as double, ey = e['ey'] as double;
    final half = 26 + 30 * amt;
    final rEdge = math.sqrt((ex - headCx) * (ex - headCx) + (ey - headCy) * (ey - headCy));
    final depth = (0.6 + 1.6 * amt) * iod;
    final rel = <int>[];
    final relDin = <double>[];
    for (var i = 0; i < px.length; i++) {
      if (protect[i]) continue;
      final vx = px[i] - headCx, vy = py[i] - headCy;
      final r = math.sqrt(vx * vx + vy * vy) + 1e-9;
      final ang = math.acos(((vx * u0x + vy * u0y) / r).clamp(-1.0, 1.0)) * 180 / math.pi;
      final wAng = math.pow((1 - ang / half).clamp(0.0, 1.0), 0.7).toDouble();
      final dIn = rEdge - r;
      final wDep = (1 - dIn / depth).clamp(0.0, 1.0) * (dIn > -0.5 * iod ? 1 : 0);
      final p = (0.35 + 0.75 * amt).clamp(0.0, 1.0) * wAng * math.pow(wDep, 0.9);
      if (rng.next() < p) {
        rel.add(i);
        relDin.add(dIn);
      }
    }
    if (rel.isEmpty) return (<int>[], <(double, double)>[], <int>[]);
    final relSet = rel.toSet();
    final dmin = 0.55 * hPx;
    // grid of the figures that stay
    final cell = <int, List<int>>{};
    int key(double x, double y) => (x / dmin).floor() * 100003 + (y / dmin).floor();
    for (var i = 0; i < px.length; i++) {
      if (!relSet.contains(i)) cell.putIfAbsent(key(px[i], py[i]), () => []).add(i);
    }
    final placedX = <double>[], placedY = <double>[];
    final placedCell = <int, List<int>>{};
    bool near(double x, double y) {
      final gx = (x / dmin).floor(), gy = (y / dmin).floor();
      for (var a = gx - 1; a <= gx + 1; a++) {
        for (var b = gy - 1; b <= gy + 1; b++) {
          for (final j in cell[a * 100003 + b] ?? const <int>[]) {
            if (math.pow(px[j] - x, 2) + math.pow(py[j] - y, 2) < dmin * dmin) return true;
          }
          for (final j in placedCell[a * 100003 + b] ?? const <int>[]) {
            if (math.pow(placedX[j] - x, 2) + math.pow(placedY[j] - y, 2) < dmin * dmin) return true;
          }
        }
      }
      return false;
    }

    final reach = (1.0 + 2.4 * amt) * iod;
    final keepRel = <int>[];
    final keepDir = <(double, double)>[];
    final newX = <int, double>{}, newY = <int, double>{};
    for (var k = 0; k < rel.length; k++) {
      final i = rel[k];
      final vx = px[i] - headCx, vy = py[i] - headCy;
      final r = math.sqrt(vx * vx + vy * vy) + 1e-9;
      var dx = 0.55 * vx / r + 0.45 * u0x, dy = 0.55 * vy / r + 0.45 * u0y;
      final dl = math.sqrt(dx * dx + dy * dy);
      dx /= dl;
      dy /= dl;
      var s = reach * (-math.log(1 - 0.93 * rng.next())) / 2.2 * (1 - 0.5 * (relDin[k] / depth).clamp(0.0, 1.0));
      s += 0.4 * hPx;
      final lat = rng.normal() * 0.25 * (0.3 * hPx + 0.35 * s);
      final qx = px[i] + dx * s - dy * lat, qy = py[i] + dy * s + dx * lat;
      if (qx < 3 || qx > w - 3 || qy < 3 || qy > h - 3 || near(qx, qy)) continue;
      placedCell.putIfAbsent(key(qx, qy), () => []).add(placedX.length);
      placedX.add(qx);
      placedY.add(qy);
      keepRel.add(i);
      keepDir.add((dx, dy));
      newX[i] = qx;
      newY[i] = qy;
    }
    for (final i in keepRel) {
      px[i] = newX[i]!;
      py[i] = newY[i]!;
    }
    final keepS = keepRel.toSet();
    final drop = [for (final i in rel) if (!keepS.contains(i)) i];
    return (keepRel, keepDir, drop);
  }

  (List<double>, List<double>, List<(double, double)>) _stream(Map<String, dynamic> e, List<double> px, List<double> py, Rng rng) {
    final a0 = (e['dir'] as double) * math.pi / 180;
    final ux = math.cos(a0), uy = math.sin(a0);
    final amt = (e['amount'] as double).clamp(0.0, 1.0);
    final p0x = (e['ex'] as double) - ux * 1.2 * hPx, p0y = (e['ey'] as double) - uy * 1.2 * hPx;
    final lenR = _rayToEdge(p0x, p0y, ux, uy, 1.0);
    final p2x = p0x + ux * lenR, p2y = p0y + uy * lenR;
    final nx = -uy, ny = ux;
    final bend = (rng.next() < 0.5 ? -1 : 1) * rng.uniform(0.08, 0.2) * lenR;
    final p1x = 0.5 * (p0x + p2x) + nx * bend, p1y = 0.5 * (p0y + p2y) + ny * bend;
    final dmin = 0.5 * hPx;
    final cell = <int, List<int>>{};
    int key(double x, double y) => (x / dmin).floor() * 100003 + (y / dmin).floor();
    for (var i = 0; i < px.length; i++) {
      cell.putIfAbsent(key(px[i], py[i]), () => []).add(i);
    }
    bool near(double x, double y) {
      final gx = (x / dmin).floor(), gy = (y / dmin).floor();
      for (var a = gx - 1; a <= gx + 1; a++) {
        for (var b = gy - 1; b <= gy + 1; b++) {
          for (final j in cell[a * 100003 + b] ?? const <int>[]) {
            if (math.pow(px[j] - x, 2) + math.pow(py[j] - y, 2) < dmin * dmin) return true;
          }
        }
      }
      return false;
    }

    final ox = <double>[], oy = <double>[];
    final od = <(double, double)>[];
    var t = 0.0;
    var k = 0;
    final entry = e['stream_kind'] == 'entry';
    while (t < 1.0 && k < 400) {
      final qx = (1 - t) * (1 - t) * p0x + 2 * (1 - t) * t * p1x + t * t * p2x;
      final qy = (1 - t) * (1 - t) * p0y + 2 * (1 - t) * t * p1y + t * t * p2y;
      var dqx = 2 * (1 - t) * (p1x - p0x) + 2 * t * (p2x - p1x), dqy = 2 * (1 - t) * (p1y - p0y) + 2 * t * (p2y - p1y);
      final dl = math.max(math.sqrt(dqx * dqx + dqy * dqy), 1e-9);
      dqx /= dl;
      dqy /= dl;
      final pair = t < 0.5 && rng.next() < 0.75 * (0.6 + 0.4 * amt);
      final offs = pair ? [-0.32, 0.32] : [rng.normal() * 0.18];
      for (final o in offs) {
        final jj = o * hPx + rng.normal() * (0.12 + 0.5 * t) * hPx;
        final x = qx - dqy * jj, y = qy + dqx * jj;
        if (x < 1 || x > w - 1 || y < 1 || y > h - 1 || near(x, y)) continue;
        ox.add(x);
        oy.add(y);
        od.add(entry ? (-dqx, -dqy) : (dqx, dqy));
      }
      final step = hPx * (0.6 + 1.5 * math.pow(t, 1.5)) / (0.5 + 0.7 * amt);
      t += step / math.max(lenR, 1.0);
      k++;
    }
    return (ox, oy, od);
  }

  (Uint8List?, List<double>?) lipAccent() {
    if (f.mode != 'portrait') return (null, null);
    final mx = f.mouthX * A, my = f.mouthY * A;
    final red = Uint8List(n);
    for (var y = 0; y < h; y++) {
      for (var x = 0; x < w; x++) {
        final i = y * w + x;
        if (math.pow((x - mx) / (0.55 * iod), 2) + math.pow((y - my) / (0.30 * iod), 2) >= 1.0) continue;
        // desktop: rgb = rgb_lin ** (1/2.2) ~ the sRGB values
        final r = rgbS[i * 3], gg = rgbS[i * 3 + 1], b = rgbS[i * 3 + 2];
        final mxv = math.max(r, math.max(gg, b)), mnv = math.min(r, math.min(gg, b));
        final sat = (mxv - mnv) / math.max(mxv, 1e-4);
        if (r > gg * P.d('lip_rg', 1.9) && r > b * P.d('lip_rb', 1.7) && sat > P.d('lip_min_sat', 0.55) && r > 0.40) red[i] = 1;
      }
    }
    var redO = opening(red, w, h, 1);
    if (count(redO) < P.d('lip_min_px', 25)) return (null, null);
    final lp = lips;
    if (f.lm != null && lp != null) {
      final cheekM = Uint8List(n);
      final lipsB = Uint8List(n);
      for (var i = 0; i < n; i++) {
        final a = faceA[i].abs(), b = faceB[i];
        cheekM[i] = face[i] != 0 && a > 0.3 && a < 0.8 && b > 0.3 && b < 0.65 ? 1 : 0;
        lipsB[i] = lp[i] > 0.5 ? 1 : 0;
      }
      final nl = count(lipsB);
      if (nl < 20 || count(cheekM) < 50) return (null, null);
      final la = Float32List(n);
      for (var i = 0; i < n; i++) {
        la[i] = lab8(f.rgb8[i * 3], f.rgb8[i * 3 + 1], f.rgb8[i * 3 + 2]).$2;
        if (lipsB[i] == 0) redO[i] = 0;
      }
      final da = _pct50(la, lipsB) - _pct50(la, cheekM);
      if (count(redO) < P.d('lip_cover', 0.3) * nl || da < P.d('lip_da', 18.0)) return (null, null);
    }
    final rs = <double>[], gs = <double>[], bs = <double>[];
    for (var i = 0; i < n; i++) {
      if (redO[i] == 0) continue;
      rs.add(rgbS[i * 3] * 255);
      gs.add(rgbS[i * 3 + 1] * 255);
      bs.add(rgbS[i * 3 + 2] * 255);
    }
    double med(List<double> v) => (v..sort())[v.length ~/ 2];
    return (redO, [med(rs), med(gs), med(bs)]);
  }

  void _strays(SceneBuilder sb, AtlasMeta atlas, Map<String, PaletteGroup> groups, Rng rng, Map<String, int> assetBy,
      List<String> bodies, List<double> hav, double Function(double, double) hdg) {
    final S = (P.m['strays'] as Map?) ?? const {};
    double sd(String k, double d) => (S[k] as num?)?.toDouble() ?? d;
    final base = sd('count', 70).toInt();
    final occ0 = Uint8List(n);
    for (var i = 0; i < n; i++) {
      occ0[i] = D[i] > 0.05 ? 1 : 0;
    }
    final occupied = dilate(occ0, w, h, math.max(1, (0.8 * hPx).toInt()));
    final dist = edt(dilate(subj, w, h, 2), w, h);
    final wts = Float64List(n);
    var tot = 0.0;
    final fo = sd('falloff', 0.22), boost = sd('dissolve_boost', 2.5);
    final mxv = (0.02 * h).toInt(), mxh = (0.02 * w).toInt();
    for (var y = 0; y < h; y++) {
      for (var x = 0; x < w; x++) {
        final i = y * w + x;
        var v = occupied[i] != 0 ? 0.0 : math.exp(-dist[i] / A / fo);
        if (y < mxv || y >= h - mxv || x < mxh || x >= w - mxh) v = 0;
        v += boost * (1 - dissolve[i]) * (dissolve[i] > 0 ? 1 : 0) * subj[i];
        tot += v;
        wts[i] = tot;
      }
    }
    if (tot <= 0) return;
    double nearestH(double hh) {
      var best = hav[0];
      var bd = 1e9;
      for (final a in hav) {
        final d = ((hh - a + 180) % 360 - 180).abs();
        if (d < bd) {
          bd = d;
          best = a;
        }
      }
      return best;
    }

    const poses = ['walk_a', 'walk_b', 'walk_c', 'walk_d', 'stand_a', 'stand_b', 'run_a', 'run_b', 'wave'];
    const pw = [3.0, 3.0, 3.0, 3.0, 1.5, 1.5, 1.0, 1.0, 0.3];
    final pwt = pw.reduce((a, b) => a + b);
    for (var c = 0; c < base; c++) {
      final u = rng.next() * tot;
      var lo = 0, hi = n - 1;
      while (lo < hi) {
        final mid = (lo + hi) >> 1;
        if (wts[mid] < u) {
          lo = mid + 1;
        } else {
          hi = mid;
        }
      }
      final x = lo % w + rng.next(), y = lo ~/ w + rng.next();
      final k = rng.next() > sd('group_share', 0.18) ? 1 : 2 + rng.nextInt(2);
      final hd = rng.uniform(0, 360);
      for (var j = 0; j < k; j++) {
        final qx = (x + j * 0.55 * hPx * math.cos((hd + 90) * math.pi / 180)).clamp(0.0, w - 1.0);
        final qy = (y + j * 0.3 * hPx * rng.normal()).clamp(0.0, h - 1.0);
        final hh = nearestH((hd + rng.normal() * 10) % 360);
        var uu = rng.next() * pwt;
        var ps = poses.last;
        for (var q = 0; q < poses.length; q++) {
          uu -= pw[q];
          if (uu <= 0) {
            ps = poses[q];
            break;
          }
        }
        final body = bodies[rng.nextInt(bodies.length)];
        final gname = rng.next() < sd('colour_share', 0.25) ? 'colour' : 'ink';
        final aid = assetBy['$body|$ps|${hh.round() % 360}'] ?? assetBy['$body|walk_a|${hh.round() % 360}'] ?? 0;
        final hs = hPx / A * math.exp(rng.normal() * 0.07);
        sb.add(aid, qx / A, qy / A, hs, groupIndex(gname), groups[gname]!, rng, null, rng.next(), st, true,
            shadowK: 1.0, jitter: 5.0);
      }
    }
  }
}

/// Build the aerial-crowd scene for [f] (the analysis of the photo at this style's framing).
AerialResult buildAerialScene(Fields f, Style st, AtlasMeta atlas, UserSettings user) =>
    _Aerial(f, st, user).build(atlas);

/// The effect settings with defaults filled in (for the UI).
Map<String, dynamic> resolveAerialEffects(Map<String, dynamic>? eff) => _Aerial.resolveEffects(eff);

/// Debug access to the drawing map (host tests).
(Float32List, List<List<double>>) aerialDrawingDebug(Fields f, Style st, UserSettings user) {
  final a = _Aerial(f, st, user)..drawingMap(Rng(user.seed + 11));
  return (a.D, [for (final c in a.chains) [...c.p.x, double.nan, ...c.p.y]]);
}

