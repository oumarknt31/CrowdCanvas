// Host-side helpers for tests: load bundled assets from disk, decode fixture photos with the
// pure-Dart `image` package, and build engine inputs from the precomputed model outputs.
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:crowd_art_mobile/engine/analysis.dart';
import 'package:crowd_art_mobile/engine/engine.dart';
import 'package:crowd_art_mobile/engine/face.dart';
import 'package:crowd_art_mobile/render/scene_drawer.dart';
import 'package:image/image.dart' as img;

const families = ['people', 'butterflies', 'pin_nails', 'aerial'];

String assetText(String p) => File('assets/$p').readAsStringSync();

CrowdEngine loadEngine({int analysisLong = 1024}) {
  final e = CrowdEngine(analysisLong: analysisLong);
  for (final f in families) {
    e.addFamily(f, assetText('styles/$f.json'), assetText('motifs/$f/atlas.json'));
  }
  return e;
}

SourceImage loadPhoto(String name) {
  final im = img.decodeJpg(File('test/fixtures/$name/photo.jpg').readAsBytesSync())!;
  final rgb = Uint8List(im.width * im.height * 3);
  var o = 0;
  for (final p in im) {
    rgb[o++] = p.r.toInt();
    rgb[o++] = p.g.toInt();
    rgb[o++] = p.b.toInt();
  }
  return SourceImage(im.width, im.height, rgb);
}

FaceResult loadFace(String name) =>
    FaceResult.fromJson(jsonDecode(File('test/fixtures/$name/face.json').readAsStringSync()) as Map);

Float32List readF32(String path) {
  final b = File(path).readAsBytesSync();
  return Float32List.view(Uint8List.fromList(b).buffer);
}

PartProbs loadProbs(String name) => softmaxParts(readF32('test/fixtures/$name/seg_raw.f32'), 256);

void setFixturePhoto(CrowdEngine e, String name) => e.setPhoto(loadPhoto(name), loadFace(name), loadProbs(name));

Future<ui.Image> decodeFile(String path) async {
  final codec = await ui.instantiateImageCodec(File(path).readAsBytesSync());
  return (await codec.getNextFrame()).image;
}

Future<MotifKit> loadKit(CrowdEngine e, String family) async {
  return MotifKit(family, await decodeFile('assets/motifs/$family/figures.png'),
      await decodeFile('assets/motifs/$family/shadows.png'), await decodeFile('assets/paper/$family.jpg'),
      e.atlases[family]!, e.styles[family]!,
      figuresLo: await decodeFile('assets/motifs/$family/figures_lo.png'));
}

Future<void> savePng(ui.Image im, String path) async {
  final bd = await im.toByteData(format: ui.ImageByteFormat.png);
  File(path)
    ..parent.createSync(recursive: true)
    ..writeAsBytesSync(bd!.buffer.asUint8List());
}
