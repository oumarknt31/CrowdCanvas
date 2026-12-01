// AOT timing of the pure-Dart engine (analysis + target + placement) on the development host:
//   dart compile exe tool/bench_engine.dart -o build/bench && build/bench pair_01 harry_kane
// (an approximation of phone CPU time; the app runs the same code AOT-compiled in an isolate)
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:crowd_art_mobile/engine/analysis.dart';
import 'package:crowd_art_mobile/engine/engine.dart';
import 'package:crowd_art_mobile/engine/face.dart';
import 'package:crowd_art_mobile/engine/prof.dart';
import 'package:crowd_art_mobile/engine/target.dart';
import 'package:image/image.dart' as img;

void main(List<String> args) {
  Prof.on = true;
  final e = CrowdEngine();
  for (final f in ['people', 'butterflies', 'pin_nails', 'aerial']) {
    e.addFamily(f, File('assets/styles/$f.json').readAsStringSync(), File('assets/motifs/$f/atlas.json').readAsStringSync());
  }
  for (final name in args.isEmpty ? ['pair_01'] : args) {
    final im = img.decodeJpg(File('test/fixtures/$name/photo.jpg').readAsBytesSync())!;
    final rgb = Uint8List(im.width * im.height * 3);
    var o = 0;
    for (final p in im) {
      rgb[o++] = p.r.toInt();
      rgb[o++] = p.g.toInt();
      rgb[o++] = p.b.toInt();
    }
    final raw = Float32List.view(Uint8List.fromList(File('test/fixtures/$name/seg_raw.f32').readAsBytesSync()).buffer);
    final src = SourceImage(im.width, im.height, rgb);
    final sw = Stopwatch()..start();
    final sel = selfieInput(src);
    final probs = softmaxParts(raw, 256);
    final prep = sw.elapsedMilliseconds;
    e.setPhoto(src, FaceResult.fromJson(jsonDecode(File('test/fixtures/$name/face.json').readAsStringSync()) as Map), probs);
    for (final f in (Platform.environment['FAMS'] ?? 'people,butterflies,pin_nails').split(',')) {
      sw.reset();
      Prof.us.clear();
      Prof.start();
      final r = e.compose(f, const UserSettings());
      stdout.writeln('$name $f: ${r.scene.n} figures in ${sw.elapsedMilliseconds} ms ${r.timings} (model pre/post ${prep} ms, ${sel.length})');
      stdout.writeln('   ' + (Prof.us.entries.toList()..sort((a, b) => b.value - a.value)).take(10).map((e) => '${e.key} ${e.value ~/ 1000}').join(', '));
    }
  }
}
