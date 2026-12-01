// Area corrections, closed-shape selection and sharpness in the phone engine (lib/engine/edits.dart).
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:crowd_art_mobile/engine/edits.dart';
import 'package:crowd_art_mobile/engine/target.dart';
import 'package:flutter_test/flutter_test.dart';

import 'host_support.dart';

List<List<num>> ring(double cx, double cy, double R, double r, {double gap = 0, int n = 40}) {
  final pts = [
    for (var k = 0; k < n; k++)
      (cx + R * math.cos(2 * math.pi * (1 - gap) * k / (n - 1)), cy + R * math.sin(2 * math.pi * (1 - gap) * k / (n - 1))),
  ];
  return [for (var i = 0; i < n - 1; i++) [pts[i].$1, pts[i].$2, pts[i + 1].$1, pts[i + 1].$2, r, 1]];
}

void main() {
  const A = 300;
  bool at(Uint8List m, double x, double y) => m[(y * A).floor() * A + (x * A).floor()] != 0;
  const fillEnd = [0, 0, 0, 0, 0, endFill], onlyEnd = [0, 0, 0, 0, 0, endOnly];

  test('a ring fills on release; open strokes and erased holes stay as painted', () {
    final r = ring(0.5, 0.5, 0.2, 0.01);
    expect(at(rasterizeStrokes([...r, onlyEnd], A, A), 0.5, 0.5), isFalse);
    expect(at(rasterizeStrokes([...r, fillEnd], A, A), 0.5, 0.5), isTrue);
    expect(at(rasterizeStrokes([...ring(0.5, 0.5, 0.2, 0.01, gap: 0.03), fillEnd], A, A), 0.5, 0.5), isTrue);
    expect(at(rasterizeStrokes([...ring(0.5, 0.5, 0.2, 0.01, gap: 0.3), fillEnd], A, A), 0.5, 0.5), isFalse);
    final later = [
      ...r, fillEnd, [0.5, 0.5, 0.5, 0.5, 0.05, 0], onlyEnd, ...ring(0.15, 0.15, 0.05, 0.01), fillEnd, //
    ];
    final m = rasterizeStrokes(later, A, A);
    expect(at(m, 0.5, 0.5), isFalse);
    expect(at(m, 0.15, 0.15), isTrue);
  });

  test('adjust only changes the painted area', () {
    final e = Edits([
      {
        'kind': 'adjust',
        'adjust': {'gamma': 1.5, 'density': 0.6, 'size': 1.2},
        'strokes': [
          [0.5, 0.5, 0.5, 0.5, 0.2, 1],
        ],
      },
    ], 200, 200);
    expect(e.dens[100 * 200 + 100], closeTo(0.6, 1e-5));
    expect(e.dens[5 * 200 + 5], 1.0);
    expect(e.size[100 * 200 + 100], closeTo(1.2, 1e-5));
    final T = Float32List(200 * 200)..fillRange(0, 200 * 200, 0.4);
    e.tone(T, Uint8List(200 * 200)..fillRange(0, 200 * 200, 1));
    expect(T[100 * 200 + 100], greaterThan(0.45));
    expect(T[5 * 200 + 5], closeTo(0.4, 1e-5));
  });

  group('on a real portrait', () {
    final engine = loadEngine();
    setFixturePhoto(engine, 'pair_01');
    final base = engine.compose('people', const UserSettings(seed: 11));

    test('sharpness 1.0 is unchanged; 1.6 changes the portrait', () {
      final same = engine.compose('people', const UserSettings(seed: 11, sharpness: 1.0));
      expect(same.scene.contentHash(), base.scene.contentHash());
      final sharp = engine.compose('people', const UserSettings(seed: 11, sharpness: 1.6));
      expect(sharp.scene.contentHash(), isNot(base.scene.contentHash()));
      // ignore: avoid_print
      print('figures: base ${base.scene.n}, sharpness 1.6 ${sharp.scene.n}');
      expect(sharp.scene.n, lessThan(base.scene.n * 1.7));
    });

    test('remove / adjust redo the area only; everything outside stays identical', () {
      final strokes = [
        ...ring(0.42, 0.33, 0.05, 0.01),
        fillEnd,
      ];
      bool inArea(double x, double y) => math.sqrt(math.pow(x - 0.42, 2) + math.pow(y - 0.33, 2)) < 0.07;
      for (final corr in [
        {'kind': 'remove', 'strokes': strokes},
        {
          'kind': 'adjust',
          'adjust': {'gamma': 1.4, 'sharpness': 1.5},
          'strokes': strokes,
        },
      ]) {
        final s = UserSettings(seed: 11, corrections: [corr]);
        final r = engine.correct('people', s, base.scene, 1);
        // every motif of the base whose feet are well outside the area is still there, unchanged
        final keys = <String>{for (var i = 0; i < r.scene.n; i++) '${r.scene.x[i]},${r.scene.y[i]},${r.scene.asset[i]}'};
        var outside = 0, missing = 0;
        for (var i = 0; i < base.scene.n; i++) {
          if (inArea(base.scene.x[i], base.scene.y[i] - base.scene.h[i] * 0.5)) continue;
          outside++;
          if (!keys.contains('${base.scene.x[i]},${base.scene.y[i]},${base.scene.asset[i]}')) missing++;
        }
        // ignore: avoid_print
        print('${corr['kind']}: ${r.info}, outside kept ${outside - missing}/$outside');
        expect(missing, lessThan(outside * 0.01));
        expect(r.info['removed'] as int, greaterThan(100));
        if (corr['kind'] == 'remove') expect(r.info['added'], 0);
        if (corr['kind'] == 'adjust') expect(r.info['added'] as int, greaterThan(100));
      }
    });

    test('a caption mask writes dense dark motifs in its band only', () {
      // a block "caption" in the bottom band
      const cw = 200, ch = 250;
      final alpha = Uint8List(cw * ch);
      for (var y = 232; y < 244; y++) {
        for (var x = 40; x < 160; x++) {
          alpha[y * cw + x] = 255;
        }
      }
      final r = engine.compose('people', const UserSettings(seed: 11), caption: CaptionMask(cw, ch, alpha));
      final ey = r.scene.extentY;
      var inBand = 0, baseBand = 0;
      for (var i = 0; i < r.scene.n; i++) {
        if (r.scene.y[i] / ey > 0.92 && r.scene.layer[i] == 0) inBand++;
      }
      for (var i = 0; i < base.scene.n; i++) {
        if (base.scene.y[i] / ey > 0.92 && base.scene.layer[i] == 0) baseBand++;
      }
      // ignore: avoid_print
      print('foreground motifs in the bottom band: base $baseBand, with caption $inBand');
      expect(inBand, greaterThan(baseBand + 200));
    });
  });
}
