// Long-lived background isolate running the engine (analysis is cached there per photo, so
// style changes and slider tweaks only redo target + placement).
import 'dart:async';
import 'dart:convert';
import 'dart:isolate';
import 'dart:typed_data';

import 'analysis.dart';
import 'edits.dart';
import 'engine.dart';
import 'scene.dart';
import 'target.dart';

class WorkerResult {
  final Scene scene;
  final Map<String, dynamic> info;
  final Map<String, double> timings;
  WorkerResult(this.scene, this.info, this.timings);
}

class EngineWorker {
  final SendPort _tx;
  final ReceivePort _rx;
  final Map<int, Completer<dynamic>> _pending = {};
  int _next = 0;

  EngineWorker._(this._tx, this._rx) {
    _rx.listen((msg) {
      final m = msg as List;
      final c = _pending.remove(m[0] as int);
      if (c == null) return;
      if (m[1] == 'error') {
        c.completeError(StateError(m[2] as String));
      } else {
        c.complete(m[2]);
      }
    });
  }

  /// families: family -> (style json, atlas json)
  static Future<EngineWorker> spawn(Map<String, (String, String)> families) async {
    final rx = ReceivePort();
    final boot = ReceivePort();
    await Isolate.spawn(_main, boot.sendPort, debugName: 'crowd-engine');
    final tx = await boot.first as SendPort;
    final w = EngineWorker._(tx, rx);
    await w._call('init', {
      for (final e in families.entries) e.key: [e.value.$1, e.value.$2],
    });
    return w;
  }

  Future<dynamic> _call(String cmd, Object? arg) {
    final id = _next++;
    final c = Completer<dynamic>();
    _pending[id] = c;
    _tx.send([id, cmd, arg, _rx.sendPort]);
    return c.future;
  }

  Future<void> setPhoto(SourceImage src, FaceResult? face, PartProbs? probs) => _call('photo', [
    src.w,
    src.h,
    TransferableTypedData.fromList([src.rgb]),
    face == null ? null : jsonEncode(face.toJson()),
    probs == null ? null : TransferableTypedData.fromList([probs.p.buffer.asUint8List()]),
  ]);

  static List<Object?> _cap(CaptionMask? c) =>
      c == null ? [null, 0, 0] : [TransferableTypedData.fromList([c.alpha]), c.w, c.h];

  static CaptionMask? _uncap(List a, int o) => a[o] == null
      ? null
      : CaptionMask(a[o + 1] as int, a[o + 2] as int, (a[o] as TransferableTypedData).materialize().asUint8List());

  Future<WorkerResult> correct(String family, UserSettings s, Scene current, int step, CaptionMask? caption) async {
    final r = await _call('correct', [
      family,
      jsonEncode(s.toJson()),
      TransferableTypedData.fromList([current.toBytes()]),
      step,
      ..._cap(caption),
    ]) as List;
    return _result(r);
  }

  WorkerResult _result(List r) {
    final bytes = (r[0] as TransferableTypedData).materialize().asUint8List();
    final info = jsonDecode(r[1] as String) as Map<String, dynamic>;
    final t = (jsonDecode(r[2] as String) as Map).map((k, v) => MapEntry(k as String, (v as num).toDouble()));
    return WorkerResult(Scene.fromBytes(bytes), info, t);
  }

  Future<WorkerResult> compose(String family, UserSettings s, {CaptionMask? caption}) async {
    final r = await _call('compose', [family, jsonEncode(s.toJson()), ..._cap(caption)]) as List;
    final bytes = (r[0] as TransferableTypedData).materialize().asUint8List();
    final info = jsonDecode(r[1] as String) as Map<String, dynamic>;
    final t = (jsonDecode(r[2] as String) as Map).map((k, v) => MapEntry(k as String, (v as num).toDouble()));
    return WorkerResult(Scene.fromBytes(bytes), info, t);
  }

  static void _main(SendPort boot) {
    final rx = ReceivePort();
    boot.send(rx.sendPort);
    late CrowdEngine engine;
    rx.listen((msg) {
      final m = msg as List;
      final id = m[0] as int, cmd = m[1] as String, arg = m[2];
      final reply = m[3] as SendPort;
      try {
        switch (cmd) {
          case 'init':
            engine = CrowdEngine();
            for (final e in (arg as Map).entries) {
              final v = e.value as List;
              engine.addFamily(e.key as String, v[0] as String, v[1] as String);
            }
            reply.send([id, 'ok', null]);
          case 'photo':
            final a = arg as List;
            final rgb = (a[2] as TransferableTypedData).materialize().asUint8List();
            final face = a[3] == null ? null : FaceResult.fromJson(jsonDecode(a[3] as String) as Map);
            PartProbs? probs;
            if (a[4] != null) {
              probs = PartProbs(256, (a[4] as TransferableTypedData).materialize().asFloat32List());
            }
            engine.setPhoto(SourceImage(a[0] as int, a[1] as int, rgb), face, probs);
            reply.send([id, 'ok', null]);
          case 'compose' || 'correct':
            final a = arg as List;
            final us = UserSettings.fromJson(jsonDecode(a[1] as String) as Map);
            final r = cmd == 'compose'
                ? engine.compose(a[0] as String, us, caption: _uncap(a, 2))
                : engine.correct(
                    a[0] as String,
                    us,
                    Scene.fromBytes((a[2] as TransferableTypedData).materialize().asUint8List()),
                    a[3] as int,
                    caption: _uncap(a, 4),
                  );
            final b = r.scene.toBytes();
            reply.send([
              id,
              'ok',
              [
                TransferableTypedData.fromList([b]),
                jsonEncode(r.info),
                jsonEncode(r.timings),
              ],
            ]);
          default:
            reply.send([id, 'error', 'unknown command $cmd']);
        }
      } catch (e, st) {
        reply.send([id, 'error', '$e\n$st']);
      }
    });
  }
}

/// Helper so callers can hand Uint8List views around without copies.
Uint8List asBytes(TypedData d) => d.buffer.asUint8List(d.offsetInBytes, d.lengthInBytes);
