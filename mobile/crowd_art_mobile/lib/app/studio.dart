// App services: motif kits (sprite sheets as GPU images), the on-device analysis models, the
// engine worker isolate, photo decoding. One instance for the app's lifetime.
import 'dart:async';
import 'dart:convert';
import 'dart:math' as math;
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/services.dart';

import '../engine/analysis.dart';
import '../engine/edits.dart';
import '../engine/scene.dart';
import '../engine/style.dart';
import '../engine/target.dart';
import '../engine/worker.dart';
import '../ml/models.dart';
import '../render/scene_drawer.dart';

const families = ['people', 'aerial', 'butterflies', 'pin_nails'];

String familyTitle(String f) => switch (f) {
  'people' => 'People',
  'butterflies' => 'Butterflies',
  'pin_nails' => 'Pin nails',
  'aerial' => 'Aerial crowd',
  _ => f,
};

String familyLine(String f) => switch (f) {
  'people' => 'Thousands of tiny passers-by',
  'butterflies' => 'A swarm settling into a face',
  'pin_nails' => 'Hammered, head by head',
  'aerial' => 'Seen from above, drawn by walkers',
  _ => '',
};

class Artwork {
  final String family;
  final Scene scene;
  final UserSettings settings;
  final SceneDrawer drawer;
  final ui.Picture picture;
  final Map<String, dynamic> info;
  final Map<String, double> timings;
  Artwork(this.family, this.scene, this.settings, this.drawer, this.picture, this.info, this.timings);

  /// Eye midpoint in canvas units (where the Reveal animation opens), or a sensible default.
  (double, double) get eyes {
    final e = info['eyes_canvas'];
    if (e is List && e.length == 4) {
      return (((e[0] as num) + (e[2] as num)) / 2, ((e[1] as num) + (e[3] as num)) / 2);
    }
    return (scene.extentX / 2, scene.extentY * 0.36);
  }

  /// The still drawn from the overview sheet for an on-screen scale (small figures keep their true
  /// average colour and do not alias).
  ui.Picture pictureFor(double pxPerRef) => drawer.useLo(pxPerRef) ? drawer.pictureLoFor(pxPerRef) : picture;
}

class PhotoSession {
  final Uint8List bytes;
  final SourceImage source;
  final FaceResult? face;
  final bool modelsOk;
  final double analysisSeconds;
  PhotoSession(this.bytes, this.source, this.face, this.modelsOk, this.analysisSeconds);
}

class Studio {
  Studio._();
  static final Studio instance = Studio._();

  final Map<String, Style> styles = {};
  final Map<String, AtlasMeta> metas = {};
  final Map<String, Future<MotifKit>> _kits = {};
  final Map<String, String> _styleJson = {}, _atlasJson = {};
  AnalysisModels? models;
  EngineWorker? _worker;
  Future<void>? _ready;
  PhotoSession? session;

  Future<void> ensureReady() => _ready ??= _init();

  Future<void> _init() async {
    for (final f in families) {
      _styleJson[f] = await rootBundle.loadString('assets/styles/$f.json');
      _atlasJson[f] = await rootBundle.loadString('assets/motifs/$f/atlas.json');
    }
    final worker = EngineWorker.spawn({for (final f in families) f: (_styleJson[f]!, _atlasJson[f]!)});
    models = await AnalysisModels.load();
    _worker = await worker;
  }

  Future<ui.Image> _decodeAsset(String path) async {
    final data = await rootBundle.load(path);
    final codec = await ui.instantiateImageCodec(data.buffer.asUint8List());
    return (await codec.getNextFrame()).image;
  }

  Future<MotifKit> kit(String family) => _kits[family] ??= () async {
    final style = Style(_decodeJson(_styleJson[family]!));
    final meta = AtlasMeta.fromJson(_decodeJson(_atlasJson[family]!));
    final imgs = await Future.wait([
      _decodeAsset('assets/motifs/$family/figures.png'),
      _decodeAsset('assets/motifs/$family/shadows.png'),
      _decodeAsset('assets/paper/$family.jpg'),
      _decodeAsset('assets/motifs/$family/figures_lo.png'),
    ]);
    return MotifKit(family, imgs[0], imgs[1], imgs[2], meta, style, figuresLo: imgs[3]);
  }();

  static Map<String, dynamic> _decodeJson(String s) => jsonDecode(s) as Map<String, dynamic>;

  /// Decode (EXIF-upright, long edge <= 1600), detect the face, segment, hand to the worker.
  Future<PhotoSession> openPhoto(Uint8List bytes) async {
    await ensureReady();
    final sw = Stopwatch()..start();
    final src = await decodePhoto(bytes);
    final m = models!;
    FaceResult? face;
    PartProbs? probs;
    if (m.ok) {
      face = await m.detectFace(src);
      if (face != null) face = await m.withLandmarks(src, face);
      probs = m.segment(src);
    }
    await _worker!.setPhoto(src, face, probs);
    session = PhotoSession(bytes, src, face, m.ok, sw.elapsedMilliseconds / 1000);
    return session!;
  }

  Future<Artwork> compose(String family, UserSettings s) async {
    await ensureReady();
    final k = kit(family);
    final r = await _worker!.compose(family, s, caption: await captionMask(family, s));
    final drawer = SceneDrawer(r.scene, await k);
    return Artwork(family, r.scene, s, drawer, drawer.recordStill(), r.info, r.timings);
  }

  /// Redo the area of the last correction in [s] on [current]; every other motif stays where it is.
  Future<Artwork> correct(Artwork current, UserSettings s, int step) async {
    await ensureReady();
    final f = current.family;
    final r = await _worker!.correct(f, s, current.scene, step, await captionMask(f, s));
    final drawer = SceneDrawer(r.scene, await kit(f));
    return Artwork(f, r.scene, s, drawer, drawer.recordStill(), {...current.info, ...r.info}, r.timings);
  }

  /// Rebuild an artwork from a saved scene (gallery), without re-analysing.
  Future<Artwork> fromScene(String family, Scene scene, UserSettings s, {Map<String, dynamic> info = const {}}) async {
    final drawer = SceneDrawer(scene, await kit(family));
    return Artwork(family, scene, s, drawer, drawer.recordStill(), info, const {});
  }

  /// The caption of [s] rendered as a mask over the canvas (long edge 1024): serif capitals centred in
  /// the paper band above or below the portrait, fitted to 86 % of the width (as on the desktop).
  Future<CaptionMask?> captionMask(String family, UserSettings s) async {
    if (!s.hasCaption) return null;
    final st = (await kit(family)).style;
    final (ex, ey) = st.extent;
    final L = math.max(ex, ey);
    final cw = (1024 * ex / L).round(), ch = (1024 * ey / L).round();
    final cap = s.caption!;
    final text = (cap['text'] as String).trim();
    final size = ((cap['size'] as num?)?.toDouble() ?? 0.05) * 1024;
    ui.Paragraph build(double fs) {
      final pb = ui.ParagraphBuilder(ui.ParagraphStyle(textAlign: ui.TextAlign.center, maxLines: 1))
        ..pushStyle(ui.TextStyle(
          color: const ui.Color(0xFFFFFFFF),
          fontFamily: 'Cormorant',
          fontSize: fs,
          fontWeight: ui.FontWeight.w700,
          fontVariations: [const ui.FontVariation('wght', 700)],
          letterSpacing: fs * 0.04,
        ))
        ..addText(text.length > 60 ? text.substring(0, 60) : text);
      return pb.build()..layout(const ui.ParagraphConstraints(width: 100000));
    }

    var fs = size * 1.35;
    var para = build(fs);
    if (para.maxIntrinsicWidth > 0.86 * cw) {
      fs *= 0.86 * cw / para.maxIntrinsicWidth;
      para = build(fs);
    }
    final rec = ui.PictureRecorder();
    final c = ui.Canvas(rec);
    final cy = (cap['position'] == 'top' ? 0.055 : 0.955) * ch;
    c.drawParagraph(para, ui.Offset((cw - para.maxIntrinsicWidth) / 2 - (100000 - para.maxIntrinsicWidth) / 2, cy - para.height / 2));
    final img = await rec.endRecording().toImage(cw, ch);
    final bd = (await img.toByteData(format: ui.ImageByteFormat.rawRgba))!;
    img.dispose();
    final rgba = bd.buffer.asUint8List();
    final a = Uint8List(cw * ch);
    for (var i = 0; i < cw * ch; i++) {
      a[i] = rgba[i * 4 + 3];
    }
    return CaptionMask(cw, ch, a);
  }
}

Future<SourceImage> decodePhoto(Uint8List bytes, {int maxLong = 1600}) async {
  final buf = await ui.ImmutableBuffer.fromUint8List(bytes);
  final desc = await ui.ImageDescriptor.encoded(buf);
  final s = math.min(1.0, maxLong / math.max(desc.width, desc.height));
  final codec = await desc.instantiateCodec(
    targetWidth: math.max(1, (desc.width * s).round()),
    targetHeight: math.max(1, (desc.height * s).round()),
  );
  final img = (await codec.getNextFrame()).image;
  final bd = (await img.toByteData(format: ui.ImageByteFormat.rawRgba))!;
  final w = img.width, h = img.height;
  final rgba = bd.buffer.asUint8List();
  final rgb = Uint8List(w * h * 3);
  for (var i = 0, j = 0; i < w * h; i++, j += 4) {
    // composite any transparency onto white
    final a = rgba[j + 3];
    if (a == 255) {
      rgb[i * 3] = rgba[j];
      rgb[i * 3 + 1] = rgba[j + 1];
      rgb[i * 3 + 2] = rgba[j + 2];
    } else {
      for (var c = 0; c < 3; c++) {
        rgb[i * 3 + c] = (rgba[j + c] + (255 - a)).clamp(0, 255); // premultiplied rgba
      }
    }
  }
  img.dispose();
  return SourceImage(w, h, rgb);
}
