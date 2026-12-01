// Engine unit tests (host): determinism, no photo pixels in the output, density monotone in tone,
// raster utilities, BlazeFace decoding against the Python reference, gallery scene round trip.
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:crowd_art_mobile/engine/face.dart';
import 'package:crowd_art_mobile/engine/placement.dart';
import 'package:crowd_art_mobile/engine/raster.dart';
import 'package:crowd_art_mobile/engine/rng.dart';
import 'package:crowd_art_mobile/engine/scene.dart';
import 'package:crowd_art_mobile/engine/style.dart';
import 'package:crowd_art_mobile/engine/target.dart';
import 'package:crowd_art_mobile/render/scene_drawer.dart';
import 'package:flutter_test/flutter_test.dart';

import 'host_support.dart';

Target syntheticTarget({int w = 160, int h = 200, int group = gDark}) {
  final n = w * h;
  final t = Float32List(n), lo = Float32List(n), hi = Float32List(n);
  final g = Uint8List(n), act = Uint8List(n), disp = Float32List(n), W = Float32List(n);
  final nu = Float32List(n)..fillRange(0, n, double.nan);
  for (var y = 0; y < h; y++) {
    for (var x = 0; x < w; x++) {
      final i = y * w + x;
      t[i] = 0.25 + 0.75 * x / (w - 1); // dark on the left, paper on the right
      lo[i] = 0.011;
      hi[i] = 0.015;
      g[i] = group;
      act[i] = 1;
      disp[i] = 1;
      W[i] = 1;
    }
  }
  return Target(w, h, t, g, lo, hi, act, disp, W, nu, null, 0.8, 1.0);
}

void main() {
  group('rng', () {
    test('same seed, same stream; different seed, different stream', () {
      final a = Rng(42), b = Rng(42), c = Rng(43);
      final sa = List.generate(100, (_) => a.next()), sb = List.generate(100, (_) => b.next());
      final sc = List.generate(100, (_) => c.next());
      expect(sa, sb);
      expect(sa, isNot(sc));
      expect(sa.every((v) => v >= 0 && v < 1), isTrue);
      final r = Rng(7);
      final m = List.generate(20000, (_) => r.normal());
      final mean = m.reduce((x, y) => x + y) / m.length;
      expect(mean.abs(), lessThan(0.03));
    });
  });

  group('raster', () {
    test('EDT matches brute force', () {
      const w = 23, h = 17;
      final f = Uint8List(w * h);
      final r = Rng(1);
      for (var i = 0; i < 6; i++) {
        f[r.nextInt(w * h)] = 1;
      }
      final d = edt(f, w, h);
      for (var i = 0; i < w * h; i++) {
        var best = 1e9;
        for (var j = 0; j < w * h; j++) {
          if (f[j] == 0) continue;
          final dx = (i % w) - (j % w), dy = (i ~/ w) - (j ~/ w);
          best = math.min(best, math.sqrt((dx * dx + dy * dy).toDouble()));
        }
        expect(d[i], closeTo(best, 1e-4));
      }
    });
    test('erosion / dilation / fill holes', () {
      const w = 9, h = 9;
      final m = Uint8List(w * h);
      for (var y = 2; y < 7; y++) {
        for (var x = 2; x < 7; x++) {
          m[y * w + x] = 1;
        }
      }
      expect(count(erode(m, w, h, 1)), 9); // 5x5 -> 3x3
      expect(count(dilate(m, w, h, 1, square: true)), 49); // 5x5 -> 7x7
      final ring = Uint8List.fromList(m);
      ring[4 * w + 4] = 0;
      expect(count(fillHoles(ring, w, h)), 25);
      final (_, nl) = label(m, w, h);
      expect(nl, 1);
    });
    test('gaussian blur preserves the mean', () {
      final r = Rng(3);
      final x = Float32List.fromList(List.generate(64 * 48, (_) => r.next()));
      for (final s in [1.0, 6.0]) {
        final b = gaussianBlur(x, 64, 48, s);
        final m0 = x.reduce((a, b) => a + b) / x.length, m1 = b.reduce((a, b) => a + b) / b.length;
        expect(m1, closeTo(m0, 0.01));
      }
    });
  });

  group('engine', () {
    late final engine = loadEngine();

    test('placement density is monotone in tone (darker -> more figures)', () {
      final st = engine.styles['people']!;
      final sc = placeScene(syntheticTarget(), st, engine.atlases['people']!, const UserSettings(), scatter: false);
      final bins = List.filled(5, 0);
      for (var i = 0; i < sc.n; i++) {
        // visual mass sits at the sampled point; bin by feet x (offset is small vs the bin width)
        final b = ((sc.x[i] / (160 / 200)) * 5).floor().clamp(0, 4);
        bins[b]++;
      }
      // ignore: avoid_print
      print('figures per tone band (dark -> light): $bins');
      for (var k = 0; k < 4; k++) {
        expect(bins[k], greaterThanOrEqualTo(bins[k + 1]), reason: 'band $k vs ${k + 1}: $bins');
      }
      expect(bins[0], greaterThan(3 * math.max(1, bins[4])));
    });

    test('same photo + settings + seed => identical scene; another seed differs', () {
      setFixturePhoto(engine, 'pair_01');
      final a = engine.compose('people', const UserSettings(seed: 11));
      final b = engine.compose('people', const UserSettings(seed: 11));
      final c = engine.compose('people', const UserSettings(seed: 12));
      expect(a.scene.contentHash(), b.scene.contentHash());
      expect(a.scene.contentHash(), isNot(c.scene.contentHash()));
      // and through a fresh engine (cold analysis cache)
      final e2 = loadEngine();
      setFixturePhoto(e2, 'pair_01');
      expect(e2.compose('people', const UserSettings(seed: 11)).scene.contentHash(), a.scene.contentHash());
    });

    test('scene round-trips through its binary form (gallery)', () {
      setFixturePhoto(engine, 'dev_03'); // public-domain portrait (the repository leaves celebrity photos out)
      final s = engine.compose('pin_nails', const UserSettings()).scene;
      final s2 = Scene.fromBytes(s.toBytes());
      expect(s2.n, s.n);
      expect(s2.contentHash(), s.contentHash());
    });

    test('the scene carries no image data: its size depends on the motif count only', () {
      setFixturePhoto(engine, 'pair_02');
      final s = engine.compose('people', const UserSettings()).scene;
      expect(s.toBytes().length, 16 + s.n * (4 * 3 + 4 + 60 + 4 + 2));
    });
  });

  testWidgets('no photo pixels: outside every motif and shadow the render is exactly the paper',
      (tester) async {
    await tester.runAsync(() async {
      final e = loadEngine();
      setFixturePhoto(e, 'pair_01');
      final r = e.compose('butterflies', const UserSettings());
      final kit = await loadKit(e, 'butterflies');
      final d = SceneDrawer(r.scene, kit);
      const long = 500;
      final full = await d.renderImage(long);
      // paper only: same drawer with an empty scene
      final empty = Scene(0, r.scene.extentX, r.scene.extentY, Float32List(0), Float32List(0), Float32List(0),
          Int32List(0), Float32List(0), Float32List(0), Uint8List(0), Uint8List(0));
      final paperImg = await SceneDrawer(empty, kit).renderImage(long);
      final a = (await full.toByteData(format: ui.ImageByteFormat.rawRgba))!.buffer.asUint8List();
      final b = (await paperImg.toByteData(format: ui.ImageByteFormat.rawRgba))!.buffer.asUint8List();
      final w = full.width, h = full.height;
      final covered = Uint8List(w * h);
      for (var i = 0; i < r.scene.n; i++) {
        final as = kit.meta.assets[r.scene.asset[i]];
        final hp = r.scene.h[i] * long;
        final rad = (2.0 * hp).ceil() + 2;
        final cx = (r.scene.x[i] * long).round(), cy = (r.scene.y[i] * long).round();
        for (var y = math.max(0, cy - rad); y < math.min(h, cy + rad); y++) {
          for (var x = math.max(0, cx - rad); x < math.min(w, cx + rad); x++) {
            covered[y * w + x] = 1;
          }
        }
        expect(as.fh, greaterThan(0));
      }
      var free = 0, diff = 0;
      for (var p = 0; p < w * h; p++) {
        if (covered[p] != 0) continue;
        free++;
        for (var c = 0; c < 3; c++) {
          if ((a[p * 4 + c] - b[p * 4 + c]).abs() > 1) {
            diff++;
            break;
          }
        }
      }
      // ignore: avoid_print
      print('uncovered pixels: $free, differing from bare paper: $diff');
      expect(free, greaterThan(w * h ~/ 100));
      expect(diff, 0);
    });
  });

  test('BlazeFace decoding matches the Python reference', () {
    for (final name in ['pair_01', 'dev_00']) {
      final reg = readF32('test/fixtures/$name/blaze1_reg.f32');
      final cls = readF32('test/fixtures/$name/blaze1_cls.f32');
      final ref = jsonDecode(File('test/fixtures/$name/face.json').readAsStringSync()) as Map;
      final src = loadPhoto(name);
      final s = math.max(src.w, src.h).toDouble();
      final kp = decodeBlazeForTest(reg, cls, (src.w - s) / 2, (src.h - s) / 2, s);
      final want = (ref['pass1_kp'] as List).cast<List>();
      for (var k = 0; k < 2; k++) {
        expect(kp[2 * k], closeTo((want[k][0] as num).toDouble(), 0.5));
        expect(kp[2 * k + 1], closeTo((want[k][1] as num).toDouble(), 0.5));
      }
    }
  });
}
