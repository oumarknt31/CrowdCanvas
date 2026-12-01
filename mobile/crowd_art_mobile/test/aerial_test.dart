// Stage 29: the aerial crowd on the phone (port of the desktop v5 engine), Reframe and Effects.
import 'package:crowd_art_mobile/engine/landmarks.dart' as lmk;
import 'package:crowd_art_mobile/engine/target.dart';
import 'package:flutter_test/flutter_test.dart';

import 'host_support.dart';

void main() {
  final e = loadEngine();
  setFixturePhoto(e, 'img_2807');
  final base = e.compose('aerial', const UserSettings());

  test('aerial portrait: face mesh framing, feature files, a drawing-sized crowd, deterministic', () {
    expect(base.info['eye_source'], 'mediapipe_iris');
    expect(base.scene.n, inInclusiveRange(800, 6000));
    expect(base.info['n_chain'] as int, greaterThan(150));
    final again = e.compose('aerial', const UserSettings());
    expect(again.scene.toBytes(), base.scene.toBytes());
  });

  test('reframe: the automatic frame fed back is the same portrait; a wider frame makes the face smaller', () {
    final auto = [for (final v in base.info['auto_frame_rect'] as List) (v as num).toDouble()];
    final same = e.compose('aerial', UserSettings(frame: auto));
    expect(same.info['framing_source'], 'manual');
    expect(same.scene.n, base.scene.n);
    final wide = [auto[0] - 0.25 * auto[2], auto[1] - 0.25 * auto[3], 1.5 * auto[2], 1.5 * auto[3]];
    final w = e.compose('aerial', UserSettings(frame: wide));
    final iod0 = (base.info['iod_canvas_px'] as num).toDouble(), iod1 = (w.info['iod_canvas_px'] as num).toDouble();
    expect(iod1 / iod0, closeTo(1 / 1.5, 0.02));
  });

  test('effects: Off removes them; a manual direction is respected', () {
    final off = e.compose('aerial', const UserSettings(effects: {'mode': 'off'}));
    expect(off.info['effects'], isEmpty);
    final custom = e.compose('aerial', const UserSettings(effects: {
      'mode': 'custom',
      'disperse': {'on': true, 'dir': 225, 'amount': 0.8},
      'stream': {'on': true, 'dir': 135, 'kind': 'entry', 'amount': 0.8},
      'open_side': {'on': false},
    }));
    final fx = {for (final m in (custom.info['effects'] as List).cast<Map>()) m['kind']: m};
    expect(fx['disperse']!['dir'], 225.0);
    expect(fx['disperse']!['auto'], false);
    expect(fx['stream']!['stream_kind'], 'entry');
    expect(fx.containsKey('open_side'), false);
  });

  test('face size is turn-robust (3-D eye-corner span)', () {
    final p = List<double>.filled(478 * 3, 0);
    void set(int i, double x, double y, double z) {
      p[i * 3] = x;
      p[i * 3 + 1] = y;
      p[i * 3 + 2] = z;
    }

    set(lmk.irisL[0], 0, 0, 0);
    set(lmk.irisR[0], 100, 0, 0);
    set(33, -18, 0, 0);
    set(263, 118, 0, 0);
    expect(lmk.faceIod(p), closeTo(100, 1e-6));
    set(lmk.irisR[0], 70, 0, 0);
    set(263, 80, 0, 92);
    expect(lmk.faceIod(p), greaterThan(95));
  });
}
