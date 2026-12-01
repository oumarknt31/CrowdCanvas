// Local gallery of past works: <documents>/works/<id>/{work.json, scene.bin, thumb.png, photo}
// The scene is stored, so a work reopens instantly and identically (no re-analysis).
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:path_provider/path_provider.dart';

import '../engine/scene.dart';
import '../engine/target.dart';
import 'studio.dart';

class SavedWork {
  final String id, family;
  final DateTime created;
  final UserSettings settings;
  final Directory dir;
  final int figures;
  final Map<String, dynamic> info; // e.g. eyes_canvas (where the Reveal animation opens)
  SavedWork(this.id, this.family, this.created, this.settings, this.dir, this.figures, [this.info = const {}]);
  /// Newest thumbnail (a new file name per save, so image caches never show a stale one).
  File get thumb {
    final t = dir.listSync().whereType<File>().where((f) => f.path.contains('/thumb')).toList()
      ..sort((a, b) => b.path.compareTo(a.path));
    return t.isEmpty ? File('${dir.path}/thumb.png') : t.first;
  }
  File get photo => File('${dir.path}/photo');
  File get sceneFile => File('${dir.path}/scene.bin');
}

class WorkStore {
  WorkStore._();
  static final WorkStore instance = WorkStore._();
  Directory? _root;

  Future<Directory> root() async {
    if (_root != null) return _root!;
    final d = Directory('${(await getApplicationDocumentsDirectory()).path}/works');
    await d.create(recursive: true);
    return _root = d;
  }

  Future<List<SavedWork>> list() async {
    final r = await root();
    final out = <SavedWork>[];
    for (final e in r.listSync().whereType<Directory>()) {
      final f = File('${e.path}/work.json');
      if (!f.existsSync()) continue;
      try {
        final j = jsonDecode(f.readAsStringSync()) as Map;
        out.add(
          SavedWork(
            j['id'] as String,
            j['family'] as String,
            DateTime.parse(j['created'] as String),
            UserSettings.fromJson(j['settings'] as Map),
            e,
            (j['figures'] as num?)?.toInt() ?? 0,
            Map<String, dynamic>.from((j['info'] as Map?) ?? const {}),
          ),
        );
      } catch (_) {}
    }
    out.sort((a, b) => b.created.compareTo(a.created));
    return out;
  }

  /// Save (or overwrite [id]) an artwork with a thumbnail and its source photo.
  Future<SavedWork> save(Artwork art, Uint8List photo, {String? id}) async {
    final r = await root();
    id ??= DateTime.now().millisecondsSinceEpoch.toRadixString(36);
    final d = Directory('${r.path}/$id');
    await d.create(recursive: true);
    final thumb = await art.drawer.renderImage(720);
    final png = await thumb.toByteData(format: ui.ImageByteFormat.png);
    thumb.dispose();
    art.drawer.layoutStill();
    for (final f in d.listSync().whereType<File>().where((f) => f.path.contains('/thumb'))) {
      f.deleteSync();
    }
    final stamp = DateTime.now().millisecondsSinceEpoch.toString().padLeft(15, '0');
    await File('${d.path}/thumb_$stamp.png').writeAsBytes(png!.buffer.asUint8List());
    await File('${d.path}/scene.bin').writeAsBytes(art.scene.toBytes());
    final pf = File('${d.path}/photo');
    if (!pf.existsSync()) await pf.writeAsBytes(photo);
    final created = DateTime.now();
    await File('${d.path}/work.json').writeAsString(
      jsonEncode({
        'id': id,
        'family': art.family,
        'created': created.toIso8601String(),
        'settings': art.settings.toJson(),
        'figures': art.scene.n,
        'info': {if (art.info['eyes_canvas'] != null) 'eyes_canvas': art.info['eyes_canvas']},
      }),
    );
    return SavedWork(id, art.family, created, art.settings, d, art.scene.n);
  }

  Future<Scene> loadScene(SavedWork w) async => Scene.fromBytes(await w.sceneFile.readAsBytes());

  Future<void> delete(SavedWork w) async {
    if (w.dir.existsSync()) await w.dir.delete(recursive: true);
  }
}
