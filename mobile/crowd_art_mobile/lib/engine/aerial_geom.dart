// Raster geometry for the aerial engine (ports of the cv2 / scipy helpers used by
// crowd_art/sampling/aerial.py): soft polylines, filled polygons and discs, disk-shaped grow / shrink of
// masks, grey closing, Catmull-Rom smoothing, contour tracing and the Lab colour space.
import 'dart:math' as math;
import 'dart:typed_data';

import 'color.dart';
import 'raster.dart';

class Pts {
  final Float64List x, y;
  Pts(this.x, this.y);
  int get length => x.length;
  factory Pts.of(List<double> xs, List<double> ys) => Pts(Float64List.fromList(xs), Float64List.fromList(ys));
  factory Pts.idx(Float32List lm, List<int> idx) {
    final x = Float64List(idx.length), y = Float64List(idx.length);
    for (var i = 0; i < idx.length; i++) {
      x[i] = lm[idx[i] * 2];
      y[i] = lm[idx[i] * 2 + 1];
    }
    return Pts(x, y);
  }
  Pts sub(int a, [int? b]) => Pts(Float64List.sublistView(x, a, b ?? length), Float64List.sublistView(y, a, b ?? length));
  Pts reversed() => Pts(Float64List.fromList(x.reversed.toList()), Float64List.fromList(y.reversed.toList()));
  Pts concat(Pts o) => Pts(Float64List.fromList([...x, ...o.x]), Float64List.fromList([...y, ...o.y]));
  Pts shift(double dx, double dy) =>
      Pts(Float64List.fromList([for (final v in x) v + dx]), Float64List.fromList([for (final v in y) v + dy]));
  (double, double) mean() {
    var mx = 0.0, my = 0.0;
    for (var i = 0; i < length; i++) {
      mx += x[i];
      my += y[i];
    }
    return (mx / length, my / length);
  }
}

/// Catmull-Rom densification (n samples per segment), as aerial._smooth.
Pts smoothPts(Pts p, [int n = 5]) {
  final m = p.length;
  if (m < 3) return p;
  final qx = [p.x[0], ...p.x, p.x[m - 1]], qy = [p.y[0], ...p.y, p.y[m - 1]];
  final ox = <double>[], oy = <double>[];
  for (var i = 1; i < qx.length - 2; i++) {
    for (var s = 0; s < n; s++) {
      final t = s / n, t2 = t * t, t3 = t2 * t;
      double f(List<double> q) =>
          0.5 *
          ((2 * q[i]) + (-q[i - 1] + q[i + 1]) * t + (2 * q[i - 1] - 5 * q[i] + 4 * q[i + 1] - q[i + 2]) * t2 +
              (-q[i - 1] + 3 * q[i] - 3 * q[i + 1] + q[i + 2]) * t3);
      ox.add(f(qx));
      oy.add(f(qy));
    }
  }
  ox.add(p.x[m - 1]);
  oy.add(p.y[m - 1]);
  return Pts.of(ox, oy);
}

class Geo {
  final int w, h;
  Geo(this.w, this.h);
  int get n => w * h;

  /// Antialiased polyline of the given width (cv2.polylines thickness = max(1, round(width)), LINE_AA).
  Float32List polyline(Pts p, double width) => polylineInto(Float32List(n), p, width);

  /// Max-combines the polyline into [out] (no allocation).
  Float32List polylineInto(Float32List out, Pts p, double width) {
    final half = math.max(1, width.round()) / 2.0;
    for (var k = 0; k + 1 < p.length; k++) {
      final ax = p.x[k], ay = p.y[k], bx = p.x[k + 1], by = p.y[k + 1];
      final x0 = math.max(0, (math.min(ax, bx) - half - 1).floor()), x1 = math.min(w - 1, (math.max(ax, bx) + half + 1).ceil());
      final y0 = math.max(0, (math.min(ay, by) - half - 1).floor()), y1 = math.min(h - 1, (math.max(ay, by) + half + 1).ceil());
      final dx = bx - ax, dy = by - ay, l2 = dx * dx + dy * dy;
      for (var y = y0; y <= y1; y++) {
        for (var x = x0; x <= x1; x++) {
          final px = x + 0.0, py = y + 0.0;
          var t = l2 > 0 ? ((px - ax) * dx + (py - ay) * dy) / l2 : 0.0;
          t = t.clamp(0.0, 1.0);
          final ex = px - (ax + t * dx), ey = py - (ay + t * dy);
          final v = (half + 0.5 - math.sqrt(ex * ex + ey * ey)).clamp(0.0, 1.0);
          final i = y * w + x;
          if (v > out[i]) out[i] = v;
        }
      }
    }
    return out;
  }

  /// Filled polygon (even-odd at pixel centres, then a 1-px soft edge from the outline).
  Float32List fillPoly(Pts p) {
    final out = Float32List(n);
    final m = p.length;
    if (m < 3) return out;
    var ymin = double.infinity, ymax = -double.infinity;
    for (var i = 0; i < m; i++) {
      ymin = math.min(ymin, p.y[i]);
      ymax = math.max(ymax, p.y[i]);
    }
    final xs = <double>[];
    for (var y = math.max(0, ymin.floor()); y <= math.min(h - 1, ymax.ceil()); y++) {
      final yc = y + 0.0;
      xs.clear();
      for (var i = 0; i < m; i++) {
        final j = (i + 1) % m;
        final y1 = p.y[i], y2 = p.y[j];
        if ((y1 <= yc && y2 > yc) || (y2 <= yc && y1 > yc)) {
          xs.add(p.x[i] + (yc - y1) / (y2 - y1) * (p.x[j] - p.x[i]));
        }
      }
      xs.sort();
      for (var k = 0; k + 1 < xs.length; k += 2) {
        final a = math.max(0, xs[k].ceil()), b = math.min(w - 1, xs[k + 1].floor());
        for (var x = a; x <= b; x++) {
          out[y * w + x] = 1;
        }
      }
    }
    final edge = polyline(p.concat(p.sub(0, 1)), 1);
    for (var i = 0; i < n; i++) {
      if (edge[i] > out[i]) out[i] = math.max(out[i], 0.5 * edge[i]);
    }
    return out;
  }

  Float32List disc(double cx, double cy, double r) {
    final out = Float32List(n);
    final x0 = math.max(0, (cx - r - 1).floor()), x1 = math.min(w - 1, (cx + r + 1).ceil());
    final y0 = math.max(0, (cy - r - 1).floor()), y1 = math.min(h - 1, (cy + r + 1).ceil());
    for (var y = y0; y <= y1; y++) {
      for (var x = x0; x <= x1; x++) {
        out[y * w + x] = (math.max(r, 1) + 0.5 - math.sqrt((x - cx) * (x - cx) + (y - cy) * (y - cy))).clamp(0.0, 1.0);
      }
    }
    return out;
  }

  (int, int, int, int)? _bbox(Float32List m, double thr, int pad) {
    var x0 = w, y0 = h, x1 = -1, y1 = -1;
    for (var y = 0; y < h; y++) {
      final o = y * w;
      for (var x = 0; x < w; x++) {
        if (m[o + x] > thr) {
          if (x < x0) x0 = x;
          if (x > x1) x1 = x;
          if (y < y0) y0 = y;
          if (y > y1) y1 = y;
        }
      }
    }
    if (x1 < 0) return null;
    return (math.max(0, x0 - pad), math.max(0, y0 - pad), math.min(w - 1, x1 + pad), math.min(h - 1, y1 + pad));
  }

  /// cv2.dilate with an elliptical (2px+1) kernel, computed on the mask's bounding box. Small radii take
  /// the exact grey max over the disk; larger ones dilate the (m > 0.5) shape with a distance transform.
  Float32List grow(Float32List m, int px) {
    if (px <= 0) return Float32List.fromList(m);
    final bb = _bbox(m, 1e-6, px + 2);
    final out = Float32List(n);
    if (bb == null) return out;
    final (x0, y0, x1, y1) = bb;
    final cw = x1 - x0 + 1, ch = y1 - y0 + 1;
    if (px > 3) {
      final feat = Uint8List(cw * ch);
      for (var y = 0; y < ch; y++) {
        for (var x = 0; x < cw; x++) {
          feat[y * cw + x] = m[(y + y0) * w + x + x0] > 0.5 ? 1 : 0;
        }
      }
      final d = edt(feat, cw, ch);
      for (var y = 0; y < ch; y++) {
        for (var x = 0; x < cw; x++) {
          final v = (px + 0.5 - d[y * cw + x]).clamp(0.0, 1.0);
          final i = (y + y0) * w + x + x0;
          out[i] = math.max(v, m[i]);
        }
      }
      return out;
    }
    final res = Float32List(cw * ch);
    for (var y = 0; y < ch; y++) {
      for (var x = 0; x < cw; x++) {
        var v = 0.0;
        for (var dy = -px; dy <= px; dy++) {
          final yy = y + dy;
          if (yy < 0 || yy >= ch) continue;
          final r = math.sqrt(math.max(0, px * px - dy * dy)).floor();
          for (var dx = -r; dx <= r; dx++) {
            final xx = x + dx;
            if (xx < 0 || xx >= cw) continue;
            final c = m[(yy + y0) * w + xx + x0];
            if (c > v) v = c;
          }
        }
        res[y * cw + x] = v;
      }
    }
    for (var y = 0; y < ch; y++) {
      for (var x = 0; x < cw; x++) {
        out[(y + y0) * w + x + x0] = res[y * cw + x];
      }
    }
    return out;
  }

  /// cv2.erode with an elliptical kernel (1 - grow of the inverse), on the mask's bounding box.
  Float32List shrink(Float32List m, int px) {
    if (px <= 0) return Float32List.fromList(m);
    final bb = _bbox(m, 1e-6, 1);
    final out = Float32List(n);
    if (bb == null) return out;
    final (x0, y0, x1, y1) = bb;
    final pad = px + 2;
    final cw = x1 - x0 + 1 + 2 * pad, ch = y1 - y0 + 1 + 2 * pad;
    final ox = x0 - pad, oy = y0 - pad;
    final crop = Float32List(cw * ch);
    for (var y = 0; y < ch; y++) {
      for (var x = 0; x < cw; x++) {
        final sx = x + ox, sy = y + oy;
        crop[y * cw + x] = (sx < 0 || sy < 0 || sx >= w || sy >= h) ? 1.0 : 1 - m[sy * w + sx];
      }
    }
    final g = Geo(cw, ch).grow(crop, px);
    for (var y = y0; y <= y1; y++) {
      for (var x = x0; x <= x1; x++) {
        out[y * w + x] = 1 - g[(y - oy) * cw + (x - ox)];
      }
    }
    return out;
  }

  /// Grey closing with a square window (2r+1): max filter then min filter (van Herk / Gil-Werman,
  /// linear time whatever the window).
  Float32List greyClose(Float32List src, int r) => _rank(_rank(src, r, true), r, false);

  Float32List _rank(Float32List src, int r, bool isMax) {
    final tmp = Float32List(n), out = Float32List(n);
    final k = 2 * r + 1;
    void line(Float32List a, Float32List b, int len, int off, int stride) {
      final m = len + 2 * r;
      final pad = ((m + k - 1) ~/ k) * k;
      final f = Float64List(pad), gg = Float64List(pad), hh = Float64List(pad);
      for (var i = 0; i < pad; i++) {
        final j = (i - r).clamp(0, len - 1);
        f[i] = i < m ? a[off + j * stride] : f[m - 1];
      }
      for (var s = 0; s < pad; s += k) {
        gg[s] = f[s];
        for (var i = s + 1; i < s + k; i++) {
          gg[i] = isMax ? math.max(gg[i - 1], f[i]) : math.min(gg[i - 1], f[i]);
        }
        hh[s + k - 1] = f[s + k - 1];
        for (var i = s + k - 2; i >= s; i--) {
          hh[i] = isMax ? math.max(hh[i + 1], f[i]) : math.min(hh[i + 1], f[i]);
        }
      }
      for (var x = 0; x < len; x++) {
        final a1 = hh[x], b1 = gg[x + k - 1];
        b[off + x * stride] = isMax ? math.max(a1, b1) : math.min(a1, b1);
      }
    }

    for (var y = 0; y < h; y++) {
      line(src, tmp, w, y * w, 1);
    }
    for (var x = 0; x < w; x++) {
      line(tmp, out, h, x, w);
    }
    return out;
  }

  /// Outer boundaries of the connected components of [m] (Moore-neighbour tracing, 8-connected), each
  /// as an ordered closed list of pixel coordinates (cv2.findContours RETR_EXTERNAL, CHAIN_APPROX_NONE).
  List<Pts> contours(Uint8List m, {int minLen = 20}) {
    final (lab, nl) = label(m, w, h, eight: true);
    final seen = Uint8List(nl + 1);
    final out = <Pts>[];
    const dxs = [1, 1, 0, -1, -1, -1, 0, 1], dys = [0, 1, 1, 1, 0, -1, -1, -1];
    for (var y = 0; y < h; y++) {
      for (var x = 0; x < w; x++) {
        final l = lab[y * w + x];
        if (l == 0 || seen[l] != 0) continue;
        seen[l] = 1;
        // start: topmost-leftmost pixel of this component (raster order guarantees it)
        final xs = <double>[x + 0.0], ys = <double>[y + 0.0];
        var cx = x, cy = y, dir = 7;
        final sx = x, sy = y;
        var steps = 0;
        while (steps < 4 * (w + h) * 8) {
          var found = false;
          final start = (dir + 6) % 8; // begin searching from the backtrack direction
          for (var k = 0; k < 8; k++) {
            final d = (start + k) % 8;
            final nx = cx + dxs[d], ny = cy + dys[d];
            if (nx >= 0 && ny >= 0 && nx < w && ny < h && lab[ny * w + nx] == l) {
              cx = nx;
              cy = ny;
              dir = d;
              found = true;
              break;
            }
          }
          if (!found) break;
          if (cx == sx && cy == sy) break;
          xs.add(cx + 0.0);
          ys.add(cy + 0.0);
          steps++;
        }
        if (xs.length >= minLen) out.add(Pts.of(xs, ys));
      }
    }
    return out;
  }
}

/// sRGB8 -> OpenCV 8-bit Lab (L in 0..255, a and b offset by 128), as cv2.COLOR_RGB2LAB on uint8.
(double, double, double) lab8(int r, int g, int b) {
  final rl = srgb8ToLinearLut[r], gl = srgb8ToLinearLut[g], bl = srgb8ToLinearLut[b];
  final x = (0.412453 * rl + 0.357580 * gl + 0.180423 * bl) / 0.950456;
  final y = 0.212671 * rl + 0.715160 * gl + 0.072169 * bl;
  final z = (0.019334 * rl + 0.119193 * gl + 0.950227 * bl) / 1.088754;
  double f(double t) => t > 0.008856 ? math.pow(t, 1 / 3).toDouble() : 7.787 * t + 16 / 116;
  final L = y > 0.008856 ? 116 * math.pow(y, 1 / 3) - 16 : 903.3 * y;
  final a = 500 * (f(x) - f(y)) + 128, bb = 200 * (f(y) - f(z)) + 128;
  return (L * 255 / 100, a, bb);
}
