// Area corrections and whole-portrait sharpness (port of crowd_art/analysis/corrections.py).
//
// A correction is the same JSON record as on the desktop:
//   {"kind": "adjust", "adjust": {"gamma": 1.3, "density": 0.8, ...}, "strokes": [[x0,y0,x1,y1,r,add], ...]}
//   kinds: adjust | redraw | fill | remove
// Strokes are brush segments in canvas units (long edge = 1). add = 1 paints, 0 erases, 2 / 3 are
// end-of-stroke markers (2 also fills what that stroke newly enclosed, gaps up to twice the brush
// diameter bridged; holes that existed before stay open).
import 'dart:math' as math;
import 'dart:typed_data';

import 'raster.dart';
import 'style.dart';

const endFill = 2, endOnly = 3;
const _feather = 0.005; // canvas units: inward feather of the area edge
const _contrastSigma = 0.010; // canvas units: scale of "local" contrast
const _fillRing = 0.03; // canvas units: neighbourhood a fill takes its tone from

/// Allowed range of each adjust control (1.0 = unchanged): the same ranges as the desktop.
const adjustRanges = {
  'gamma': (0.3, 3.0),
  'contrast': (0.5, 2.0),
  'density': (0.4, 1.8),
  'size': (0.6, 1.6),
  'sharpness': (0.0, 2.0),
};

/// Incremental stroke rasteriser into a 0/1 mask (modified in place); the app's selection overlay and
/// the engine use this same code, so what is shown selected is what gets edited.
class StrokeRaster {
  final Uint8List m;
  final int w, h;
  final double A;
  Uint8List? _snap, _group;
  double _r = 0;
  StrokeRaster(this.m, this.w, this.h) : A = math.max(w, h).toDouble();

  void add(List<num> s) {
    final kind = s.length == 6 ? s[5].toInt() : 1;
    if (kind == endFill || kind == endOnly) {
      if (kind == endFill && _snap != null && any(_group!)) _fill();
      _snap = _group = null;
      _r = 0;
      return;
    }
    if (_snap == null) {
      _snap = Uint8List.fromList(m);
      _group = Uint8List(w * h);
    }
    final v = kind == 0 ? 0 : 1;
    final x0 = s[0] * A, y0 = s[1] * A, x1 = s[2] * A, y1 = s[3] * A, r = math.max(0.5, s[4] * A);
    _capsule(m, x0, y0, x1, y1, r, v);
    if (v == 1) {
      _capsule(_group!, x0, y0, x1, y1, r, 1);
      _r = math.max(_r, r);
    }
  }

  void _capsule(Uint8List t, double x0, double y0, double x1, double y1, double r, int v) {
    final minX = math.max(0, (math.min(x0, x1) - r).floor()), maxX = math.min(w - 1, (math.max(x0, x1) + r).ceil());
    final minY = math.max(0, (math.min(y0, y1) - r).floor()), maxY = math.min(h - 1, (math.max(y0, y1) + r).ceil());
    final dx = x1 - x0, dy = y1 - y0, l2 = dx * dx + dy * dy, r2 = r * r;
    for (var y = minY; y <= maxY; y++) {
      final py = y + 0.5;
      for (var x = minX; x <= maxX; x++) {
        final px = x + 0.5;
        var u = l2 > 0 ? ((px - x0) * dx + (py - y0) * dy) / l2 : 0.0;
        u = u.clamp(0.0, 1.0);
        final ex = px - (x0 + u * dx), ey = py - (y0 + u * dy);
        if (ex * ex + ey * ey <= r2) t[y * w + x] = v;
      }
    }
  }

  void _fill() {
    final k = math.max(1, (2.0 * _r).round());
    // closing of the stroke (bridges gaps up to twice the brush diameter)
    final dg = edt(_group!, w, h);
    final dil = Uint8List(w * h);
    for (var i = 0; i < w * h; i++) {
      dil[i] = dg[i] <= k ? 1 : 0;
    }
    final dout = edt(not(dil), w, h);
    final closed = Uint8List(w * h);
    for (var i = 0; i < w * h; i++) {
      closed[i] = (m[i] != 0 || dout[i] > k) ? 1 : 0;
    }
    final fc = fillHoles(closed, w, h), fs = fillHoles(_snap!, w, h);
    final nw = Uint8List(w * h);
    var anyNew = false;
    for (var i = 0; i < w * h; i++) {
      if (fc[i] != 0 && m[i] == 0 && fs[i] == 0) {
        nw[i] = 1;
        anyNew = true;
      }
    }
    if (!anyNew) return;
    // keep enclosed regions, not the slivers the bridging adds in the bends of an open stroke
    final (lab, n) = label(nw, w, h);
    final size = labelSizes(lab, n);
    final minArea = math.pi * math.max(_r, 1.0) * math.max(_r, 1.0);
    for (var i = 0; i < w * h; i++) {
      final l = lab[i];
      if (l > 0 && size[l] > minArea) m[i] = 1;
    }
  }
}

Uint8List rasterizeStrokes(List strokes, int w, int h) {
  final m = Uint8List(w * h);
  final r = StrokeRaster(m, w, h);
  for (final s in strokes) {
    r.add((s as List).cast<num>());
  }
  return m;
}

/// Edit strength 0..1: 1 inside the area, falling to 0 at its edge (inward feather).
Float32List areaWeights(Uint8List hard, int w, int h) {
  final A = math.max(w, h);
  final out = Float32List(w * h);
  if (!any(hard)) return out;
  final dist = edt(not(hard), w, h);
  var mx = 0.0;
  for (var i = 0; i < w * h; i++) {
    if (dist[i] > mx) mx = dist[i];
  }
  final f = (0.5 * mx).clamp(1.0, math.max(1.0, _feather * A));
  for (var i = 0; i < w * h; i++) {
    out[i] = hard[i] != 0 ? (dist[i] / f).clamp(0.0, 1.0) : 0.0;
  }
  return out;
}

double _lstar(double t) {
  t = t.clamp(0.0, 1.5);
  final f = t > 0.008856 ? math.pow(t, 1 / 3).toDouble() : (903.3 * t + 16) / 116;
  return 116 * f - 16;
}

double _fromLstar(double l) {
  final f = (l + 16) / 116;
  return f > 0.2069 ? f * f * f : (116 * f - 16) / 903.3;
}

/// Validated copy of an adjust map (controls away from 1.0 only, clamped to their ranges).
Map<String, double> cleanAdjust(Map? adj) {
  final out = <String, double>{};
  for (final e in (adj ?? const {}).entries) {
    final rg = adjustRanges[e.key];
    if (rg == null) continue;
    final v = ((e.value as num).toDouble()).clamp(rg.$1, rg.$2);
    if ((v - 1.0).abs() > 1e-6) out[e.key as String] = (v * 10000).roundToDouble() / 10000;
  }
  return out;
}

class Edits {
  final int w, h;
  late final Float32List cgain, size, imp, gexp, dens, inkAdj;
  late final Uint8List fill, remove;
  bool toneAny = false, densAny = false, sizeAny = false, inkAny = false;

  Edits(List corrections, this.w, this.h) {
    final n = w * h;
    cgain = Float32List(n);
    size = Float32List(n)..fillRange(0, n, 1);
    imp = Float32List(n)..fillRange(0, n, 1);
    gexp = Float32List(n)..fillRange(0, n, 1);
    dens = Float32List(n)..fillRange(0, n, 1);
    inkAdj = Float32List(n);
    fill = Uint8List(n);
    remove = Uint8List(n);
    for (final c in corrections) {
      final m = c as Map;
      final kind = m['kind'] as String?;
      if (kind == null || kind == 'redraw') continue;
      final hard = rasterizeStrokes(m['strokes'] as List, w, h);
      if (!any(hard)) continue;
      if (kind == 'adjust') {
        addAdjust(cleanAdjust(m['adjust'] as Map?), areaWeights(hard, w, h));
      } else if (kind == 'fill') {
        for (var i = 0; i < n; i++) {
          if (hard[i] != 0) {
            fill[i] = 1;
            remove[i] = 0;
          }
        }
      } else if (kind == 'remove') {
        for (var i = 0; i < n; i++) {
          if (hard[i] != 0) {
            remove[i] = 1;
            fill[i] = 0;
          }
        }
      }
    }
  }

  bool get any_ => toneAny || densAny || sizeAny || inkAny || any(fill) || any(remove);

  /// The left panel's controls for one area (w: strength 0..1; a constant 1 for the whole canvas).
  void addAdjust(Map<String, double> adj, Float32List? wt) {
    final n = w * h;
    double W(int i) => wt == null ? 1.0 : wt[i];
    final g = adj['gamma'] ?? 1.0;
    final c = adj['contrast'] ?? 1.0;
    final d = adj['density'] ?? 1.0;
    final z = adj['size'] ?? 1.0;
    final k = (adj['sharpness'] ?? 1.0) - 1.0;
    for (var i = 0; i < n; i++) {
      final x = W(i);
      if (x <= 0) continue;
      if (g != 1.0) {
        gexp[i] *= math.pow(1.0 / g, x).toDouble();
        if (g > 1.0) inkAdj[i] -= 0.5 * math.min(g - 1.0, 1.0) * x;
      }
      if (c != 1.0) cgain[i] += (c - 1.0) * x;
      if (d != 1.0) dens[i] *= math.pow(d, x).toDouble();
      if (z != 1.0) size[i] *= math.pow(z, x).toDouble();
      if (k > 0) {
        cgain[i] += 0.5 * k * x;
        size[i] *= 1.0 - 0.12 * k * x;
        imp[i] *= 1.0 + 0.25 * k * x;
        inkAdj[i] += 0.25 * k * x;
      } else if (k < 0) {
        cgain[i] += 0.5 * k * x;
        inkAdj[i] += 0.8 * k * x;
        size[i] *= 1.0 - 0.1 * k * x;
      }
    }
    if (g != 1.0 || c != 1.0 || k != 0) toneAny = true;
    if (d != 1.0) densAny = true;
    if (z != 1.0 || k != 0) sizeAny = true;
    if (g > 1.0 || k != 0) inkAny = true;
  }

  /// Dark-line threshold factor at pixel i (1 = unchanged; > 1 fewer lines).
  double inkFactor(int i) => inkAny ? 1.0 - inkAdj[i].clamp(-1.0, 0.8) : 1.0;

  /// Tone edits on the pixels of mask m (relative tone, 1 = paper).
  void tone(Float32List T, Uint8List m) {
    if (!toneAny) return;
    final n = w * h, A = math.max(w, h);
    final L = Float32List(n);
    var anyC = false;
    for (var i = 0; i < n; i++) {
      if (m[i] == 0) continue;
      L[i] = _lstar(T[i]);
      if (cgain[i] != 0) anyC = true;
    }
    Float32List? Lb;
    if (anyC) Lb = maskedBlur(L, m, w, h, _contrastSigma * A);
    for (var i = 0; i < n; i++) {
      if (m[i] == 0 || (cgain[i] == 0 && gexp[i] == 1)) continue;
      var l = L[i];
      if (Lb != null && cgain[i] != 0) l = Lb[i] + (l - Lb[i]) * math.max(1.0 + cgain[i], 0.0);
      var t = _fromLstar(l).clamp(0.02, 1.0);
      if (gexp[i] != 1) t = math.pow(t, gexp[i]).toDouble();
      T[i] = t.clamp(0.02, 1.0);
    }
  }

  /// Fill areas take the tone, group and density of the subject around them; remove areas blank.
  Uint8List fillRemove(Uint8List active, Float32List T, Uint8List group, Float32List nuFix, Float32List disp) {
    final n = w * h, A = math.max(w, h);
    var act = active;
    final add = Uint8List(n);
    var anyAdd = false;
    for (var i = 0; i < n; i++) {
      if (fill[i] != 0 && act[i] == 0) {
        add[i] = 1;
        anyAdd = true;
      }
    }
    if (anyAdd) {
      if (any(act)) {
        final ring = dilate(add, w, h, math.max(2, (_fillRing * A).round()));
        // per group of the surrounding subject: median tone and density of that group nearby
        final tones = <int, List<double>>{}, nus = <int, List<double>>{};
        for (var i = 0; i < n; i++) {
          if (ring[i] == 0 || act[i] == 0 || T[i] >= 0.97) continue;
          (tones[group[i]] ??= []).add(T[i]);
          if (!nuFix[i].isNaN) (nus[group[i]] ??= []).add(nuFix[i]);
        }
        var g = gDark;
        var best = -1;
        tones.forEach((k, v) {
          if (v.length > best) {
            best = v.length;
            g = k;
          }
        });
        double med(List<double>? v, double d) {
          if (v == null || v.isEmpty) return d;
          v.sort();
          return v[v.length ~/ 2];
        }

        final t0 = med(tones[g], 0.5), nu0 = med(nus[g], double.nan);
        final both = Uint8List(n);
        for (var i = 0; i < n; i++) {
          both[i] = (add[i] | act[i]) != 0 ? 1 : 0;
        }
        final dist = edt(not(both), w, h);
        final f = math.max(1.0, _feather * A);
        for (var i = 0; i < n; i++) {
          if (add[i] == 0) continue;
          final wv = (dist[i] / f).clamp(0.0, 1.0);
          group[i] = g;
          T[i] = 1.0 - (1.0 - t0) * wv;
          nuFix[i] = nu0.isNaN ? double.nan : nu0 * wv;
          disp[i] = 1.0;
        }
      } else {
        for (var i = 0; i < n; i++) {
          if (add[i] == 0) continue;
          T[i] = 0.5;
          group[i] = gDark;
          disp[i] = 1.0;
        }
      }
      act = Uint8List(n);
      for (var i = 0; i < n; i++) {
        act[i] = (active[i] | add[i]) != 0 ? 1 : 0;
      }
    }
    if (any(remove)) {
      if (identical(act, active)) act = Uint8List.fromList(active);
      for (var i = 0; i < n; i++) {
        if (remove[i] != 0) act[i] = 0;
      }
    }
    return act;
  }
}

/// A caption mask (canvas raster rendered by the app on the UI isolate) resampled to the target.
class CaptionMask {
  final int w, h;
  final Uint8List alpha; // 0..255
  CaptionMask(this.w, this.h, this.alpha);

  Uint8List resample(int tw, int th) {
    final out = Uint8List(tw * th);
    for (var y = 0; y < th; y++) {
      final sy = ((y + 0.5) * h / th).floor().clamp(0, h - 1);
      for (var x = 0; x < tw; x++) {
        final sx = ((x + 0.5) * w / tw).floor().clamp(0, w - 1);
        out[y * tw + x] = alpha[sy * w + sx] > 127 ? 1 : 0;
      }
    }
    return out;
  }
}
