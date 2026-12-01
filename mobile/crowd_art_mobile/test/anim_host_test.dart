// Renders assembly-animation frames (same drawer as the app) for inspection:
//   flutter test test/anim_host_test.dart  -> build/host_renders/anim_<family>_<t>.png
import 'dart:ui' as ui;

import 'package:crowd_art_mobile/engine/animation.dart';
import 'package:crowd_art_mobile/engine/target.dart';
import 'package:crowd_art_mobile/render/scene_drawer.dart';
import 'package:flutter_test/flutter_test.dart';

import 'host_support.dart';

void main() {
  testWidgets('animation frames', (tester) async {
    await tester.runAsync(() async {
      final e = loadEngine();
      setFixturePhoto(e, 'pair_01');
      for (final fam in families) {
        final r = e.compose(fam, const UserSettings());
        final kit = await loadKit(e, fam);
        final d = SceneDrawer(r.scene, kit);
        final asm = Assembly(r.scene, kit.meta);
        for (final t in [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, asm.duration]) {
          d.layoutFrame(asm, t, pxPerRef: 640 / (r.scene.extentX * kRefLong));
          const w = 640;
          final h = (w * r.scene.extentY / r.scene.extentX).round();
          final rec = ui.PictureRecorder();
          final c = ui.Canvas(rec);
          c.scale(w / (r.scene.extentX * kRefLong));
          d.drawFrame(c, lo: d.useLo(w / (r.scene.extentX * kRefLong)));
          final img = await rec.endRecording().toImage(w, h);
          await savePng(img, 'build/host_renders/anim_${fam}_${t.toStringAsFixed(1)}.png');
        }
      }
    });
  }, timeout: const Timeout(Duration(minutes: 10)));
}
