// Face landmarks for the aerial style (port of crowd_art/analysis/landmarks.py): MediaPipe face mesh,
// 478 points including the irises. Pure Dart pre/post-processing; the model is run by the caller
// (lib/ml/models.dart on device), so this file is testable on the host.
import 'dart:math' as math;
import 'dart:typed_data';

import 'analysis.dart';

/// (landmarks 1434 = 478 x (x, y, z) in 256-px crop units, presence logit)
typedef MeshRunner = Future<(Float32List, double)> Function(Float32List input);

// canonical face-mesh index groups (viewer's left = subject's right)
const faceOval = [10, 338, 297, 332, 284, 251, 389, 356, 454, 323, 361, 288, 397, 365, 379, 378, 400, 377, 152,
  148, 176, 149, 150, 136, 172, 58, 132, 93, 234, 127, 162, 21, 54, 103, 67, 109];
const eyeLUp = [33, 246, 161, 160, 159, 158, 157, 173, 133];
const eyeLLo = [33, 7, 163, 144, 145, 153, 154, 155, 133];
const eyeRUp = [263, 466, 388, 387, 386, 385, 384, 398, 362];
const eyeRLo = [263, 249, 390, 373, 374, 380, 381, 382, 362];
const irisL = [468, 469, 470, 471, 472];
const irisR = [473, 474, 475, 476, 477];
const browLUp = [70, 63, 105, 66, 107];
const browLLo = [46, 53, 52, 65, 55];
const browRUp = [300, 293, 334, 296, 336];
const browRLo = [276, 283, 282, 295, 285];
const lipUpOut = [61, 185, 40, 39, 37, 0, 267, 269, 270, 409, 291];
const lipLoOut = [61, 146, 91, 181, 84, 17, 314, 405, 321, 375, 291];
const lipUpIn = [78, 191, 80, 81, 82, 13, 312, 311, 310, 415, 308];
const lipLoIn = [78, 95, 88, 178, 87, 14, 317, 402, 318, 324, 308];
const noseTip = 1, subnasale = 2, alaL = 98, alaR = 327, chinIdx = 152;
const noseBase = [98, 97, 2, 326, 327];
const noseSideL = [193, 245, 188, 174, 236, 198, 209, 49, 48, 64, 98];
const noseSideR = [417, 465, 412, 399, 456, 420, 429, 279, 278, 294, 327];
const eyeCornerPerIod = 1.36;

/// Rotated square crop of [side] source px centred at (cx, cy), resampled to 256 x 256 RGB in [0, 1]
/// (bilinear, border replicate). Returns the crop and the crop->source affine (a, b, c, d, e, f):
/// src = (a*u + b*v + c, d*u + e*v + f).
(Float32List, List<double>) meshCrop(SourceImage src, double cx, double cy, double side, double ang) {
  final ca = math.cos(ang), sa = math.sin(ang), k = side / 256.0;
  final m = [ca * k, -sa * k, cx - 128 * k * ca + 128 * k * sa, sa * k, ca * k, cy - 128 * k * sa - 128 * k * ca];
  final out = Float32List(256 * 256 * 3);
  for (var v = 0; v < 256; v++) {
    for (var u = 0; u < 256; u++) {
      // pixel centre convention of cv2.warpAffine (dst pixel u maps through M directly)
      final sx = (m[0] * u + m[1] * v + m[2]).clamp(0.0, src.w - 1.0);
      final sy = (m[3] * u + m[4] * v + m[5]).clamp(0.0, src.h - 1.0);
      final x0 = sx.floor(), y0 = sy.floor();
      final x1 = math.min(x0 + 1, src.w - 1), y1 = math.min(y0 + 1, src.h - 1);
      final tx = sx - x0, ty = sy - y0;
      final o = (v * 256 + u) * 3;
      for (var c = 0; c < 3; c++) {
        final a = src.rgb[(y0 * src.w + x0) * 3 + c], b = src.rgb[(y0 * src.w + x1) * 3 + c];
        final cc = src.rgb[(y1 * src.w + x0) * 3 + c], d = src.rgb[(y1 * src.w + x1) * 3 + c];
        out[o + c] = ((a * (1 - tx) + b * tx) * (1 - ty) + (cc * (1 - tx) + d * tx) * ty) / 255.0;
      }
    }
  }
  return (out, m);
}

Future<(Float64List, double)> _pass(SourceImage src, MeshRunner run, double cx, double cy, double side, double ang) async {
  final (inp, m) = meshCrop(src, cx, cy, side, ang);
  final (lm, logit) = await run(inp);
  final k = side / 256.0;
  final pts = Float64List(478 * 3);
  for (var i = 0; i < 478; i++) {
    final u = lm[i * 3], v = lm[i * 3 + 1];
    pts[i * 3] = m[0] * u + m[1] * v + m[2];
    pts[i * 3 + 1] = m[3] * u + m[4] * v + m[5];
    pts[i * 3 + 2] = lm[i * 3 + 2] * k;
  }
  return (pts, 1 / (1 + math.exp(-logit)));
}

/// Two refits as the MediaPipe tracker does: a crop from the eye estimate, then crops refitted to the
/// previous landmarks. Returns ((478 x 3) source px + depth, presence probability).
Future<(Float64List, double)> detectLandmarks(SourceImage src, double elx, double ely, double erx, double ery,
    MeshRunner run) async {
  final iod = math.sqrt((erx - elx) * (erx - elx) + (ery - ely) * (ery - ely));
  var ang = math.atan2(ery - ely, erx - elx);
  final nx = -math.sin(ang), ny = math.cos(ang);
  var cx = (elx + erx) / 2 + 0.45 * iod * nx, cy = (ely + ery) / 2 + 0.45 * iod * ny;
  var (pts, score) = await _pass(src, run, cx, cy, 4.0 * iod, ang);
  for (var it = 0; it < 2; it++) {
    final e1x = pts[irisL[0] * 3], e1y = pts[irisL[0] * 3 + 1], e2x = pts[irisR[0] * 3], e2y = pts[irisR[0] * 3 + 1];
    ang = math.atan2(e2y - e1y, e2x - e1x);
    final ca = math.cos(-ang), sa = math.sin(-ang);
    var mx = 0.0, my = 0.0;
    for (var i = 0; i < 478; i++) {
      mx += pts[i * 3];
      my += pts[i * 3 + 1];
    }
    mx /= 478;
    my /= 478;
    var lo0 = 1e18, lo1 = 1e18, hi0 = -1e18, hi1 = -1e18;
    for (var i = 0; i < 478; i++) {
      final dx = pts[i * 3] - mx, dy = pts[i * 3 + 1] - my;
      // q = (p - mean) @ [[ca, sa], [-sa, ca]]
      final q0 = dx * ca - dy * sa, q1 = dx * sa + dy * ca;
      lo0 = math.min(lo0, q0);
      lo1 = math.min(lo1, q1);
      hi0 = math.max(hi0, q0);
      hi1 = math.max(hi1, q1);
    }
    final c0 = (lo0 + hi0) / 2, c1 = (lo1 + hi1) / 2;
    cx = mx + math.cos(ang) * c0 - math.sin(ang) * c1;
    cy = my + math.sin(ang) * c0 + math.cos(ang) * c1;
    final side = 1.5 * math.max(hi0 - lo0, hi1 - lo1);
    (pts, score) = await _pass(src, run, cx, cy, side, ang);
  }
  return (pts, score);
}

/// Interocular distance robust to head turn (the 3-D outer eye-corner span; the iris landmarks carry no
/// depth), never smaller than the 2-D iris distance.
double faceIod(List<double> p) {
  double d2(int a, int b) => math.sqrt(math.pow(p[a * 3] - p[b * 3], 2) + math.pow(p[a * 3 + 1] - p[b * 3 + 1], 2));
  final iris = d2(irisL[0], irisR[0]);
  final d3 = math.sqrt(math.pow(p[33 * 3] - p[263 * 3], 2) + math.pow(p[33 * 3 + 1] - p[263 * 3 + 1], 2) +
          math.pow(p[33 * 3 + 2] - p[263 * 3 + 2], 2)) /
      eyeCornerPerIod;
  return math.max(iris, d3);
}
