// Engine facade: photo analysis (cached per photo and framing) -> tone target -> placement.
// Synchronous pure Dart; the app runs it inside a long-lived worker isolate (lib/engine/worker.dart).
import 'dart:convert';
import 'dart:math' as math;
import 'dart:typed_data';

import 'aerial.dart';
import 'analysis.dart';
import 'edits.dart';
import 'placement.dart';
import 'raster.dart';
import 'scene.dart';
import 'style.dart';
import 'target.dart';

class EngineResult {
  final Scene scene;
  final Map<String, double> timings;
  final Map<String, dynamic> info;
  EngineResult(this.scene, this.timings, this.info);
}

class CrowdEngine {
  final Map<String, Style> styles = {};
  final Map<String, AtlasMeta> atlases = {};
  SourceImage? _src;
  FaceResult? _face;
  PartProbs? _probs;
  final Map<String, Fields> _fields = {};
  final int analysisLong;

  CrowdEngine({this.analysisLong = 1024});

  void addFamily(String family, String styleJson, String atlasJson) {
    styles[family] = Style(jsonDecode(styleJson) as Map<String, dynamic>);
    atlases[family] = AtlasMeta.fromJson(jsonDecode(atlasJson) as Map);
  }

  void setPhoto(SourceImage src, FaceResult? face, PartProbs? probs) {
    _src = src;
    _face = face;
    _probs = probs;
    _fields.clear();
  }

  bool get hasPhoto => _src != null;
  FaceResult? get face => _face;

  Fields fieldsFor(String family, [List<double>? frame]) {
    final st = styles[family]!;
    final key = jsonEncode([
      st.framing['eye_mid_canvas'],
      st.framing['interocular_canvas'],
      st.j['canvas'],
      (st.regions['face'] as Map?)?['illum_sigma_iod'],
      (st.placement['aerial'] as Map?)?['landmarks'],
      frame,
    ]);
    return _fields.putIfAbsent(
        key, () => analyze(_src!, _face, _probs, st, analysisLong: analysisLong, frameRect: frame));
  }

  EngineResult compose(String family, UserSettings user, {CaptionMask? caption}) {
    final sw = Stopwatch()..start();
    final t = <String, double>{};
    final f = fieldsFor(family, user.frame);
    t['analysis_s'] = sw.elapsedMicroseconds / 1e6;
    sw.reset();
    final st = styles[family]!;
    if (st.j['engine'] == 'aerial') {
      // Stage 29: the aerial crowd draws the portrait (no tone target); port of crowd_art/sampling/aerial.py
      final r = buildAerialScene(f, st, atlases[family]!, user);
      t['placement_s'] = sw.elapsedMicroseconds / 1e6;
      return EngineResult(r.scene, t, {
        'mode': f.mode,
        'figures': r.scene.n,
        'preset_id': st.j['preset_id'],
        'eyes_canvas': [f.eyeLx, f.eyeLy, f.eyeRx, f.eyeRy],
        'effects': r.effects,
        'n_chain': r.nChain,
        ...f.info,
      });
    }
    final tgt = makeTarget(f, st, user, caption: caption);
    t['target_s'] = sw.elapsedMicroseconds / 1e6;
    sw.reset();
    final scene = placeScene(tgt, st, atlases[family]!, user);
    t['placement_s'] = sw.elapsedMicroseconds / 1e6;
    return EngineResult(scene, t, {
      'mode': f.mode,
      'figures': scene.n,
      'groups': () {
        final c = <String, int>{};
        for (var i = 0; i < scene.n; i++) {
          c[groupNames[scene.group[i]]] = (c[groupNames[scene.group[i]]] ?? 0) + 1;
        }
        return c;
      }(),
      'accent_rgb8': f.accentRgb8,
      'preset_id': st.j['preset_id'],
      'eyes_canvas': [f.eyeLx, f.eyeLy, f.eyeRx, f.eyeRy],
      ...f.info,
    });
  }

  /// Redo one painted area of [current] (the last record of user.corrections), keeping every other
  /// motif exactly where it is (port of crowd_art/editing.py, without the optimiser).
  EngineResult correct(String family, UserSettings user, Scene current, int step, {CaptionMask? caption}) {
    final sw = Stopwatch()..start();
    final corr = user.corrections.last;
    final kind = corr['kind'] as String;
    final f = fieldsFor(family, user.frame);
    final st = styles[family]!;
    if (st.j['engine'] == 'aerial') throw StateError('area corrections are not available for the aerial style yet');
    final atlas = atlases[family]!;
    final tgt = makeTarget(f, st, user, caption: caption);
    final w = tgt.w, h = tgt.h, A = math.max(w, h);
    final area = rasterizeStrokes(corr['strokes'] as List, w, h);
    if (!any(area)) throw StateError('the selected area is empty');
    // motifs whose visual mass lies in the area
    final keep = <int>[];
    var removed = 0;
    for (var i = 0; i < current.n; i++) {
      final a = atlas.assets[current.asset[i]];
      final mx = ((current.x[i] + a.massX * current.h[i]) * A).floor();
      final my = ((current.y[i] + a.massY * current.h[i]) * A).floor();
      final inside = mx >= 0 && mx < w && my >= 0 && my < h && area[my * w + mx] != 0;
      final drop = inside && (current.layer[i] == 0 || kind == 'remove' || kind == 'fill');
      if (drop) {
        removed++;
      } else {
        keep.add(i);
      }
    }
    Scene? fresh;
    if (kind != 'remove') {
      final act = Uint8List(w * h);
      var anyA = false;
      for (var i = 0; i < w * h; i++) {
        if (tgt.active[i] != 0 && area[i] != 0) {
          act[i] = 1;
          anyA = true;
        }
      }
      if (anyA) {
        final loc = Target(w, h, tgt.tRel, tgt.group, tgt.hLo, tgt.hHi, act, tgt.disp, tgt.W, tgt.nuFix,
            tgt.accentRgb8, tgt.paperY, tgt.density);
        fresh = placeScene(loc, st, atlas, user.copyWith(seed: user.seed + 7919 * step), scatter: false);
      }
    }
    // new motifs keep clear of the foreground motifs that stay
    final minSep = ((st.placement['min_sep'] ?? 0.18) as num).toDouble();
    final add = <int>[];
    if (fresh != null && fresh.n > 0) {
      const cell = 0.01;
      final grid = <int, List<int>>{};
      int key(int cx, int cy) => cx * 100003 + cy;
      for (final i in keep) {
        if (current.layer[i] != 0) continue;
        (grid[key((current.x[i] / cell).floor(), (current.y[i] / cell).floor())] ??= []).add(i);
      }
      for (var j = 0; j < fresh.n; j++) {
        final r = minSep * fresh.h[j];
        final cx = (fresh.x[j] / cell).floor(), cy = (fresh.y[j] / cell).floor();
        final rc = (r / cell).ceil();
        var ok = true;
        for (var dx = -rc; dx <= rc && ok; dx++) {
          for (var dy = -rc; dy <= rc && ok; dy++) {
            for (final i in grid[key(cx + dx, cy + dy)] ?? const <int>[]) {
              final ex = current.x[i] - fresh.x[j], ey = current.y[i] - fresh.y[j];
              if (ex * ex + ey * ey < r * r) {
                ok = false;
                break;
              }
            }
          }
        }
        if (ok) add.add(j);
      }
    }
    // merge in painter order (feet y)
    final n = keep.length + add.length;
    final src = <(Scene, int)>[for (final i in keep) (current, i), for (final j in add) (fresh!, j)];
    src.sort((a, b) => a.$1.y[a.$2].compareTo(b.$1.y[b.$2]));
    final x = Float32List(n), y = Float32List(n), hh = Float32List(n), sk = Float32List(n);
    final asset = Int32List(n), cols = Float32List(n * 15);
    final group = Uint8List(n), layer = Uint8List(n);
    for (var k = 0; k < n; k++) {
      final (sc, i) = src[k];
      x[k] = sc.x[i];
      y[k] = sc.y[i];
      hh[k] = sc.h[i];
      sk[k] = sc.shadowK[i];
      asset[k] = sc.asset[i];
      group[k] = sc.group[i];
      layer[k] = sc.layer[i];
      cols.setRange(k * 15, k * 15 + 15, sc.colors, i * 15);
    }
    final out = Scene(n, current.extentX, current.extentY, x, y, hh, asset, cols, sk, group, layer);
    return EngineResult(out, {'correct_s': sw.elapsedMicroseconds / 1e6}, {
      'figures': n,
      'removed': removed,
      'added': add.length,
      'kind': kind,
    });
  }
}
