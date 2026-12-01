// Stylised tone target (port of crowd_art/analysis/target.py make_target): relative tone T
// (1 = bare paper), palette-group map, explicit densities (tonal mixture, dense hair/tie),
// figure-size field, dispersal toward the bust edges. An optimisation/placement input only.
import 'dart:math' as math;
import 'dart:typed_data';

import 'analysis.dart';
import 'edits.dart';
import 'prof.dart';
import 'raster.dart';
import 'rng.dart';
import 'style.dart';

class UserSettings {
  final double contrast, density, size, gamma, sharpness;
  final bool accent;
  final int seed;
  final List<Map<String, dynamic>> corrections; // area corrections in effect (desktop JSON records)
  final Map<String, dynamic>? caption; // {"text", "position": "top"|"bottom", "size"}
  /// Stage 29: the user's own framing [x0, y0, w, h] (fractions of the photo); null = automatic.
  final List<double>? frame;
  /// Stage 29: Craig Alan effects for the aerial style (desktop settings["effects"]); null = automatic.
  final Map<String, dynamic>? effects;
  const UserSettings({
    this.contrast = 1.0,
    this.density = 1.0,
    this.size = 1.0,
    this.gamma = 1.0,
    this.sharpness = 1.0,
    this.accent = true,
    this.seed = 104729,
    this.corrections = const [],
    this.caption,
    this.frame,
    this.effects,
  });
  UserSettings copyWith({
    double? contrast,
    double? density,
    double? size,
    double? gamma,
    double? sharpness,
    bool? accent,
    int? seed,
    List<Map<String, dynamic>>? corrections,
    Map<String, dynamic>? caption,
    bool clearCaption = false,
    List<double>? frame,
    bool clearFrame = false,
    Map<String, dynamic>? effects,
    bool clearEffects = false,
  }) => UserSettings(
    contrast: contrast ?? this.contrast,
    density: density ?? this.density,
    size: size ?? this.size,
    gamma: gamma ?? this.gamma,
    sharpness: sharpness ?? this.sharpness,
    accent: accent ?? this.accent,
    seed: seed ?? this.seed,
    corrections: corrections ?? this.corrections,
    caption: clearCaption ? null : (caption ?? this.caption),
    frame: clearFrame ? null : (frame ?? this.frame),
    effects: clearEffects ? null : (effects ?? this.effects),
  );
  bool get hasCaption => caption != null && ((caption!['text'] as String?) ?? '').trim().isNotEmpty;
  Map<String, dynamic> toJson() => {
    'contrast': contrast,
    'density': density,
    'size': size,
    'gamma': gamma,
    'sharpness': sharpness,
    'accent': accent,
    'seed': seed,
    if (corrections.isNotEmpty) 'corrections': corrections,
    if (hasCaption) 'caption': caption,
    if (frame != null) 'frame': frame,
    if (effects != null) 'effects': effects,
  };
  static UserSettings fromJson(Map j) => UserSettings(
    contrast: (j['contrast'] as num?)?.toDouble() ?? 1,
    density: (j['density'] as num?)?.toDouble() ?? 1,
    size: (j['size'] as num?)?.toDouble() ?? 1,
    gamma: (j['gamma'] as num?)?.toDouble() ?? 1,
    sharpness: (j['sharpness'] as num?)?.toDouble() ?? 1,
    accent: j['accent'] as bool? ?? true,
    seed: (j['seed'] as num?)?.toInt() ?? 104729,
    corrections: [for (final c in (j['corrections'] as List? ?? const [])) Map<String, dynamic>.from(c as Map)],
    caption: j['caption'] == null ? null : Map<String, dynamic>.from(j['caption'] as Map),
    frame: j['frame'] == null ? null : [for (final v in j['frame'] as List) (v as num).toDouble()],
    effects: j['effects'] == null ? null : Map<String, dynamic>.from(j['effects'] as Map),
  );
}

class Target {
  final int w, h;
  final Float32List tRel, hLo, hHi, disp, W, nuFix;
  final Uint8List group, active;
  final List<double>? accentRgb8;
  final double paperY;
  final double density;
  final Uint8List? blocked; // no fringe scatter here (removed areas, the caption)
  Target(
    this.w,
    this.h,
    this.tRel,
    this.group,
    this.hLo,
    this.hHi,
    this.active,
    this.disp,
    this.W,
    this.nuFix,
    this.accentRgb8,
    this.paperY,
    this.density, {
    this.blocked,
  });
}

double _num(dynamic v, [double d = 0]) => v == null ? d : (v as num).toDouble();

double _curve(double x, Map c, double contrast) {
  x = math.pow(x.clamp(0.0, 8.0), _num(c['power'], 1.0)).toDouble();
  if (c['type'] == 'logistic') {
    final z = (_num(c['slope']) * contrast * (x - _num(c['x_mid']))).clamp(-30.0, 30.0);
    return _num(c['fmin']) + (1.0 - _num(c['fmin'])) / (1.0 + math.exp(-z));
  }
  final v = _num(c['f0']) + _num(c['k']) * (x - 1.0) * contrast;
  return v.clamp(_num(c['fmin']), 1.0);
}

/// Scale-normalised dark-line strength (largest Hessian eigenvalue x sigma^2).
Float32List darkRidges(Float32List L, int w, int h, double sigma) {
  final lxx = gaussianDeriv(L, w, h, sigma, 0, 2);
  final lyy = gaussianDeriv(L, w, h, sigma, 2, 0);
  final lxy = gaussianDeriv(L, w, h, sigma, 1, 1);
  final out = Float32List(w * h);
  for (var i = 0; i < w * h; i++) {
    final a = lxx[i], b = lyy[i], c = lxy[i];
    final lam = 0.5 * (a + b + math.sqrt((a - b) * (a - b) + 4 * c * c));
    out[i] = math.max(lam, 0) * sigma * sigma;
  }
  return out;
}

Target makeTarget(Fields f, Style style, UserSettings user, {CaptionMask? caption}) {
  final R = style.regions;
  final w = f.w, h = f.h, n = w * h;
  final A = math.max(w, h);
  // area corrections and whole-portrait sharpness (lib/engine/edits.dart); none: unchanged
  Edits? E;
  if (user.corrections.isNotEmpty || user.sharpness != 1.0) {
    E = Edits(user.corrections, w, h);
    if (user.sharpness != 1.0) E.addAdjust({'sharpness': user.sharpness}, null);
  }
  final contrast = user.contrast;
  final gamma = user.gamma;
  final Y = Float32List(n);
  for (var i = 0; i < n; i++) {
    Y[i] = gamma == 1.0 ? f.Y[i] : math.pow(f.Y[i].clamp(0.0, 1.0), 1.0 / gamma).toDouble();
  }
  final T = Float32List(n)..fillRange(0, n, 1.0);
  final group = Uint8List(n);
  final nuFix = Float32List(n)..fillRange(0, n, double.nan);
  final valid = f.valid;
  var active = Uint8List(n);
  final disp = Float32List(n)..fillRange(0, n, 1.0);
  final inkMask = Uint8List(n);
  Float32List? mouthW;

  if (f.mode == 'portrait') {
    final face = Uint8List.fromList(f.face);
    var hair = Uint8List.fromList(f.hair);
    final accent = Uint8List(n), cloth = Uint8List(n);
    for (var i = 0; i < n; i++) {
      final a = f.accent[i] != 0 && user.accent;
      accent[i] = a ? 1 : 0;
      cloth[i] = (f.clothing[i] != 0 && !a) ? 1 : 0;
    }
    final iodPx = f.iodCanvas * A;
    final eyeY = (f.eyeLy + f.eyeRy) / 2; // canvas units
    final mf = style.framing['mask_fix'] as Map?;
    if (mf != null && (any(hair) || any(face))) {
      // garment labels around the head: anything above eye level, and thin slivers hugging the
      // face or hair down to the chin (shoulders and collars stay garments)
      final lim = f.chinY - _num(mf['above_chin_iod'], 0.15) * f.iodCanvas;
      final dh = any(hair) ? edt(hair, w, h) : (Float32List(n)..fillRange(0, n, 1e9));
      final dfc = any(face) ? edt(face, w, h) : (Float32List(n)..fillRange(0, n, 1e9));
      final sliver = _num(mf['sliver_iod'], 0.06) * iodPx;
      final below = eyeY + _num(mf['below_eye_iod'], 0.3) * f.iodCanvas;
      for (var i = 0; i < n; i++) {
        if (cloth[i] == 0) continue;
        final yy = (i ~/ w) / A;
        final hug = math.min(dh[i], dfc[i]) < sliver;
        if (yy < below || (yy < lim && hug)) {
          if (dh[i] <= dfc[i]) {
            hair[i] = 1;
          } else {
            face[i] = 1;
          }
          cloth[i] = 0;
        }
      }
    }
    // ---- face
    final RF = R['face'] as Map;
    final cf = RF['curve'] as Map;
    final al = _num(cf['alpha_local'], 1.0);
    var rFace = f.rFace;
    final imk = RF['illum_masked'] as Map?;
    if (imk != null && any(face)) {
      // lighting estimated from face pixels only (next to dark hair / beard a blur over everything
      // makes the skin look brightly lit: a white trail under the hairline)
      final ill = Float32List(n);
      final yf = Float32List(n), fm = Float32List(n);
      for (var i = 0; i < n; i++) {
        if (face[i] != 0) {
          yf[i] = Y[i];
          fm[i] = 1;
        }
      }
      final sI = _num(imk['sigma_iod']) * iodPx;
      final by = gaussianBlur(yf, w, h, sI), bf = gaussianBlur(fm, w, h, sI);
      rFace = Float32List.fromList(f.rFace);
      for (var i = 0; i < n; i++) {
        if (face[i] == 0) continue;
        ill[i] = by[i] / math.max(bf[i], 1e-3);
        rFace[i] = Y[i] / math.max(ill[i], 1e-4);
      }
    }
    final med = any(face) ? median(Y, face) : 1.0;
    final nk = RF['neck'] as Map?;
    final nkY0 = nk == null ? 0.0 : f.chinY * A + _num(nk['start_iod'], -0.1) * iodPx;
    final nkY1 = nk == null ? 0.0 : nkY0 + _num(nk['ramp_iod'], 0.2) * iodPx;
    final nkA = nk == null ? 0.0 : _num(nk['alpha'], 0.0);
    var x = Float32List(n);
    for (var i = 0; i < n; i++) {
      final ir = gamma == 1.0 ? rFace[i] : math.pow((rFace[i] / 4).clamp(0.0, 4.0 / 4), 1 / gamma) * 4;
      var a = al;
      if (nk != null) {
        // v8.5: the neck keeps its real shadow (no local-lighting lift below the chin)
        final sn = smoothstep(nkY0, nkY1, (i ~/ w).toDouble());
        a = al * (1 - sn) + nkA * sn;
      }
      x[i] = (math.pow(math.max(ir.toDouble(), 1e-4), a) * math.pow(math.max(Y[i] / med, 1e-4), 1 - a)).toDouble();
    }
    Prof.mark('tg.face_x');
    final lc = RF['local_contrast'] as Map?;
    if (lc != null && any(face)) {
      final sLc = _num(lc['sigma_iod']) * iodPx;
      final xm = Float32List(n), fm = Float32List(n);
      for (var i = 0; i < n; i++) {
        if (face[i] != 0) {
          xm[i] = x[i];
          fm[i] = 1;
        }
      }
      final bx = gaussianBlur(xm, w, h, sLc), bf = gaussianBlur(fm, w, h, sLc);
      final sD = _num(lc['detail_sigma_iod']) * iodPx;
      final xd = sD > 0.3 ? gaussianBlur(x, w, h, sD) : x;
      final beta = _num(lc['beta']);
      final nx = Float32List(n);
      for (var i = 0; i < n; i++) {
        final xs = bx[i] / math.max(bf[i], 1e-3);
        nx[i] = x[i] * math.pow((xd[i] / math.max(xs, 1e-4)).clamp(0.05, 20.0), beta).toDouble();
      }
      x = nx;
    }
    Prof.mark('tg.local_contrast');
    final fd = _num(RF['dark_feature_below']);
    for (var i = 0; i < n; i++) {
      if (face[i] != 0) T[i] = _curve(x[i], cf, contrast);
    }
    final el = RF['eye_lift'] as Map?;
    if (el != null && any(face)) _eyeLift(T, face, f, el, w, h);
    final hsh = (R['hair'] as Map)['hairline_shade'] as Map?;
    Uint8List? hlBand;
    if (hsh != null && any(hair) && any(face)) {
      // skin darkens gradually into the hair above the eyes
      final dh = edt(hair, w, h);
      final band = math.max(1.0, _num(hsh['band']) * A);
      final pw = _num(hsh['power'], 1.5), lvl = _num(hsh['level'], 0.45);
      final ey3 = eyeY * A;
      final noLight = hsh['no_light'] as bool? ?? true;
      if (noLight) hlBand = Uint8List(n);
      for (var i = 0; i < n; i++) {
        if (face[i] == 0 || (i ~/ w) >= ey3) continue;
        final wv = math.pow((1.0 - dh[i] / band).clamp(0.0, 1.0), pw).toDouble();
        if (wv <= 0) continue;
        T[i] = math.min(T[i], T[i] * (1 - wv) + lvl * wv);
        if (noLight) hlBand![i] = 1;
      }
    }
    for (var i = 0; i < n; i++) {
      if (face[i] == 0) continue;
      group[i] = T[i] < fd ? gDarkWarm : gWarmFace;
    }
    final tb = RF['tone_bands'] as Map?;
    if (tb != null) {
      final la = _num(tb['light_above']);
      for (var i = 0; i < n; i++) {
        if (face[i] != 0 && T[i] >= la) {
          group[i] = gSkinLight;
          if (tb.containsKey('highlight_level')) T[i] = math.min(T[i], _num(tb['highlight_level']));
        }
      }
    }
    Prof.mark('tg.face_curve');
    final ik = RF['ink'] as Map?;
    Float32List? ridge;
    final logY = Float32List(n);
    for (var i = 0; i < n; i++) {
      logY[i] = math.log(math.max(Y[i], 1e-4));
    }
    if (ik != null && any(face)) {
      final sR = _num(ik['sigma_iod']) * iodPx;
      final r = ridge = darkRidges(logY, w, h, math.max(sR, 0.6));
      final inner = erode(face, w, h, math.max(1, (_num(ik['edge_margin_sigma'], 2.5) * sR).round()));
      final thr = _num(ik['threshold']), lvl = _num(ik['level']);
      for (var i = 0; i < n; i++) {
        if (inner[i] != 0 && r[i] > (E == null ? thr : thr * E.inkFactor(i))) {
          inkMask[i] = 1;
          T[i] = math.min(T[i], lvl);
          group[i] = gInk;
        }
      }
    }
    Prof.mark('tg.ink');
    final ear = RF['ears'] as Map?;
    if (ear != null && any(face) && ik != null && ridge != null) {
      // ears = parts of the face mask that stick out of its smoothed oval, in side zones
      final cxf = (f.eyeLx + f.eyeRx) / 2 * A, ey = eyeY * A, my = f.mouthY * A;
      final zone = Uint8List(n);
      for (var i = 0; i < n; i++) {
        final xx = (i % w).toDouble(), yy = (i ~/ w).toDouble();
        if ((xx - cxf).abs() > _num(ear['x_iod'], 0.95) * iodPx &&
            yy > ey - _num(ear['above_iod'], 0.25) * iodPx &&
            yy < my + _num(ear['below_iod'], 0.05) * iodPx) {
          zone[i] = 1;
        }
      }
      final rr = math.max(2, (_num(ear['open_iod'], 0.22) * iodPx).round());
      final oval = openDisk(face, w, h, rr);
      var ears = Uint8List(n);
      for (var i = 0; i < n; i++) {
        ears[i] = face[i] != 0 && oval[i] == 0 && zone[i] != 0 ? 1 : 0;
      }
      ears = opening(ears, w, h, 2);
      final (lb, nl) = label(ears, w, h);
      if (nl > 0) {
        final sz = labelSizes(lb, nl);
        final minA = _num(ear['min_area_iod2'], 0.004) * iodPx * iodPx;
        for (var i = 0; i < n; i++) {
          if (ears[i] != 0 && sz[lb[i]] < minA) ears[i] = 0;
        }
      }
      final near = dilate(ears, w, h, math.max(1, (0.04 * iodPx).round()));
      final er = erode(face, w, h, math.max(1, (_num(ear['band_iod'], 0.03) * iodPx).round()));
      final thrE = _num(ik['threshold']) * _num(ear['ridge_gain'], 0.8);
      final lvl = _num(ear['level'], 0.2);
      for (var i = 0; i < n; i++) {
        if (zone[i] == 0 || near[i] == 0 || face[i] == 0) continue;
        if (er[i] == 0 || ridge[i] > thrE) {
          T[i] = math.min(T[i], lvl);
          group[i] = gInk;
          inkMask[i] = 1;
        }
      }
    }
    final scl = RF['sclera'] as Map?;
    if (scl != null && any(face)) {
      // open, light eye whites: brighter than the eye's own surroundings
      final we = _featureEllipse(f, [(f.eyeLx, f.eyeLy), (f.eyeRx, f.eyeRy)], _num(scl['rx']), _num(scl['ry']), 0, w, h);
      final loc = gaussianBlur(Y, w, h, 0.08 * iodPx);
      final above = _num(scl['above_local'], 1.05), level = _num(scl['level'], 0.9);
      var white = Uint8List(n);
      for (var i = 0; i < n; i++) {
        white[i] = we[i] > 0.5 && face[i] != 0 && Y[i] > loc[i] * above ? 1 : 0;
      }
      white = opening(white, w, h, 1);
      for (var i = 0; i < n; i++) {
        if (white[i] == 0) continue;
        T[i] = math.max(T[i], level);
        group[i] = gSkinLight;
        inkMask[i] = 0;
      }
      final ir = scl['iris'] as Map?;
      if (ir != null) {
        final op = _featureEllipse(f, [(f.eyeLx, f.eyeLy), (f.eyeRx, f.eyeRy)], _num(ir['rx']), _num(ir['ry']), 0, w, h);
        final iLevel = _num(ir['level'], 0.35);
        final iris = Uint8List(n);
        for (var i = 0; i < n; i++) {
          iris[i] = op[i] > 0.5 && face[i] != 0 && white[i] == 0 && T[i] < iLevel ? 1 : 0;
        }
        if (any(iris)) {
          // iris drawn mid-tone with a dark pupil at its centre (not one black mass)
          final dpx = edt(not(iris), w, h);
          final (lb, nl) = label(iris, w, h);
          final rmax = Float32List(nl + 1);
          for (var i = 0; i < n; i++) {
            if (lb[i] != 0 && dpx[i] > rmax[lb[i]]) rmax[lb[i]] = dpx[i];
          }
          final pf = _num(ir['pupil'], 0.55);
          for (var i = 0; i < n; i++) {
            if (iris[i] == 0) continue;
            if (dpx[i] >= pf * rmax[lb[i]]) {
              T[i] = math.min(T[i], 0.08);
              group[i] = gInk;
              inkMask[i] = 1;
            } else {
              T[i] = math.max(T[i], iLevel);
              group[i] = gDarkWarm;
              inkMask[i] = 0;
            }
          }
        }
        if (ridge != null && ik != null) {
          // under the eye only strong lines are drawn
          final ue = _featureEllipse(f, [(f.eyeLx, f.eyeLy), (f.eyeRx, f.eyeRy)], _num(ir['under_rx'], 0.45),
              _num(ir['under_ry'], 0.18), _num(ir['under_dy'], 0.2), w, h);
          final thrU = _num(ik['threshold']) * _num(ir['under_gain'], 1.8);
          for (var i = 0; i < n; i++) {
            if (ue[i] > 0.5 && inkMask[i] != 0 && op[i] <= 0.5 && ridge[i] < thrU) {
              inkMask[i] = 0;
              T[i] = math.max(T[i], 0.45);
              group[i] = gWarmFace;
            }
          }
        }
      }
    }
    final mx = RF['mixture'] as Map?;
    if (mx != null && any(face)) {
      final mT = dl(mx['T']), mNu = dl(mx['nu']);
      final gs = (mx['groups'] as List).cast<String>();
      final P = [for (final g in gs) dl((mx['p'] as Map)[g])];
      final gi = [for (final g in gs) groupIndex(g)];
      final rng = Rng(_num(mx['seed'], 7).toInt() * 7919 + 1);
      final p = Float64List(gs.length);
      for (var i = 0; i < n; i++) {
        if (face[i] == 0 || inkMask[i] != 0) continue;
        final tq = math.pow(T[i], style.toneGamma).toDouble();
        nuFix[i] = interp(tq, mT, mNu);
        var s = 0.0;
        for (var k = 0; k < gs.length; k++) {
          p[k] = interp(tq, mT, P[k]);
          s += p[k];
        }
        final u = rng.next() * math.max(s, 1e-9);
        var acc = 0.0, k = 0;
        for (; k < gs.length - 1; k++) {
          acc += p[k];
          if (u < acc) break;
        }
        group[i] = gi[k];
      }
      if (hlBand != null) {
        // no near-white figures along the hairline (they read as a white trail)
        for (var i = 0; i < n; i++) {
          if (hlBand[i] != 0 && group[i] == gSkinLight) group[i] = gWarmFace;
        }
      }
      if (mx.containsKey('ink_nu')) {
        for (var i = 0; i < n; i++) {
          if (inkMask[i] != 0) nuFix[i] = _num(mx['ink_nu']);
        }
      }
    }
    final mz = RF['mouth_zone'] as Map?;
    if (mz != null && any(face)) {
      // lips and moustache drawn with spaced figures
      final wm = _featureEllipse(f, [(f.mouthX, f.mouthY)], _num(mz['rx']), _num(mz['ry']), _num(mz['dy'], -0.12), w, h);
      final dens = _num(mz['density']);
      mouthW = Float32List(n);
      for (var i = 0; i < n; i++) {
        if (face[i] == 0) continue;
        mouthW[i] = wm[i];
        if ((group[i] == gInk || group[i] == gDarkWarm) && !nuFix[i].isNaN) {
          nuFix[i] = nuFix[i] * (1.0 - (1.0 - dens) * wm[i]);
        }
      }
    }
    Prof.mark('tg.mixture');
    // ---- hair
    final RH = R['hair'] as Map;
    final ch = Map<String, dynamic>.from(RH['curve'] as Map);
    final hmed = any(hair) ? median(Y, hair) : 1.0;
    final la = RH['lightness'] as Map?;
    var hl = 0.0;
    if (la != null && any(hair)) {
      final ls = <double>[];
      for (var i = 0; i < n; i++) {
        if (hair[i] != 0) {
          // CIE L* (0..100) of the photo colour, as cv2 Lab L / 2.55
          final yy = f.Y[i];
          ls.add(yy > 0.008856 ? 116 * math.pow(yy, 1 / 3) - 16 : 903.3 * yy);
        }
      }
      ls.sort();
      final lh = ls[ls.length ~/ 2];
      hl = ((lh - _num(la['L_black'])) / _num(la['L_span'])).clamp(0.0, 1.0);
      ch['f0'] = math.min(0.85, _num(ch['f0']) + _num(la['gain']) * hl);
    }
    final hairGroup = (la != null && hl > _num(la['light_above'])) ? gHairLight : gHair;
    for (var i = 0; i < n; i++) {
      if (hair[i] == 0) continue;
      T[i] = _curve(Y[i] / math.max(hmed, 1e-4), ch, contrast);
      group[i] = hairGroup;
    }
    Prof.mark('tg.hair');
    final hv = RH['volume'] as Map?;
    if (hv != null && any(hair)) {
      final rPx = math.max(1, (_num(hv['grow']) * A).round());
      final ey = (f.eyeLy + f.eyeRy) / 2 * A;
      final grown = dilate(hair, w, h, rPx, square: true);
      final dist = edt(hair, w, h);
      final thair = median(T, hair);
      for (var i = 0; i < n; i++) {
        if (grown[i] != 0 && hair[i] == 0 && face[i] == 0 && f.clothing[i] == 0 && (i ~/ w) < ey) {
          final fade = 1.0 - smoothstep(0.6 * rPx, rPx.toDouble(), dist[i]);
          T[i] = 1.0 - (1.0 - thair) * fade;
          group[i] = hairGroup;
          hair[i] = 2; // added
        }
      }
      final halo = hv['halo'] as Map?;
      if (halo != null) {
        // motifs spread out around the hair, thinning, continuous from the dense volume edge
        final rh = math.max(rPx + 1, (_num(halo['r']) * A).round());
        final hairAdd = Uint8List(n);
        for (var i = 0; i < n; i++) {
          hairAdd[i] = hair[i] != 0 ? 1 : 0;
        }
        final g2 = dilate(hairAdd, w, h, rh - rPx, square: true);
        final lim = ey + _num(halo['below_eye_iod'], -0.3) * iodPx;
        final d0 = _num(halo['start'], 0.5) * rPx;
        final t0 = _num(halo['t0'], 0.45), pw = _num(halo['power'], 1.6);
        for (var i = 0; i < n; i++) {
          if (g2[i] == 0 || hair[i] == 1 || face[i] != 0 || f.clothing[i] != 0 || (i ~/ w) >= lim) continue;
          final u = ((dist[i] - d0) / math.max(rh - d0, 1)).clamp(0.0, 1.0);
          final tone = 1.0 - (1.0 - thair) * t0 * math.pow(1.0 - u, pw);
          T[i] = math.min(hair[i] == 2 ? T[i] : 1.0, tone);
          group[i] = hairGroup;
          hair[i] = 2;
        }
      }
      for (var i = 0; i < n; i++) {
        if (hair[i] == 2) hair[i] = 1;
      }
    }
    final hln = RH['hairline'] as Map?;
    if (hln != null && any(hair) && any(face)) {
      // a crisp inner hairline where dark hair meets the forehead
      final near = dilate(face, w, h, math.max(1, (_num(hln['band']) * A).round()));
      final ey2 = eyeY * A, below = _num(hln['below'], 0.4);
      final lvl = _num(hln['level'], 0.12), nu = _num(hln['nu'], 12.0);
      for (var i = 0; i < n; i++) {
        if (near[i] != 0 && hair[i] != 0 && (i ~/ w) < ey2 && group[i] == gHair && T[i] < below) {
          T[i] = math.min(T[i], lvl);
          group[i] = gInk;
          nuFix[i] = nu;
        }
      }
    }
    Prof.mark('tg.hair_volume');
    // ---- clothing (tone relative to a scene white reference)
    final RC = R['clothing'] as Map;
    final cc = RC['curve'] as Map;
    final sv = Uint8List(n);
    for (var i = 0; i < n; i++) {
      sv[i] = f.subject[i] != 0 && valid[i] != 0 ? 1 : 0;
    }
    final ref = any(sv) ? percentile(Y, 98, sv) : 1.0;
    final yc = Float32List(n);
    for (var i = 0; i < n; i++) {
      yc[i] = (Y[i] / math.max(ref, 1e-4)).clamp(0.0, 1.0);
    }
    final cfmin = _num(cc['fmin']), cpow = _num(cc['power']);
    for (var i = 0; i < n; i++) {
      if (cloth[i] != 0) T[i] = cfmin + (1 - cfmin) * math.pow(yc[i], cpow);
    }
    final sg = _num(RC['palette_sigma'], 0.03) * A;
    final ys = maskedBlur(yc, cloth, w, h, sg);
    final lab = _num(RC['light_above']);
    for (var i = 0; i < n; i++) {
      if (cloth[i] != 0) group[i] = ys[i] < lab ? gDark : gLightGarment;
    }
    final cl = RC['lines'] as Map?;
    if (cl != null) {
      // collar and lapel lines drawn dark: long dark ridges in light garments near the neck
      var anyLight = false;
      for (var i = 0; i < n; i++) {
        if (cloth[i] != 0 && group[i] == gLightGarment) {
          anyLight = true;
          break;
        }
      }
      if (anyLight) {
        final rc = darkRidges(logY, w, h, math.max(_num(cl['sigma']) * A, 0.6));
        final darkOrAcc = Uint8List(n);
        for (var i = 0; i < n; i++) {
          darkOrAcc[i] = (cloth[i] != 0 && group[i] == gDark) || accent[i] != 0 ? 1 : 0;
        }
        final nearDark = dilate(darkOrAcc, w, h, math.max(2, (_num(cl['clear'], 0.014) * A).round()));
        final thr = _num(cl['threshold']);
        final nn = cl['near_neck_iod'];
        final cxn = f.chinX * A, cyn = f.chinY * A;
        // v8.5: softer collar edges near the neck, on plain fabric only (patterns stay clean)
        Float32List? tex;
        final nthr = cl['neck_threshold'];
        if (nthr != null) {
          final over = Float32List(n);
          for (var i = 0; i < n; i++) {
            over[i] = rc[i] > _num(nthr) ? 1 : 0;
          }
          tex = gaussianBlur(over, w, h, 0.02 * A);
        }
        var lines = Uint8List(n);
        for (var i = 0; i < n; i++) {
          var thrI = thr;
          if (tex != null) {
            final dx = ((i % w) - cxn) / 1.3, dy = (i ~/ w) - cyn;
            if (math.sqrt(dx * dx + dy * dy) < 0.9 * iodPx && tex[i] < _num(cl['plain_max'], 0.12)) thrI = _num(nthr);
          }
          if (cloth[i] == 0 || group[i] != gLightGarment || nearDark[i] != 0 || rc[i] <= thrI) continue;
          if (nn != null) {
            final dx = ((i % w) - cxn) / 1.3, dy = (i ~/ w) - cyn;
            if (math.sqrt(dx * dx + dy * dy) >= _num(nn) * iodPx) continue;
          }
          lines[i] = 1;
        }
        if (cl['open'] as bool? ?? true) lines = opening(lines, w, h, 1);
        final (lb, nl) = label(lines, w, h, eight: true);
        if (nl > 0) {
          final ext = labelExtents(lb, nl, w);
          final minLen = _num(cl['min_len'], 0.03) * A;
          final lvl = _num(cl['level'], 0.25), nu = _num(cl['nu'], 10.0);
          for (var i = 0; i < n; i++) {
            if (lb[i] == 0 || ext[lb[i]] < minLen) continue;
            T[i] = lvl;
            group[i] = gInk;
            nuFix[i] = nu;
          }
        }
      }
    }
    Prof.mark('tg.clothing');
    final RA = R['accent'] as Map;
    for (var i = 0; i < n; i++) {
      if (accent[i] != 0) {
        T[i] = (_num(RA['f_rel']) + 0.3 * (yc[i] - 0.5)).clamp(_num(RA['fmin']), 0.9);
        group[i] = gAccent;
      }
    }
    for (var i = 0; i < n; i++) {
      active[i] = (face[i] | hair[i] | cloth[i] | accent[i]) != 0 ? 1 : 0;
    }
    if (RA['nu'] != null) {
      for (var i = 0; i < n; i++) {
        if (accent[i] != 0) nuFix[i] = _num(RA['nu']);
      }
    }
    if (RC['light_nu'] != null) {
      for (var i = 0; i < n; i++) {
        if (cloth[i] != 0 && group[i] == gLightGarment) nuFix[i] = _num(RC['light_nu']);
      }
    }
    final hnu = RH['nu'] as Map?;
    if (hnu != null) {
      for (var i = 0; i < n; i++) {
        if (hair[i] != 0 && face[i] == 0 && T[i] <= _num(hnu['below'])) nuFix[i] = _num(hnu['nu']);
      }
    }
    // ---- continue the garment below the bottom of the photo
    var lastRowValid = true;
    for (var x = 0; x < w; x++) {
      if (valid[(h - 1) * w + x] == 0) lastRowValid = false;
    }
    // Garments continue below the bottom of the photo (portraits end at the chest); skin and
    // hair do not (a crop through the neck would otherwise become a column of figures): they
    // fade out toward the photo's bottom edge instead.
    final bottomFade = <int, int>{}; // column -> last valid row (skin/hair cut by the photo edge)
    if (!lastRowValid) {
      // garment runs along the photo's bottom edge narrower than 0.1 canvas (a collar tip, a
      // sliver of shoulder) are not continued: they would become a lone column of figures
      final lastOf = Int32List(w)..fillRange(0, w, -1);
      final fill = Uint8List(n);
      final ext = Uint8List(w);
      for (var x = 0; x < w; x++) {
        for (var y = h - 1; y >= 0; y--) {
          if (valid[y * w + x] != 0) {
            lastOf[x] = y;
            break;
          }
        }
        final l = lastOf[x];
        if (l < 0 || l >= h - 1) continue;
        final s = math.max(0, l - 2) * w + x;
        final gs = group[s];
        if (active[s] != 0 && (gs == gDark || gs == gLightGarment || gs == gAccent)) ext[x] = 1;
      }
      final minRun = (0.1 * A).round();
      for (var x = 0; x < w;) {
        if (ext[x] == 0) {
          x++;
          continue;
        }
        var e = x;
        while (e < w && ext[e] != 0) {
          e++;
        }
        if (e - x < minRun) ext.fillRange(x, e, 2);
        x = e;
      }
      for (var x = 0; x < w; x++) {
        if (ext[x] == 2) bottomFade[x] = lastOf[x];
      }
      for (var x = 0; x < w; x++) {
        if (ext[x] == 2) continue;
        var last = -1;
        for (var y = h - 1; y >= 0; y--) {
          if (valid[y * w + x] != 0) {
            last = y;
            break;
          }
        }
        if (last < 0 || last >= h - 1) continue;
        final s = math.max(0, last - 2) * w + x;
        if (active[s] == 0) continue;
        final gs = group[s];
        if (!(gs == gDark || gs == gLightGarment || gs == gAccent)) {
          bottomFade[x] = last;
          continue;
        }
        for (var y = last + 1; y < h; y++) {
          final i = y * w + x;
          if (valid[i] != 0) continue;
          T[i] = T[s];
          group[i] = group[s];
          active[i] = 1;
          nuFix[i] = nuFix[s];
          fill[i] = 1;
        }
      }
      final tt = (R['accent'] as Map)['tip'] as Map?;
      if (tt != null) _tieTip(tt, fill, lastOf, T, group, nuFix, active, w, h);
    }
    Prof.mark('tg.extend');
    // ---- bust dispersal toward the canvas bottom and outer shoulders
    final D = (style.framing['dispersal'] as Map?) ?? const {};
    final cx = (f.eyeLx + f.eyeRx) / 2;
    for (var i = 0; i < n; i++) {
      final yy = (i ~/ w) / A, xx = (i % w) / A;
      var d =
          (1 - smoothstep(_num(D['y0'], 0.80), _num(D['y1'], 0.97), yy)) *
          (1 - smoothstep(_num(D['x0'], 0.27), _num(D['x1'], 0.40), (xx - cx).abs()));
      final V = D['v'] as Map?;
      if (V != null) {
        // the bust narrows to a V and breaks up
        final yTop = _num(V['y_top']), yApex = _num(V['y_apex']);
        final yb = (yy - yTop) / math.max(yApex - yTop, 1e-6);
        final hw = yy > yTop ? _num(V['hw_top']) * math.pow((1.0 - yb).clamp(0.0, 1.0), _num(V['gamma'], 1.0)) : 9.0;
        final dV = (xx - cx).abs() - hw;
        final band = _num(V['band']);
        d *= 1.0 - smoothstep(-0.25 * band, band, dV);
      }
      disp[i] = d;
    }
    final eb = D['edge_break'] as Map?;
    if (eb != null) {
      // v8.5: garments thin out toward their outer edge (the jacket breaks up into walkers)
      final dBg = edt(not(active), w, h);
      final width = _num(eb['width']), floor = _num(eb['floor'], 0.15);
      for (var i = 0; i < n; i++) {
        if (active[i] != 0 && face[i] == 0 && hair[i] == 0) {
          disp[i] *= floor + (1 - floor) * smoothstep(0.0, width, dBg[i] / A);
        }
      }
    }
    for (var i = 0; i < n; i++) {
      if (face[i] != 0 || hair[i] != 0) disp[i] = 1.0;
    }
    final fadePx = 0.06 * A;
    for (final e in bottomFade.entries) {
      for (var y = math.max(0, (e.value - fadePx).floor()); y <= e.value; y++) {
        disp[y * w + e.key] *= smoothstep(0, fadePx, (e.value - y).toDouble());
      }
    }
    final pef = style.framing['photo_edge_fade'];
    if (pef != null && any(valid)) {
      final fade = _photoEdgeFade(valid, w, h, _num(pef) * A, 0.05 * A);
      for (var i = 0; i < n; i++) {
        if (face[i] == 0 && hair[i] == 0) disp[i] *= fade[i];
      }
    }
  } else {
    final RC = R['clothing'] as Map;
    final cc = RC['curve'] as Map;
    final subj = f.subject;
    final ref = any(subj) ? percentile(Y, 98, subj) : 1.0;
    final cfmin = _num(cc['fmin']), cpow = _num(cc['power']);
    for (var i = 0; i < n; i++) {
      if (subj[i] == 0) continue;
      final yc = (Y[i] / math.max(ref, 1e-4)).clamp(0.0, 1.0);
      T[i] = cfmin + (1 - cfmin) * math.pow(yc, cpow);
      group[i] = T[i] < _num(RC['light_above']) ? gDark : gLightGarment;
      if (f.accent[i] != 0 && user.accent) group[i] = gAccent;
    }
    active = Uint8List.fromList(subj);
  }
  Prof.mark('tg.dispersal');
  if (E != null) {
    E.tone(T, active);
    active = E.fillRemove(active, T, group, nuFix, disp);
  }
  Uint8List? blocked;
  if (E != null && any(E.remove)) blocked = Uint8List.fromList(E.remove);
  if (caption != null) {
    // a name / date written with dense dark motifs in the paper band; where the bust fills that band a
    // padded paper label is cleared behind the letters
    final cm = caption.resample(w, h);
    if (any(cm)) {
      var x0 = w, x1 = -1, y0 = h, y1 = -1;
      var overlap = false;
      for (var i = 0; i < n; i++) {
        if (cm[i] == 0) continue;
        final x = i % w, y = i ~/ w;
        if (x < x0) x0 = x;
        if (x > x1) x1 = x;
        if (y < y0) y0 = y;
        if (y > y1) y1 = y;
        if (active[i] != 0) overlap = true;
      }
      if (overlap) {
        final mm = math.max(3, (0.018 * A).round());
        for (var y = math.max(0, y0 - mm); y <= math.min(h - 1, y1 + mm); y++) {
          for (var x = math.max(0, x0 - 2 * mm); x <= math.min(w - 1, x1 + 2 * mm); x++) {
            active[y * w + x] = 0;
            T[y * w + x] = 1.0;
          }
        }
      }
      for (var i = 0; i < n; i++) {
        if (cm[i] == 0) continue;
        T[i] = 0.12;
        group[i] = gInk;
        nuFix[i] = 11.0;
        disp[i] = 1.0;
        active[i] = 1;
      }
      final cb = dilate(cm, w, h, math.max(2, (0.012 * A).round()));
      if (blocked == null) {
        blocked = cb;
      } else {
        for (var i = 0; i < n; i++) {
          blocked[i] |= cb[i];
        }
      }
    }
  }
  // ---- dispersal thins the edges (also where densities are explicit: tonal mixture, hair, tie)
  final dAny = E != null && E.densAny;
  for (var i = 0; i < n; i++) {
    if (!nuFix[i].isNaN) nuFix[i] *= disp[i] * (dAny ? E.dens[i] : 1.0);
    if (active[i] == 0) {
      T[i] = 1.0;
      continue;
    }
    var ink = (1 - T[i]).clamp(0.0, 1.0) * disp[i];
    if (dAny) ink = (ink * E.dens[i]).clamp(0.0, 1.0);
    T[i] = 1 - ink;
  }
  // ---- size field (canvas units)
  final hLo = Float32List(n), hHi = Float32List(n);
  List<double> hs(String key, String fallback) => dl(((R[key] ?? R[fallback]) as Map)['heights']);
  final sizes = <int, List<double>>{
    gWarmFace: hs('face', 'face'),
    gDarkWarm: hs('feature', 'feature'),
    gDark: hs('clothing', 'clothing'),
    gLightGarment: hs('clothing', 'clothing'),
    gAccent: (R['accent'] as Map).containsKey('heights')
        ? dl((R['accent'] as Map)['heights'])
        : hs('clothing', 'clothing'),
    gHair: hs('hair', 'hair'),
    gHairLight: hs('hair', 'hair'),
    gSkinLight: hs('skin_light', 'face'),
    gInk: hs('ink', 'feature'),
  };
  final sc = dl(style.scatter['heights']);
  for (var i = 0; i < n; i++) {
    final s = sizes[group[i]];
    if (s == null) continue;
    var lo = s[0], hi = s[1];
    if (f.mode == 'portrait') {
      final g = group[i];
      final t = (g == gDark || g == gLightGarment || g == gAccent) ? (1 - disp[i]) : 0.0;
      lo = lo * (1 - t) + sc[0] * t * 0.85;
      hi = hi * (1 - t) + sc[1] * t * 0.85;
    }
    hLo[i] = lo * user.size;
    hHi[i] = hi * user.size;
  }
  Prof.mark('tg.sizes');
  final W = Float32List.fromList(f.importance);
  if (E != null && E.sizeAny) {
    for (var i = 0; i < n; i++) {
      hLo[i] *= E.size[i];
      hHi[i] *= E.size[i];
      W[i] *= E.imp[i];
    }
  }
  final ik = (R['face'] as Map)['ink'] as Map?;
  if (f.mode == 'portrait' && ik != null && ik['importance'] != null) {
    final iv = _num(ik['importance']);
    for (var i = 0; i < n; i++) {
      if (inkMask[i] != 0) W[i] = math.max(W[i], iv);
    }
  }
  final mic = f.mode == 'portrait' ? (R['face'] as Map)['micro'] as Map? : null;
  if (mic != null) {
    // micro-motifs in the core of the features: figures shrink smoothly to `scale` where the
    // importance is highest; the density lookup then places proportionally more of them
    final gl = (mic['groups'] as List?)?.cast<String>() ?? const ['warm_face', 'dark_warm', 'skin_light', 'ink'];
    final fz = {for (final g in gl) groupIndex(g)};
    final scale = _num(mic['scale']), w0 = _num(mic['W0']), w1 = _num(mic['W1']);
    final mz = (R['face'] as Map)['mouth_zone'] as Map?;
    final ez = (R['face'] as Map)['eye_zone'] as Map?;
    final we = ez != null
        ? _featureEllipse(f, [(f.eyeLx, f.eyeLy), (f.eyeRx, f.eyeRy)], _num(ez['rx']), _num(ez['ry']), 0, w, h)
        : null;
    for (var i = 0; i < n; i++) {
      if (group[i] == gNone || !fz.contains(group[i])) continue;
      var k = 1.0 - (1.0 - scale) * smoothstep(w0, w1, W[i]);
      if (mz != null && mz['micro_scale'] != null && mouthW != null && mouthW[i] > 0.5) {
        k = math.max(k, _num(mz['micro_scale']));
      }
      if (we != null && we[i] > 0.5) k = math.min(k, _num(ez!['scale']));
      hLo[i] *= k;
      hHi[i] *= k;
    }
  }
  return Target(
    w,
    h,
    T,
    group,
    hLo,
    hHi,
    active,
    disp,
    W,
    nuFix,
    f.accentRgb8,
    style.paperY,
    user.density,
    blocked: blocked,
  );
}

Float32List _photoEdgeFade(Uint8List valid, int w, int h, double width, double margin) {
  final fade = Float32List(w * h)..fillRange(0, w * h, 1.0);
  var lastRow = -1;
  for (var y = 0; y < h; y++) {
    var x0 = -1, x1 = -1;
    for (var x = 0; x < w; x++) {
      if (valid[y * w + x] != 0) {
        if (x0 < 0) x0 = x;
        x1 = x;
      }
    }
    if (x0 < 0) continue;
    lastRow = y;
    for (var x = 0; x < w; x++) {
      final dl = x0 > margin ? (x - x0).toDouble() : double.infinity;
      final dr = x1 < w - 1 - margin ? (x1 - x).toDouble() : double.infinity;
      fade[y * w + x] = smoothstep(0.0, width, math.min(dl, dr));
    }
  }
  if (lastRow >= 0) {
    for (var y = lastRow + 1; y < h; y++) {
      for (var x = 0; x < w; x++) {
        fade[y * w + x] = fade[lastRow * w + x];
      }
    }
  }
  return fade;
}

/// Lift the skin of the eye sockets toward paper, leaving the eye opening alone (desktop
/// target._eye_lift): T = 1 - (1 - T)(1 - strength w) inside a feathered ellipse per eye.
void _eyeLift(Float32List T, Uint8List face, Fields f, Map el, int w, int h) {
  final A = math.max(w, h);
  final iod = math.max(f.iodCanvas * A, 1.0);
  final rx = _num(el['rx']), ry = _num(el['ry']), irx = _num(el['inner_rx']), iry = _num(el['inner_ry']);
  final strength = _num(el['strength']);
  final wt = Float32List(w * h);
  for (final (ex, ey) in [(f.eyeLx, f.eyeLy), (f.eyeRx, f.eyeRy)]) {
    final cx = ex * A, cy = ey * A;
    final x0 = math.max(0, (cx - rx * iod - 2).floor()), x1 = math.min(w, (cx + rx * iod + 3).floor());
    final y0 = math.max(0, (cy - ry * iod - 2).floor()), y1 = math.min(h, (cy + ry * iod + 3).floor());
    for (var y = y0; y < y1; y++) {
      for (var x = x0; x < x1; x++) {
        final dx = (x - cx) / iod, dy = (y - cy) / iod;
        final rOut = math.sqrt((dx / rx) * (dx / rx) + (dy / ry) * (dy / ry));
        final rIn = math.sqrt((dx / irx) * (dx / irx) + (dy / iry) * (dy / iry));
        final v = (1 - smoothstep(0.55, 1.0, rOut)) * smoothstep(0.9, 1.5, rIn);
        if (v > wt[y * w + x]) wt[y * w + x] = v;
      }
    }
  }
  for (var i = 0; i < w * h; i++) {
    if (face[i] != 0 && wt[i] > 0) T[i] = 1.0 - (1.0 - T[i]) * (1.0 - strength * wt[i]);
  }
}

/// Soft ellipse weight around feature points (radii and vertical offset in interocular units).
Float32List _featureEllipse(Fields f, List<(double, double)> pts, double rx, double ry, double dy, int w, int h) {
  final A = math.max(w, h);
  final iod = math.max(f.iodCanvas * A, 1.0);
  final out = Float32List(w * h);
  for (final (px, py) in pts) {
    final cx = px * A, cy = py * A + dy * iod;
    final x0 = math.max(0, (cx - rx * iod - 2).floor()), x1 = math.min(w, (cx + rx * iod + 3).ceil());
    final y0 = math.max(0, (cy - ry * iod - 2).floor()), y1 = math.min(h, (cy + ry * iod + 3).ceil());
    for (var y = y0; y < y1; y++) {
      for (var x = x0; x < x1; x++) {
        final ddx = (x - cx) / (rx * iod), ddy = (y - cy) / (ry * iod);
        final r = math.sqrt(ddx * ddx + ddy * ddy);
        final v = 1.0 - smoothstep(0.7, 1.0, r);
        if (v > out[y * w + x]) out[y * w + x] = v;
      }
    }
  }
  return out;
}

/// Below the photo the jacket closes under the tie (no shirt strip continued down) and the tie
/// ends in a point (desktop regions.accent.tip).
void _tieTip(Map tt, Uint8List fill, Int32List lastOf, Float32List T, Uint8List group, Float32List nuFix,
    Uint8List active, int w, int h) {
  final n = w * h;
  var anyShirt = false, anyAccent = false, anyAccentFill = false;
  for (var i = 0; i < n; i++) {
    if (fill[i] != 0 && group[i] == gLightGarment) anyShirt = true;
    if (group[i] == gAccent) anyAccent = true;
    if (fill[i] != 0 && group[i] == gAccent) anyAccentFill = true;
  }
  double darkMedian() {
    final v = <double>[];
    for (var i = 0; i < n; i++) {
      if (group[i] == gDark && active[i] != 0) v.add(T[i]);
    }
    if (v.isEmpty) return 0.3;
    v.sort();
    return v[v.length ~/ 2];
  }

  if (anyShirt && anyAccent) {
    final md = darkMedian();
    for (var i = 0; i < n; i++) {
      if (fill[i] != 0 && group[i] == gLightGarment) {
        group[i] = gDark;
        T[i] = md;
        nuFix[i] = double.nan;
      }
    }
  }
  if (anyAccentFill) {
    var x0a = w, x1a = -1;
    for (var i = 0; i < n; i++) {
      if (fill[i] != 0 && group[i] == gAccent) {
        final x = i % w;
        if (x < x0a) x0a = x;
        if (x > x1a) x1a = x;
      }
    }
    final cxa = 0.5 * (x0a + x1a), hw0 = math.max(1.0, 0.5 * (x1a - x0a));
    final lTip = _num(tt['length'], 1.3) * 2 * hw0;
    final md = darkMedian();
    for (var i = 0; i < n; i++) {
      if (fill[i] == 0 || group[i] != gAccent) continue;
      final x = i % w, y = i ~/ w;
      final depth = y - lastOf[x];
      if ((x - cxa).abs() <= hw0 * (1.0 - depth / lTip).clamp(0.0, 1.0)) continue;
      group[i] = gDark;
      T[i] = md;
      nuFix[i] = double.nan;
    }
  }
}
