// Style (preset + palettes + coverage lookup) and motif atlas metadata, parsed from the JSON
// assets written by mobile/tools/export_assets.py. Pure Dart (usable in isolates).
import 'dart:math' as math;
import 'dart:typed_data';

import 'color.dart';
import 'rng.dart';

const partNames = ['top', 'bottom', 'skin', 'hair', 'shoes'];

/// Palette groups (index order shared with the desktop engine's GROUPS).
const groupNames = [
  'none',
  'warm_face',
  'dark_warm',
  'dark',
  'light_garment',
  'accent',
  'fringe',
  'hair',
  'hair_light',
  'skin_light',
  'ink',
  'shirt', // Stage 29: aerial style groups
  'colour',
];
const gNone = 0,
    gWarmFace = 1,
    gDarkWarm = 2,
    gDark = 3,
    gLightGarment = 4,
    gAccent = 5,
    gFringe = 6,
    gHair = 7,
    gHairLight = 8,
    gSkinLight = 9,
    gInk = 10,
    gShirt = 11,
    gColour = 12;
int groupIndex(String name) => groupNames.indexOf(name);

double _d(dynamic v) => (v as num).toDouble();
List<double> dl(dynamic v) => (v as List).map(_d).toList();

class Swatches {
  final Float64List rgb; // n*3 sRGB8 (float)
  final Float64List cdf; // cumulative normalised weights
  final Float64List w; // normalised weights
  final Float64List lstarLin; // L* of the swatch relative to paper (filled lazily per gain)
  Swatches(this.rgb, this.cdf, this.w) : lstarLin = Float64List(w.length);
  int get n => w.length;

  factory Swatches.fromJson(List sw) {
    final n = sw.length;
    final rgb = Float64List(n * 3), w = Float64List(n), cdf = Float64List(n);
    var tot = 0.0;
    for (var i = 0; i < n; i++) {
      final s = sw[i] as List;
      rgb[i * 3] = _d(s[0]);
      rgb[i * 3 + 1] = _d(s[1]);
      rgb[i * 3 + 2] = _d(s[2]);
      w[i] = _d(s[3]);
      tot += w[i];
    }
    var acc = 0.0;
    for (var i = 0; i < n; i++) {
      w[i] /= tot;
      acc += w[i];
      cdf[i] = acc;
    }
    return Swatches(rgb, cdf, w);
  }
}

class ToneMatch {
  final double sigmaL, cov, shade;
  final Set<String> parts;
  ToneMatch(this.sigmaL, this.cov, this.shade, this.parts);
}

const paperYDefault = 0.80;

class PaletteGroup {
  final List<Swatches> parts; // 5
  final double gain;
  final ToneMatch? toneMatch;
  PaletteGroup(this.parts, this.gain, this.toneMatch);

  factory PaletteGroup.fromJson(Map g) {
    final tm = g['tone_match'] as Map?;
    return PaletteGroup(
      [for (final p in partNames) Swatches.fromJson(g[p] as List)],
      g.containsKey('gain') ? _d(g['gain']) : 1.0,
      tm == null
          ? null
          : ToneMatch(
              _d(tm['sigma_L'] ?? 16.0),
              _d(tm['cov'] ?? 0.75),
              _d(tm['shade'] ?? 0.8),
              Set<String>.from((tm['parts'] as List?) ?? ['top', 'bottom']),
            ),
    );
  }

  /// Sample one figure's 5 colours (linear RGB, x gain) into out[o..o+15].
  /// [tone]: relative tone wanted at the figure (used only with toneMatch), as in the desktop's
  /// palettes.sample_many: per part a swatch choice (tone-weighted when opted in) then jitter.
  void sample(Rng rng, Float32List out, int o, {double? tone, double jitter = 6.0}) {
    for (var k = 0; k < 5; k++) {
      final sw = parts[k];
      int idx;
      final tm = toneMatch;
      if (tm != null && tone != null && tm.parts.contains(partNames[k])) {
        idx = _toneChoice(sw, tm, tone, rng.next());
      } else {
        final u = rng.next();
        idx = 0;
        while (idx < sw.n - 1 && sw.cdf[idx] <= u) {
          idx++;
        }
      }
      for (var c = 0; c < 3; c++) {
        final v = (sw.rgb[idx * 3 + c] + rng.normal() * jitter).clamp(0.0, 255.0);
        out[o + k * 3 + c] = (srgbToLinear(v / 255.0) * gain);
      }
    }
  }

  int _toneChoice(Swatches sw, ToneMatch tm, double tone, double u) {
    final want = ((tone - (1.0 - tm.cov)) / (tm.cov * tm.shade)).clamp(0.01, 1.3);
    final lw = lstar(want);
    var tot = 0.0;
    final wts = Float64List(sw.n);
    for (var i = 0; i < sw.n; i++) {
      final y =
          srgbToLinear(sw.rgb[i * 3] / 255) * lumaR +
          srgbToLinear(sw.rgb[i * 3 + 1] / 255) * lumaG +
          srgbToLinear(sw.rgb[i * 3 + 2] / 255) * lumaB;
      final ls = lstar(y * gain / paperYDefault);
      final z = (ls - lw) / tm.sigmaL;
      wts[i] = sw.w[i] * math.exp(-0.5 * z * z) + 1e-12;
      tot += wts[i];
    }
    var acc = 0.0;
    for (var i = 0; i < sw.n; i++) {
      acc += wts[i] / tot;
      if (u < acc) return i;
    }
    return sw.n - 1;
  }
}

/// Accent palette from a measured garment colour (desktop palettes.accent_group).
Map<String, dynamic> accentGroupJson(List<double> hueRgb8, Map baseGroup, Map? rule) {
  rule ??= {};
  final (h, l00, s0) = rgbToHls(hueRgb8[0] / 255, hueRgb8[1] / 255, hueRgb8[2] / 255);
  final s = math.max(s0, _d(rule['min_saturation'] ?? 0.0));
  // opt-in (v8.4+): a vivid accent even from a shadowed tie
  final l0 = math.max(l00, _d(rule['min_lightness'] ?? 0.0));
  final tops = <List<double>>[];
  for (final t in const [
    [0.0, 0.0, 4.0],
    [-0.12, 0.0, 3.0],
    [0.08, -0.1, 2.0],
    [-0.22, -0.1, 1.5],
    [0.18, -0.25, 1.0],
  ]) {
    final (r, g, b) = hlsToRgb(h, math.min(0.9, math.max(0.08, l0 + t[0])), math.min(1.0, math.max(0.0, s + t[1])));
    tops.add([r * 255, g * 255, b * 255, t[2]]);
  }
  final grp = <String, dynamic>{for (final e in baseGroup.entries) e.key as String: e.value};
  final top = <List<double>>[
    ...tops,
    [30, 28, 30, _d(rule['dark_weight'] ?? 0.8)],
    [236, 232, 224, _d(rule['light_weight'] ?? 0.5)],
  ];
  if (rule['tint_weight'] != null && _d(rule['tint_weight']) > 0) {
    final (r, g, b) = hlsToRgb(h, 0.78, math.min(1.0, s * 0.6));
    top.add([r * 255, g * 255, b * 255, _d(rule['tint_weight'])]);
  }
  grp['top'] = top;
  // opt-in (v8.1+): bottom_dark_weight < 1 dresses tie figures in the accent colour
  final bd = _d(rule['bottom_dark_weight'] ?? 1.0);
  grp['bottom'] = <List<double>>[
    ...tops.take(3),
    [28, 26, 28, 2 * bd],
    [70, 50, 44, 1 * bd],
  ];
  grp.remove('gain');
  // opt-in (v8.5+): lit accent figures as bright as the source colour
  if (rule['gain'] != null) grp['gain'] = _d(rule['gain']);
  grp.remove('tone_match');
  return grp;
}

class CoverageLut {
  final Map<String, (List<double>, List<double>)> curves = {};
  CoverageLut(Map groups) {
    for (final e in groups.entries) {
      final c = e.value as Map;
      curves[e.key as String] = (dl(c['nu']), dl(c['T_rel']));
    }
  }

  /// Dimensionless density nu for a relative tone (T decreases with nu).
  double nuFor(String g, double t) {
    final c = curves[g];
    if (c == null) return 0;
    final nu = c.$1, tr = c.$2;
    // np.interp(T, tr[::-1], nu[::-1], left=nu[-1], right=0)
    final n = tr.length;
    if (t < tr[n - 1]) return nu[n - 1];
    if (t > tr[0]) return 0.0;
    for (var i = n - 1; i > 0; i--) {
      final a = tr[i], b = tr[i - 1];
      if (t >= a && t <= b) {
        final u = b == a ? 0.0 : (t - a) / (b - a);
        return nu[i] + (nu[i - 1] - nu[i]) * u;
      }
    }
    return 0.0;
  }
}

class Style {
  final Map<String, dynamic> j;
  final String family;
  final Map<String, Map> groupsJson;
  final Map? accentParams;
  final CoverageLut lut;
  Style(this.j)
    : family = j['family'] as String,
      groupsJson = {for (final e in (j['palettes']['groups'] as Map).entries) e.key as String: e.value as Map},
      accentParams = j['palettes']['accent_params'] as Map?,
      lut = CoverageLut(j['coverage']['groups'] as Map);

  Map get regions => j['regions'] as Map;

  /// Density lookups use T^toneGamma (compensates the GPU's sRGB-space blending, see export_assets.py).
  double get toneGamma => (((j['mobile'] as Map?)?['tone_gamma']) as num?)?.toDouble() ?? 1.0;
  Map get framing => j['framing'] as Map;
  Map get light => j['light'] as Map;
  Map get placement => j['placement'] as Map;
  Map get scatter => j['scatter'] as Map;
  Map get background => j['background'] as Map;
  List<double> get aspect => dl(j['canvas']['aspect']);
  (double, double) get extent {
    final a = aspect;
    final m = math.max(a[0], a[1]);
    return (a[0] / m, a[1] / m);
  }

  List<double> get paperSrgb8 => dl(background['paper_srgb8']);
  double get paperY {
    final p = paperSrgb8;
    return srgbToLinear(p[0] / 255) * lumaR + srgbToLinear(p[1] / 255) * lumaG + srgbToLinear(p[2] / 255) * lumaB;
  }

  /// Palette groups for one artwork (accent group generated from the measured garment colour).
  Map<String, PaletteGroup> paletteGroups(List<double>? accentRgb8) {
    final out = <String, PaletteGroup>{};
    for (final e in groupsJson.entries) {
      out[e.key] = PaletteGroup.fromJson(e.value);
    }
    final dark = groupsJson['dark']!;
    if (accentRgb8 != null) {
      final rule = accentParams;
      Map gj;
      if (family == 'people') {
        gj = accentGroupJson(accentRgb8, dark, rule);
      } else {
        final g = accentGroupJson(accentRgb8, dark, null);
        gj = {...dark, 'top': g['top']};
      }
      final ag = (((j['mobile'] as Map?)?['accent_gain']) as num?)?.toDouble();
      if (ag != null) gj = {...gj, 'gain': ag};
      out['accent'] = PaletteGroup.fromJson(gj);
    } else {
      out['accent'] = out['dark']!;
    }
    return out;
  }

  double shadowScaleFor(String group, bool scatterLayer) {
    if (scatterLayer) return 1.0;
    final fg = _d(light['foreground_shadow_scale'] ?? 1.0);
    final gs = (light['group_shadow_scale'] as Map?) ?? const {};
    return fg * (gs.containsKey(group) ? _d(gs[group]) : 1.0);
  }
}

class AtlasAsset {
  final String id, pose, body;
  final double heading, elev, fh, ax, ay, massX, massY;
  final List<List<double>?> tiles; // 5 x [x, y, w, h, ox, oy]
  final List<double>? shadow;
  // 5 parts x levels x [x, y, w, h] in the overview sheet (tile minified by AtlasMeta.loLevels[level])
  List<List<List<double>>?> tilesLo = const [];
  AtlasAsset(
    this.id,
    this.pose,
    this.body,
    this.heading,
    this.elev,
    this.fh,
    this.ax,
    this.ay,
    this.massX,
    this.massY,
    this.tiles,
    this.shadow,
  );
}

class AtlasMeta {
  final String family;
  final double shadeMax, shadowScale;
  final List<AtlasAsset> assets;
  final Map<String, int> index = {};
  List<double> loLevels = const []; // minification factors of the overview sheet's mip chain
  AtlasMeta(this.family, this.shadeMax, this.shadowScale, this.assets) {
    for (var i = 0; i < assets.length; i++) {
      index[assets[i].id] = i;
    }
  }

  factory AtlasMeta.fromJson(Map j) {
    final list = <AtlasAsset>[];
    for (final a in j['assets'] as List) {
      final m = a as Map;
      final an = dl(m['anchor']), ms = dl(m['mass']);
      list.add(
        AtlasAsset(
          m['id'] as String,
          m['pose'] as String,
          m['body'] as String,
          _d(m['heading']),
          _d(m['elev']),
          _d(m['fh']),
          an[0],
          an[1],
          ms[0],
          ms[1],
          [for (final t in m['tiles'] as List) t == null ? null : dl(t)],
          m['shadow'] == null ? null : dl(m['shadow']),
        )..tilesLo = m['tiles_lo'] == null
            ? const []
            : [
                for (final t in m['tiles_lo'] as List)
                  t == null ? null : [for (final l in t as List) dl(l)],
              ],
      );
    }
    return AtlasMeta(j['family'] as String, _d(j['shade_max']), _d(j['shadow_scale']), list)
      ..loLevels = j['lo_levels'] == null ? const [] : dl(j['lo_levels']);
  }

  List<int> pool(String prefix) {
    final out = <int>[];
    for (var i = 0; i < assets.length; i++) {
      if (assets[i].id.startsWith(prefix)) out.add(i);
    }
    return out;
  }

  /// Sibling lookup: (elevation, body, pose, heading) -> asset index.
  late final Map<String, int> siblings = {
    for (var i = 0; i < assets.length; i++)
      _sibKey(assets[i].elev, assets[i].body, assets[i].pose, assets[i].heading.round() % 360): i,
  };
  static String _sibKey(double e, String b, String p, int h) => '${e.round()}|$b|$p|$h';
  int? sibling(int asset, String pose, int heading) {
    final a = assets[asset];
    return siblings[_sibKey(a.elev, a.body, pose, heading % 360)];
  }
}
