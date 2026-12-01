// Renders the fixture portraits in every style to build/host_renders/*.png with the same
// drawRawAtlas code the app uses (flutter_tester's software backend). Development harness:
//   flutter test test/render_host_test.dart --dart-define=PHOTOS=pair_01 --dart-define=LONG=1402
import 'dart:convert';
import 'dart:io';

import 'package:crowd_art_mobile/engine/target.dart';
import 'package:crowd_art_mobile/render/scene_drawer.dart';
import 'package:flutter_test/flutter_test.dart';

import 'host_support.dart';

void main() {
  const photos = String.fromEnvironment('PHOTOS', defaultValue: 'pair_01');
  const fams = String.fromEnvironment('FAMILIES', defaultValue: 'people');
  const long = int.fromEnvironment('LONG', defaultValue: 1402);
  testWidgets('host renders', (tester) async {
    await tester.runAsync(() async {
      final e = loadEngine();
      for (final name in photos.split(',')) {
        final sw = Stopwatch()..start();
        setFixturePhoto(e, name);
        for (final fam in fams.split(',')) {
          final r = e.compose(fam, const UserSettings());
          final kit = await loadKit(e, fam);
          if (const bool.fromEnvironment('DUMP')) {
            final sc = r.scene;
            File('build/host_renders/${name}_$fam.scene.json').writeAsStringSync(jsonEncode({
              'x': sc.x, 'y': sc.y, 'h': sc.h,
              'asset': [for (var i = 0; i < sc.n; i++) e.atlases[fam]!.assets[sc.asset[i]].id],
              'colors': sc.colors, 'group': sc.group, 'layer': sc.layer,
            }));
          }
          final d = SceneDrawer(r.scene, kit);
          final t0 = sw.elapsedMilliseconds;
          final im = await d.renderImage(long);
          await savePng(im, 'build/host_renders/${name}_$fam.png');
          stdout.writeln('$name $fam: ${r.scene.n} figures, timings ${r.timings}, render ${sw.elapsedMilliseconds - t0} ms, info ${r.info}');
        }
      }
    });
  }, timeout: const Timeout(Duration(minutes: 20)));
}
