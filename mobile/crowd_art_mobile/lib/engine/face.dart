// Face / eye localisation for framing: MediaPipe BlazeFace (short range, bundled .tflite) run
// twice (whole photo, then a face-centred crop) and the two eye keypoints refined to the
// iris (darkest blob near the keypoint). Pure Dart pre/post-processing; the model itself is run
// by the caller (lib/ml/models.dart on device), so this file is testable on the host.
import 'dart:math' as math;
import 'dart:typed_data';

import 'analysis.dart';
import 'raster.dart';

typedef BlazeRunner = Future<(Float32List regressors, Float32List scores)> Function(Float32List input);

final List<(double, double)> _anchors = () {
  final a = <(double, double)>[];
  for (final (stride, k) in const [(8, 2), (16, 6)]) {
    final fm = 128 ~/ stride;
    for (var y = 0; y < fm; y++) {
      for (var x = 0; x < fm; x++) {
        for (var i = 0; i < k; i++) {
          a.add(((x + 0.5) / fm, (y + 0.5) / fm));
        }
      }
    }
  }
  return a;
}();

/// Square crop (x0, y0, size in source px; may extend beyond the photo -> black) resampled to
/// [out] x [out] RGB float in [lo, hi] (box filter over the covered source pixels).
Float32List cropToSquare(SourceImage src, double x0, double y0, double size, int out, {double lo = -1, double hi = 1}) {
  final res = Float32List(out * out * 3);
  final step = size / out;
  final taps = math.max(1, math.min(6, step.ceil()));
  for (var oy = 0; oy < out; oy++) {
    for (var ox = 0; ox < out; ox++) {
      var r = 0.0, g = 0.0, b = 0.0;
      for (var j = 0; j < taps; j++) {
        final sy = (y0 + (oy + (j + 0.5) / taps) * step).floor();
        for (var i = 0; i < taps; i++) {
          final sx = (x0 + (ox + (i + 0.5) / taps) * step).floor();
          if (sx < 0 || sy < 0 || sx >= src.w || sy >= src.h) continue;
          final p = (sy * src.w + sx) * 3;
          r += src.rgb[p];
          g += src.rgb[p + 1];
          b += src.rgb[p + 2];
        }
      }
      final k = 1.0 / (taps * taps * 255.0);
      final o = (oy * out + ox) * 3;
      res[o] = lo + (hi - lo) * r * k;
      res[o + 1] = lo + (hi - lo) * g * k;
      res[o + 2] = lo + (hi - lo) * b * k;
    }
  }
  return res;
}

class _Det {
  final double score, cx, cy, w, h;
  final List<double> kp; // 6 x (x, y) in source px
  _Det(this.score, this.cx, this.cy, this.w, this.h, this.kp);
}

_Det? _decode(Float32List reg, Float32List cls, double x0, double y0, double size) {
  var best = -1;
  var bs = -1e9;
  for (var i = 0; i < 896; i++) {
    if (cls[i] > bs) {
      bs = cls[i];
      best = i;
    }
  }
  if (best < 0) return null;
  final score = 1 / (1 + math.exp(-bs.clamp(-80.0, 80.0)));
  final (ax, ay) = _anchors[best];
  final o = best * 16;
  double sx(double v) => x0 + v * size;
  double sy(double v) => y0 + v * size;
  final kp = <double>[];
  for (var k = 0; k < 6; k++) {
    kp.add(sx(reg[o + 4 + 2 * k] / 128 + ax));
    kp.add(sy(reg[o + 5 + 2 * k] / 128 + ay));
  }
  return _Det(
    score,
    sx(reg[o] / 128 + ax),
    sy(reg[o + 1] / 128 + ay),
    reg[o + 2] / 128 * size,
    reg[o + 3] / 128 * size,
    kp,
  );
}

/// Darkest blob (iris) near a keypoint prior: blurred luminance + quadratic distance penalty.
(double, double) refineIris(SourceImage src, double px, double py, double iod) {
  final r = math.max(3, (0.25 * iod).round());
  final x0 = math.max(0, px.round() - r), y0 = math.max(0, py.round() - r);
  final x1 = math.min(src.w, px.round() + r), y1 = math.min(src.h, py.round() + r);
  final w = x1 - x0, h = y1 - y0;
  if (w < 3 || h < 3) return (px, py);
  final g = Float32List(w * h);
  for (var y = 0; y < h; y++) {
    for (var x = 0; x < w; x++) {
      final p = ((y0 + y) * src.w + x0 + x) * 3;
      g[y * w + x] = 0.299 * src.rgb[p] + 0.587 * src.rgb[p + 1] + 0.114 * src.rgb[p + 2];
    }
  }
  final b = gaussianBlur(g, w, h, math.max(1.0, 0.045 * iod));
  var best = double.infinity;
  var bx = px, by = py;
  for (var y = 0; y < h; y++) {
    for (var x = 0; x < w; x++) {
      final dx = (x0 + x) - px, dy = (y0 + y) - py;
      final s = b[y * w + x] + 40 * (dx * dx + dy * dy) / (r * r);
      if (s < best) {
        best = s;
        bx = x0 + x + 0.0;
        by = y0 + y + 0.0;
      }
    }
  }
  return (bx, by);
}

/// Two-pass BlazeFace + iris refinement. Returns null when no face is found.
Future<FaceResult?> detectFace(SourceImage src, BlazeRunner run, {double minScore = 0.5}) async {
  final s = math.max(src.w, src.h).toDouble();
  final x0 = (src.w - s) / 2, y0 = (src.h - s) / 2;
  final (r1, c1) = await run(cropToSquare(src, x0, y0, s, 128));
  final d1 = _decode(r1, c1, x0, y0, s);
  if (d1 == null || d1.score < minScore) return null;
  final S = 2.2 * math.max(d1.w, d1.h);
  final cx0 = d1.cx - S / 2, cy0 = d1.cy - S / 2;
  final (r2, c2) = await run(cropToSquare(src, cx0, cy0, S, 128));
  final d2 = _decode(r2, c2, cx0, cy0, S);
  final d = (d2 != null && d2.score >= minScore) ? d2 : d1;
  // keypoint 0 / 1: the two eyes; order by x
  var ex1 = d.kp[0], ey1 = d.kp[1], ex2 = d.kp[2], ey2 = d.kp[3];
  if (ex1 > ex2) {
    (ex1, ex2) = (ex2, ex1);
    (ey1, ey2) = (ey2, ey1);
  }
  final iod = math.sqrt((ex2 - ex1) * (ex2 - ex1) + (ey2 - ey1) * (ey2 - ey1));
  final (lx, ly) = refineIris(src, ex1, ey1, iod);
  final (rx, ry) = refineIris(src, ex2, ey2, iod);
  return FaceResult(lx, ly, rx, ry, d.cx - d.w / 2, d.cy - d.h / 2, d.w, d.h, d.score);
}

/// Selfie multiclass input: the whole photo squashed to 256 x 256, RGB in [0, 1].
Float32List selfieInput(SourceImage src, {int size = 256}) {
  final res = Float32List(size * size * 3);
  final sx = src.w / size, sy = src.h / size;
  final tx = math.max(1, math.min(6, sx.ceil())), ty = math.max(1, math.min(6, sy.ceil()));
  for (var oy = 0; oy < size; oy++) {
    for (var ox = 0; ox < size; ox++) {
      var r = 0.0, g = 0.0, b = 0.0;
      for (var j = 0; j < ty; j++) {
        final yy = ((oy + (j + 0.5) / ty) * sy).floor().clamp(0, src.h - 1);
        for (var i = 0; i < tx; i++) {
          final xx = ((ox + (i + 0.5) / tx) * sx).floor().clamp(0, src.w - 1);
          final p = (yy * src.w + xx) * 3;
          r += src.rgb[p];
          g += src.rgb[p + 1];
          b += src.rgb[p + 2];
        }
      }
      final k = 1.0 / (tx * ty * 255.0);
      final o = (oy * size + ox) * 3;
      res[o] = r * k;
      res[o + 1] = g * k;
      res[o + 2] = b * k;
    }
  }
  return res;
}

/// Softmax of raw class scores (size*size*6) -> PartProbs.
PartProbs softmaxParts(Float32List raw, int size) {
  final p = Float32List(raw.length);
  for (var i = 0; i < size * size; i++) {
    var m = -1e30;
    for (var k = 0; k < 6; k++) {
      m = math.max(m, raw[i * 6 + k]);
    }
    var s = 0.0;
    for (var k = 0; k < 6; k++) {
      final e = math.exp(raw[i * 6 + k] - m);
      p[i * 6 + k] = e;
      s += e;
    }
    for (var k = 0; k < 6; k++) {
      p[i * 6 + k] /= s;
    }
  }
  return PartProbs(size, p);
}

/// Keypoints (x, y pairs, source px) of the best detection; exposed for the decoding test.
List<double> decodeBlazeForTest(Float32List reg, Float32List cls, double x0, double y0, double size) =>
    _decode(reg, cls, x0, y0, size)!.kp;
