// Source analysis (port of crowd_art/analysis/source.py, segmentation path): eye-based
// framing, part masks from the on-device selfie multiclass model, garment accent, local
// illumination and importance fields. All fields are rasters in canvas space at
// `analysisLong` px on the canvas' long edge. They steer placement only; the renderer never
// receives them, so no photo pixel can reach the artwork.
import 'dart:math' as math;
import 'dart:typed_data';

import 'color.dart';
import 'landmarks.dart' as lmk;
import 'prof.dart';
import 'raster.dart';
import 'style.dart';

/// Decoded, upright source photo (sRGB8, 3 channels).
class SourceImage {
  final int w, h;
  final Uint8List rgb;
  SourceImage(this.w, this.h, this.rgb);
}

/// Face detection result in source pixels.
class FaceResult {
  final double elx, ely, erx, ery; // eye centres (left = smaller x)
  final double bx, by, bw, bh; // face box
  final double score;
  /// Stage 29: MediaPipe face-mesh landmarks (478 x (x, y, z), source px) when the mesh found the face.
  final List<double>? lm;
  final double lmScore;
  FaceResult(this.elx, this.ely, this.erx, this.ery, this.bx, this.by, this.bw, this.bh, this.score,
      {this.lm, this.lmScore = 0});
  FaceResult withLandmarks(List<double> pts, double s) =>
      FaceResult(elx, ely, erx, ery, bx, by, bw, bh, score, lm: pts, lmScore: s);
  Map<String, dynamic> toJson() => {
    'eye_left': [elx, ely],
    'eye_right': [erx, ery],
    'box': [bx, by, bw, bh],
    'score': score,
    if (lm != null) 'lm': lm,
    if (lm != null) 'lm_score': lmScore,
  };
  static FaceResult fromJson(Map j) {
    final l = (j['eye_left'] as List).cast<num>(), r = (j['eye_right'] as List).cast<num>();
    final b = (j['box'] as List).cast<num>();
    return FaceResult(
      l[0].toDouble(),
      l[1].toDouble(),
      r[0].toDouble(),
      r[1].toDouble(),
      b[0].toDouble(),
      b[1].toDouble(),
      b[2].toDouble(),
      b[3].toDouble(),
      (j['score'] as num).toDouble(),
      lm: j['lm'] == null ? null : (j['lm'] as List).map((v) => (v as num).toDouble()).toList(),
      lmScore: ((j['lm_score'] ?? 0) as num).toDouble(),
    );
  }
}

/// Selfie multiclass output: softmax probabilities, 256 x 256 x 6, over the whole photo
/// resized (squashed) to 256 x 256.
class PartProbs {
  static const background = 0, hair = 1, bodySkin = 2, faceSkin = 3, clothes = 4, others = 5;
  final int size;
  final Float32List p;
  PartProbs(this.size, this.p);
}

const noseIod = 0.52, mouthIod = 0.89, chinIod = 1.62;

class Fields {
  final int w, h; // canvas raster
  final String mode; // portrait | general
  final Float32List Y; // linear luminance
  final Uint8List rgb8; // canvas colour (palette decisions only)
  final Uint8List valid, subject, face, hair, clothing, accent;
  final Float32List rFace, importance;
  final double eyeLx, eyeLy, eyeRx, eyeRy, iodCanvas; // canvas units
  double mouthX = 0, mouthY = 0, chinX = 0, chinY = 0; // canvas units (portrait mode)
  /// Stage 29: face-mesh landmarks in canvas px (478 x (x, y)), aerial style only; null otherwise.
  Float32List? lm;
  final List<double>? accentRgb8;
  final Map<String, dynamic> info;
  Fields(
    this.w,
    this.h,
    this.mode,
    this.Y,
    this.rgb8,
    this.valid,
    this.subject,
    this.face,
    this.hair,
    this.clothing,
    this.accent,
    this.rFace,
    this.importance,
    this.eyeLx,
    this.eyeLy,
    this.eyeRx,
    this.eyeRy,
    this.iodCanvas,
    this.accentRgb8,
    this.info,
  );
}

class _Warp {
  // canvas px (pixel-centre) -> source px:  src = (dst - t) / s   (s = canvas px per source px)
  final double s, tx, ty;
  _Warp(this.s, this.tx, this.ty);
  double sx(double x) => (x - tx) / s;
  double sy(double y) => (y - ty) / s;
}

Fields analyze(SourceImage src, FaceResult? face, PartProbs? probs, Style style,
    {int analysisLong = 1024, List<double>? frameRect}) {
  final A = analysisLong;
  final (ex0, ex1) = style.extent;
  final wa = (ex0 * A).round(), ha = (ex1 * A).round();
  final n = wa * ha;
  final fr = style.framing;
  final info = <String, dynamic>{};
  String mode;
  _Warp warp;
  // Stage 29: the aerial style frames on the face mesh (iris centres, turn-robust face size)
  final lmSrc = (face?.lm != null && ((style.placement['aerial'] as Map?)?['landmarks'] == true)) ? face!.lm : null;
  final eLx = lmSrc != null ? lmSrc[lmk.irisL[0] * 3] : (face?.elx ?? 0);
  final eLy = lmSrc != null ? lmSrc[lmk.irisL[0] * 3 + 1] : (face?.ely ?? 0);
  final eRx = lmSrc != null ? lmSrc[lmk.irisR[0] * 3] : (face?.erx ?? 0);
  final eRy = lmSrc != null ? lmSrc[lmk.irisR[0] * 3 + 1] : (face?.ery ?? 0);
  final iodLm = lmSrc != null ? lmk.faceIod(lmSrc) : null;
  if (face != null) {
    mode = 'portrait';
    final iod = iodLm ?? math.sqrt(math.pow(eRx - eLx, 2) + math.pow(eRy - eLy, 2));
    final sCanvas = (fr['interocular_canvas'] as num).toDouble() / iod;
    final mid = [(eLx + eRx) / 2, (eLy + eRy) / 2];
    final em = dl(fr['eye_mid_canvas']);
    final t = [em[0] - sCanvas * mid[0], em[1] - sCanvas * mid[1]];
    warp = _Warp(sCanvas * A, t[0] * A, t[1] * A);
    info['framing'] = {'scale_canvas_per_src_px': sCanvas, 'translate_canvas': t, 'iod_src_px': iod};
  } else {
    mode = 'general';
    final s = math.min(ex0 * 0.9 / src.w, ex1 * 0.9 / src.h);
    final t = [(ex0 - s * src.w) / 2, (ex1 - s * src.h) / 2];
    warp = _Warp(s * A, t[0] * A, t[1] * A);
    info['framing'] = {'scale_canvas_per_src_px': s, 'translate_canvas': t};
  }
  // the automatic framing as a photo rectangle (for the Reframe screen)
  info['auto_frame_rect'] = [
    (-warp.tx / warp.s) / src.w,
    (-warp.ty / warp.s) / src.h,
    (ex0 * A / warp.s) / src.w,
    (ex1 * A / warp.s) / src.h,
  ];
  if (frameRect != null && frameRect.length == 4) {
    // Stage 29 (desktop Stage 27): the user's own framing; the rectangle (fractions of the photo) is
    // fitted into the canvas, centred. Face analysis still runs.
    final wp = math.max(frameRect[2] * src.w, 1.0), hp = math.max(frameRect[3] * src.h, 1.0);
    final s = math.min(ex0 / wp, ex1 / hp);
    final cxs = (frameRect[0] + frameRect[2] / 2) * src.w, cys = (frameRect[1] + frameRect[3] / 2) * src.h;
    final t = [ex0 / 2 - s * cxs, ex1 / 2 - s * cys];
    warp = _Warp(s * A, t[0] * A, t[1] * A);
    info['framing'] = {'scale_canvas_per_src_px': s, 'translate_canvas': t, 'manual_rect': frameRect};
    info['framing_source'] = 'manual';
  }
  // --- resample the photo into canvas space (area prefilter when shrinking)
  var sw = src.w, sh = src.h;
  var srcF = Float32List(sw * sh * 3);
  for (var i = 0; i < sw * sh * 3; i++) {
    srcF[i] = src.rgb[i].toDouble();
  }
  var pre = 1;
  final shrink = (1.0 / warp.s).floor();
  if (shrink >= 2) {
    srcF = downscaleInt(srcF, sw, sh, 3, shrink);
    sw = src.w ~/ shrink;
    sh = src.h ~/ shrink;
    pre = shrink;
  }
  final rgb8 = Uint8List(n * 3);
  final valid = Uint8List(n);
  final Y = Float32List(n);
  final grey = Float32List(n);
  final srcX = Float32List(n), srcY = Float32List(n);
  for (var y = 0; y < ha; y++) {
    for (var x = 0; x < wa; x++) {
      final i = y * wa + x;
      final sx = warp.sx(x + 0.5), sy = warp.sy(y + 0.5); // full-res source px (continuous)
      srcX[i] = sx;
      srcY[i] = sy;
      if (sx < 0 || sy < 0 || sx > src.w || sy > src.h) continue;
      valid[i] = 1;
      // bilinear in the prefiltered image
      final fx = (sx / pre - 0.5).clamp(0.0, sw - 1.0), fy = (sy / pre - 0.5).clamp(0.0, sh - 1.0);
      final x0 = fx.floor(), y0 = fy.floor();
      final x1 = math.min(x0 + 1, sw - 1), y1 = math.min(y0 + 1, sh - 1);
      final tx = fx - x0, ty = fy - y0;
      for (var c = 0; c < 3; c++) {
        final a = srcF[(y0 * sw + x0) * 3 + c], b = srcF[(y0 * sw + x1) * 3 + c];
        final cc = srcF[(y1 * sw + x0) * 3 + c], d = srcF[(y1 * sw + x1) * 3 + c];
        final v = (a * (1 - tx) + b * tx) * (1 - ty) + (cc * (1 - tx) + d * tx) * ty;
        rgb8[i * 3 + c] = v.round().clamp(0, 255);
      }
      final r = rgb8[i * 3], g = rgb8[i * 3 + 1], b = rgb8[i * 3 + 2];
      Y[i] = srgb8ToLinearLut[r] * lumaR + srgb8ToLinearLut[g] * lumaG + srgb8ToLinearLut[b] * lumaB;
      grey[i] = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0;
    }
  }
  Prof.mark('an.warp');
  srcF = Float32List(0);
  // --- part probabilities in canvas space, edge-refined with the photo (guided filter)
  final plab = Uint8List(n); // argmax class
  var subject = Uint8List(n);
  if (probs != null) {
    final S = probs.size;
    final cls = List.generate(6, (_) => Float32List(n));
    for (var i = 0; i < n; i++) {
      if (valid[i] == 0) {
        cls[0][i] = 1;
        continue;
      }
      // bilinear weights once, applied to the 6 interleaved class channels
      final fx = (srcX[i] * S / src.w - 0.5).clamp(0.0, S - 1.0), fy = (srcY[i] * S / src.h - 0.5).clamp(0.0, S - 1.0);
      final x0 = fx.floor(), y0 = fy.floor();
      final x1 = math.min(x0 + 1, S - 1), y1 = math.min(y0 + 1, S - 1);
      final tx = fx - x0, ty = fy - y0;
      final w00 = (1 - tx) * (1 - ty), w01 = tx * (1 - ty), w10 = (1 - tx) * ty, w11 = tx * ty;
      final o00 = (y0 * S + x0) * 6, o01 = (y0 * S + x1) * 6, o10 = (y1 * S + x0) * 6, o11 = (y1 * S + x1) * 6;
      final pp = probs.p;
      for (var k = 0; k < 6; k++) {
        cls[k][i] = pp[o00 + k] * w00 + pp[o01 + k] * w01 + pp[o10 + k] * w10 + pp[o11 + k] * w11;
      }
    }
    final r = math.max(2, (1.2 * math.max(src.w, src.h) / S * warp.s).round());
    final gf = guidedFilterMulti(grey, cls, wa, ha, r, 1e-3);
    for (var k = 0; k < 6; k++) {
      cls[k] = gf[k];
    }
    for (var i = 0; i < n; i++) {
      var best = 0;
      var bv = -1e9;
      for (var k = 0; k < 6; k++) {
        final v = cls[k][i];
        if (v > bv) {
          bv = v;
          best = k;
        }
      }
      plab[i] = valid[i] == 0 ? 0 : best;
      subject[i] = (valid[i] != 0 && best != PartProbs.background) ? 1 : 0;
    }
  } else {
    // no model: border-contrast subject (desktop general mode)
    final border = <double>[];
    for (var x = 0; x < wa; x++) {
      border.add(grey[x]);
      border.add(grey[(ha - 1) * wa + x]);
    }
    border.sort();
    final bm = border[border.length ~/ 2];
    for (var i = 0; i < n; i++) {
      subject[i] = (valid[i] != 0 && (grey[i] - bm).abs() * 255 > 18) ? 1 : 0;
    }
    subject = fillHoles(closing(subject, wa, ha, 3), wa, ha);
  }

  Prof.mark('an.parts');
  final zeros = Uint8List(n);
  if (mode != 'portrait') {
    final imp = _importanceGeneral(Y, subject, wa, ha);
    final lab = _labOf(rgb8, n);
    final acc = Uint8List(n);
    for (var i = 0; i < n; i++) {
      acc[i] = subject[i] != 0 && _chroma(lab, i) > 38 ? 1 : 0;
    }
    final accent = opening(acc, wa, ha, 2);
    return Fields(
      wa,
      ha,
      mode,
      Y,
      rgb8,
      valid,
      subject,
      zeros,
      zeros,
      Uint8List.fromList(subject),
      accent,
      Float32List(n),
      imp,
      0,
      0,
      0,
      0,
      0,
      count(accent) > 50 ? _medianRgb(rgb8, accent) : null,
      info,
    );
  }

  // --- subject from the model: components touching the face box (or large), small holes filled
  final fbx0 = warp.s * face!.bx + warp.tx, fby0 = warp.s * face.by + warp.ty;
  final fbx1 = fbx0 + warp.s * face.bw, fby1 = fby0 + warp.s * face.bh;
  {
    final (lab, nl) = label(subject, wa, ha);
    if (nl > 1) {
      final sizes = labelSizes(lab, nl);
      final keep = Uint8List(nl + 1);
      for (var y = math.max(0, fby0.floor()); y < math.min(ha, fby1.ceil()); y++) {
        for (var x = math.max(0, fbx0.floor()); x < math.min(wa, fbx1.ceil()); x++) {
          keep[lab[y * wa + x]] = 1;
        }
      }
      for (var l = 1; l <= nl; l++) {
        if (sizes[l] > 0.01 * n) keep[l] = 1;
      }
      for (var i = 0; i < n; i++) {
        subject[i] = (lab[i] != 0 && keep[lab[i]] != 0) ? 1 : 0;
      }
    }
    final filled = fillHoles(subject, wa, ha);
    final holes = Uint8List(n);
    for (var i = 0; i < n; i++) {
      holes[i] = filled[i] != 0 && subject[i] == 0 ? 1 : 0;
    }
    final (hl, nh) = label(holes, wa, ha);
    if (nh > 0) {
      final hs = labelSizes(hl, nh);
      for (var i = 0; i < n; i++) {
        if (hl[i] != 0 && hs[hl[i]] < 0.0005 * n) subject[i] = 1;
      }
    }
  }

  Prof.mark('an.subject');
  // --- face geometry in canvas px
  final elcx = warp.s * eLx + warp.tx, elcy = warp.s * eLy + warp.ty;
  final ercx = warp.s * eRx + warp.tx, ercy = warp.s * eRy + warp.ty;
  final iod2 = math.sqrt(math.pow(ercx - elcx, 2) + math.pow(ercy - elcy, 2));
  final iod = iodLm != null ? iodLm * warp.s : iod2;      // the face scale, not a foreshortened eye gap
  final midx = (elcx + ercx) / 2, midy = (elcy + ercy) / 2;
  final ux = (ercx - elcx) / iod2, uy = (ercy - elcy) / iod2;
  var nx = -uy, ny = ux;
  if (ny < 0) {
    nx = -nx;
    ny = -ny;
  }
  final noseX = midx + noseIod * iod * nx, noseY = midy + noseIod * iod * ny;
  var mouthX = midx + mouthIod * iod * nx, mouthY = midy + mouthIod * iod * ny;
  Float32List? lmC;
  if (lmSrc != null) {
    lmC = Float32List(478 * 2);
    for (var i = 0; i < 478; i++) {
      lmC[i * 2] = warp.s * lmSrc[i * 3] + warp.tx;
      lmC[i * 2 + 1] = warp.s * lmSrc[i * 3 + 1] + warp.ty;
    }
    mouthX = (lmC[13 * 2] + lmC[14 * 2]) / 2;
    mouthY = (lmC[13 * 2 + 1] + lmC[14 * 2 + 1]) / 2;
  }
  double fa(int i) => ((i % wa + 0.0 - midx) * ux + (i ~/ wa + 0.0 - midy) * uy) / iod;
  double fb(int i) => ((i % wa + 0.0 - midx) * nx + (i ~/ wa + 0.0 - midy) * ny) / iod;

  // skin colour model (cheeks, nose bridge) -> Mahalanobis distance in Lab
  final lab = _labOf(rgb8, n);
  final mu = [0.0, 0.0, 0.0];
  var cnt = 0;
  final samp = <int>[];
  for (var i = 0; i < n; i++) {
    if (subject[i] == 0) continue;
    final a = fa(i).abs(), b = fb(i);
    if ((a > 0.25 && a < 0.75 && b > 0.3 && b < 0.75) || (a < 0.18 && b > 0.1 && b < 0.45)) {
      samp.add(i);
      for (var c = 0; c < 3; c++) {
        mu[c] += lab[i * 3 + c];
      }
      cnt++;
    }
  }
  List<List<double>> covInv = [
    [1 / 400.0, 0, 0],
    [0, 1 / 400.0, 0],
    [0, 0, 1 / 400.0],
  ];
  if (cnt > 10) {
    for (var c = 0; c < 3; c++) {
      mu[c] /= cnt;
    }
    final cov = List.generate(3, (_) => List.filled(3, 0.0));
    for (final i in samp) {
      for (var p = 0; p < 3; p++) {
        for (var q = 0; q < 3; q++) {
          cov[p][q] += (lab[i * 3 + p] - mu[p]) * (lab[i * 3 + q] - mu[q]);
        }
      }
    }
    for (var p = 0; p < 3; p++) {
      for (var q = 0; q < 3; q++) {
        cov[p][q] = cov[p][q] / math.max(1, cnt - 1) + (p == q ? 4.0 : 0.0);
      }
    }
    covInv = _inv3(cov);
  }
  double maha(int i) {
    final d0 = lab[i * 3] - mu[0], d1 = lab[i * 3 + 1] - mu[1], d2 = lab[i * 3 + 2] - mu[2];
    final v =
        d0 * (covInv[0][0] * d0 + covInv[0][1] * d1 + covInv[0][2] * d2) +
        d1 * (covInv[1][0] * d0 + covInv[1][1] * d1 + covInv[1][2] * d2) +
        d2 * (covInv[2][0] * d0 + covInv[2][1] * d1 + covInv[2][2] * d2);
    return math.sqrt(math.max(0, v));
  }

  Prof.mark('an.lab_skin');
  // --- part masks
  var faceM = Uint8List(n);
  final hair = Uint8List(n), clothing = Uint8List(n), faceNeck = Uint8List(n);
  if (probs != null) {
    for (var i = 0; i < n; i++) {
      faceM[i] = subject[i] != 0 && plab[i] == PartProbs.faceSkin ? 1 : 0;
    }
    final (lf, nf) = label(faceM, wa, ha);
    if (nf > 1) {
      final mi = midy.round().clamp(0, ha - 1) * wa + midx.round().clamp(0, wa - 1);
      var fid = lf[mi];
      if (fid == 0) {
        final sz = labelSizes(lf, nf);
        var best = 1;
        for (var l = 2; l <= nf; l++) {
          if (sz[l] > sz[best]) best = l;
        }
        fid = best;
      }
      for (var i = 0; i < n; i++) {
        faceM[i] = lf[i] == fid ? 1 : 0;
      }
    }
    faceM = fillHoles(faceM, wa, ha);
    for (var i = 0; i < n; i++) {
      final body = subject[i] != 0 && plab[i] == PartProbs.bodySkin;
      final b = fb(i);
      final neck = body && b > chinIod - 0.6 && b < chinIod + 1.1 && fa(i).abs() < 1.0;
      faceNeck[i] = (faceM[i] != 0 || neck) ? 1 : 0;
    }
    for (var i = 0; i < n; i++) {
      hair[i] = subject[i] != 0 && plab[i] == PartProbs.hair && faceNeck[i] == 0 ? 1 : 0;
      clothing[i] = subject[i] != 0 && faceNeck[i] == 0 && hair[i] == 0 ? 1 : 0;
    }
  } else {
    // classical fallback: face ellipse in the face frame + skin model
    for (var i = 0; i < n; i++) {
      final a = fa(i), b = fb(i);
      final faceEll = math.pow(a / 1.12, 2) + math.pow((b - 0.45) / 1.30, 2) < 1.0;
      final headEll = math.pow(a / 1.32, 2) + math.pow((b + 0.05) / 1.85, 2) < 1.0;
      final skin = maha(i) < 3.2 && subject[i] != 0;
      if (headEll && subject[i] != 0 && ((faceEll && b > -0.55) || skin)) faceNeck[i] = 1;
      if (subject[i] != 0 && headEll && faceNeck[i] == 0 && b < 0.9 && !skin) hair[i] = 1;
      if (subject[i] != 0 && faceNeck[i] == 0 && hair[i] == 0 && b > 0.6) clothing[i] = 1;
    }
  }

  Prof.mark('an.masks');
  // --- garment accent: saturated, not skin-like, inside clothing
  final acc0 = Uint8List(n);
  for (var i = 0; i < n; i++) {
    if (clothing[i] != 0 && _chroma(lab, i) > 38 && maha(i) > 6.0) acc0[i] = 1;
  }
  final acc1 = opening(acc0, wa, ha, 2);
  var accent = Uint8List(n);
  List<double>? accentRgb;
  {
    final (la, na) = label(acc1, wa, ha);
    if (na > 0) {
      final sizes = labelSizes(la, na);
      final nCloth = math.max(1, count(clothing));
      final chromas = List.generate(na + 1, (_) => <double>[]);
      for (var i = 0; i < n; i++) {
        if (la[i] != 0) chromas[la[i]].add(_chroma(lab, i));
      }
      final keep = Uint8List(na + 1);
      for (var l = 1; l <= na; l++) {
        if (sizes[l] > 0.02 * nCloth) {
          chromas[l].sort();
          if (chromas[l][chromas[l].length ~/ 2] > 42) keep[l] = 1;
        }
      }
      for (var i = 0; i < n; i++) {
        accent[i] = keep[la[i]] != 0 && la[i] != 0 ? 1 : 0;
      }
      accent = closing(accent, wa, ha, 3);
      for (var i = 0; i < n; i++) {
        if (clothing[i] == 0) accent[i] = 0;
      }
      if (any(accent)) accentRgb = _medianRgb(rgb8, accent);
    }
  }

  Prof.mark('an.accent');
  // --- illumination-normalised face luminance
  final sig = ((style.regions['face'] as Map)['illum_sigma_iod'] as num? ?? 0.35).toDouble() * iod;
  var meanY = 0.0;
  for (var i = 0; i < n; i++) {
    meanY += Y[i];
  }
  meanY /= n;
  final illum = maskedBlur(Y, faceNeck, wa, ha, sig, fallback: meanY);
  final rFace = Float32List(n);
  for (var i = 0; i < n; i++) {
    rFace[i] = (Y[i] / math.max(illum[i], 1e-4)).clamp(0.0, 4.0);
  }
  Prof.mark('an.illum');
  // --- importance: feature-scale gradient + facial feature priors
  final logY = Float32List(n);
  for (var i = 0; i < n; i++) {
    logY[i] = math.log(math.max(Y[i], 1e-4));
  }
  final gs = math.max(0.6, 0.035 * iod);
  final grad = gradMagnitude(logY, wa, ha, gs);
  final p95 = percentile(grad, 95, subject) + 1e-6;
  final imp = Float32List(n);
  final centres = [
    [elcx, elcy, 0.33],
    [ercx, ercy, 0.33],
    [mouthX, mouthY, 0.45],
    [noseX, noseY, 0.30],
  ];
  for (var i = 0; i < n; i++) {
    final inFace = faceNeck[i] != 0;
    if (!inFace) {
      imp[i] = 1.0 + 3.0 * (grad[i] / p95).clamp(0.0, 1.5) * (subject[i] != 0 ? 1 : 0);
      continue;
    }
    final x = i % wa + 0.0, y = i ~/ wa + 0.0;
    var feat = 0.0;
    for (final c in centres) {
      final r2 = (c[2] * iod) * (c[2] * iod);
      feat = math.max(feat, math.exp(-((x - c[0]) * (x - c[0]) + (y - c[1]) * (y - c[1])) / r2));
    }
    final a = fa(i), b = fb(i);
    feat = math.max(feat, math.exp(-(math.pow(a / 0.75, 2) + math.pow((b + 0.30) / 0.17, 2))));
    imp[i] =
        1.0 +
        3.0 * (grad[i] / p95).clamp(0.0, 1.5) * (subject[i] != 0 ? 1 : 0) +
        3.0 * feat * (faceNeck[i] != 0 ? 1 : 0);
  }
  Prof.mark('an.importance');
  info['iod_canvas_px'] = iod;
  var chinX = midx + chinIod * iod * nx, chinY = midy + chinIod * iod * ny;
  if (lmC != null) {
    chinX = lmC[lmk.chinIdx * 2];
    chinY = lmC[lmk.chinIdx * 2 + 1];
    info['eye_source'] = 'mediapipe_iris';
    info['landmark_score'] = face.lmScore;
  }
  return Fields(
    wa,
    ha,
    mode,
    Y,
    rgb8,
    valid,
    subject,
    faceNeck,
    hair,
    clothing,
    accent,
    rFace,
    imp,
    elcx / A,
    elcy / A,
    ercx / A,
    ercy / A,
    iod / A,
    accentRgb,
    info,
  )
    ..mouthX = mouthX / A
    ..mouthY = mouthY / A
    ..chinX = chinX / A
    ..chinY = chinY / A
    ..lm = lmC;
}

Float32List _labOf(Uint8List rgb8, int n) {
  final lab = Float32List(n * 3);
  final cache = <int, (double, double, double)>{};
  for (var i = 0; i < n; i++) {
    final r = rgb8[i * 3], g = rgb8[i * 3 + 1], b = rgb8[i * 3 + 2];
    final key = (r << 16) | (g << 8) | b;
    final v = cache[key] ??= labCv8(r, g, b);
    lab[i * 3] = v.$1;
    lab[i * 3 + 1] = v.$2;
    lab[i * 3 + 2] = v.$3;
  }
  return lab;
}

double _chroma(Float32List lab, int i) {
  final a = lab[i * 3 + 1] - 128, b = lab[i * 3 + 2] - 128;
  return math.sqrt(a * a + b * b);
}

List<double> _medianRgb(Uint8List rgb8, Uint8List m) {
  final out = <double>[];
  for (var c = 0; c < 3; c++) {
    final v = <int>[];
    for (var i = 0; i < m.length; i++) {
      if (m[i] != 0) v.add(rgb8[i * 3 + c]);
    }
    v.sort();
    final k = v.length;
    out.add(k.isOdd ? v[k ~/ 2].toDouble() : (v[k ~/ 2 - 1] + v[k ~/ 2]) / 2.0);
  }
  return out;
}

List<List<double>> _inv3(List<List<double>> m) {
  final a = m[0][0], b = m[0][1], c = m[0][2], d = m[1][0], e = m[1][1], f = m[1][2];
  final g = m[2][0], h = m[2][1], k = m[2][2];
  final det = a * (e * k - f * h) - b * (d * k - f * g) + c * (d * h - e * g);
  final id = 1.0 / det;
  return [
    [(e * k - f * h) * id, (c * h - b * k) * id, (b * f - c * e) * id],
    [(f * g - d * k) * id, (a * k - c * g) * id, (c * d - a * f) * id],
    [(d * h - e * g) * id, (b * g - a * h) * id, (a * e - b * d) * id],
  ];
}

Float32List _importanceGeneral(Float32List Y, Uint8List subject, int w, int h) {
  final n = w * h;
  final g = Float32List(n);
  for (var y = 0; y < h; y++) {
    for (var x = 0; x < w; x++) {
      final i = y * w + x;
      double l(int j) => math.log(math.max(Y[j], 1e-4));
      final dx = x > 0 && x < w - 1 ? (l(i + 1) - l(i - 1)) / 2 : 0.0;
      final dy = y > 0 && y < h - 1 ? (l(i + w) - l(i - w)) / 2 : 0.0;
      g[i] = math.sqrt(dx * dx + dy * dy);
    }
  }
  final p = percentile(g, 95, subject) + 1e-6;
  final o = Float32List(n);
  for (var i = 0; i < n; i++) {
    o[i] = 1 + 3 * (g[i] / p).clamp(0.0, 1.5) * (subject[i] != 0 ? 1 : 0);
  }
  return o;
}
