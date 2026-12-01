// Development aid (only with --dart-define=EVIDENCE=true): renders every bundled sample and every
// photo in <Documents>/evidence_inputs in all three materials at 1402 px with the real GPU path
// and writes PNGs + timings to <Documents>/evidence_out. Not reachable in normal use.
import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';
import 'package:path_provider/path_provider.dart';

import '../engine/target.dart';
import 'studio.dart';

const evidenceMode = bool.fromEnvironment('EVIDENCE');

Future<void> runEvidence() async {
  final docs = await getApplicationDocumentsDirectory();
  final out = Directory('${docs.path}/evidence_out')..createSync(recursive: true);
  final inputs = <String, Uint8List>{
    for (final s in ['sample_1', 'sample_2']) s: (await rootBundle.load('assets/samples/$s.jpg')).buffer.asUint8List(),
  };
  final extra = Directory('${docs.path}/evidence_inputs');
  if (extra.existsSync()) {
    for (final f in extra.listSync().whereType<File>()) {
      inputs[f.uri.pathSegments.last.split('.').first] = f.readAsBytesSync();
    }
  }
  final log = <String, dynamic>{};
  for (final e in inputs.entries) {
    final sw = Stopwatch()..start();
    final s = await Studio.instance.openPhoto(e.value);
    final open = sw.elapsedMilliseconds;
    for (final f in families) {
      sw.reset();
      final a = await Studio.instance.compose(f, const UserSettings());
      final compose = sw.elapsedMilliseconds;
      sw.reset();
      final img = await a.drawer.renderImage(1402);
      final png = await img.toByteData(format: ui.ImageByteFormat.png);
      img.dispose();
      File('${out.path}/${e.key}_$f.png').writeAsBytesSync(png!.buffer.asUint8List());
      log['${e.key}_$f'] = {
        'figures': a.scene.n,
        'open_photo_ms': open,
        'compose_ms': compose,
        'render_1402_ms': sw.elapsedMilliseconds,
        'face': s.face?.toJson(),
        'timings': a.timings,
      };
      debugPrint('evidence ${e.key} $f: ${a.scene.n} figures compose $compose ms');
    }
  }
  File('${out.path}/log.json').writeAsStringSync(const JsonEncoder.withIndent(' ').convert(log));
  debugPrint('evidence done: ${out.path}');
}
