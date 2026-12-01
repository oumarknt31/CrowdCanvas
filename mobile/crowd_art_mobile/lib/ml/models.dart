// On-device analysis helpers (bundled .tflite, run offline through TensorFlow Lite):
//   * MediaPipe BlazeFace short range: face box + eye keypoints (framing on the eyes)
//   * MediaPipe selfie multiclass 256: hair / body skin / face skin / clothes / background
// They only steer analysis; they never draw anything. If a model cannot be loaded (e.g. an
// emulator without the runtime), the engine falls back to classical masks.
import 'dart:typed_data';

import 'package:flutter/foundation.dart';
import 'package:tflite_flutter/tflite_flutter.dart';

import '../engine/analysis.dart';
import '../engine/face.dart' as fd;
import '../engine/landmarks.dart' as lmk;

class AnalysisModels {
  Interpreter? _face, _seg, _mesh;
  String? error;

  static Future<AnalysisModels> load() async {
    final m = AnalysisModels();
    try {
      final opt = InterpreterOptions()..threads = 2;
      m._face = await Interpreter.fromAsset('assets/models/blaze_face_short_range.tflite', options: opt);
      m._face!.allocateTensors();
      m._seg = await Interpreter.fromAsset(
        'assets/models/selfie_multiclass_256x256.tflite',
        options: InterpreterOptions()..threads = 4,
      );
      m._seg!.allocateTensors();
    } catch (e) {
      m.error = '$e';
      debugPrint('analysis models unavailable: $e');
    }
    try {
      // Stage 29: face mesh for the aerial style (optional: without it the aerial style frames on BlazeFace)
      m._mesh = await Interpreter.fromAsset('assets/models/face_landmarks_detector.tflite',
          options: InterpreterOptions()..threads = 2);
      m._mesh!.allocateTensors();
    } catch (e) {
      m._mesh = null;
      debugPrint('face mesh unavailable: $e');
    }
    return m;
  }

  bool get ok => _face != null && _seg != null;

  static Float32List _f32(Uint8List b) => Float32List.fromList(Float32List.view(Uint8List.fromList(b).buffer));

  Future<(Float32List, Float32List)> _runFace(Float32List input) async {
    final it = _face!;
    it.getInputTensor(0).data = input.buffer.asUint8List(input.offsetInBytes, input.lengthInBytes);
    it.invoke();
    Float32List? reg, cls;
    for (var i = 0; i < 2; i++) {
      final t = it.getOutputTensor(i);
      final v = _f32(t.data);
      if (t.shape.last == 16) {
        reg = v;
      } else {
        cls = v;
      }
    }
    return (reg!, cls!);
  }

  Future<FaceResult?> detectFace(SourceImage src) async {
    if (_face == null) return null;
    return fd.detectFace(src, _runFace);
  }

  Future<(Float32List, double)> _runMesh(Float32List input) async {
    final it = _mesh!;
    it.getInputTensor(0).data = input.buffer.asUint8List(input.offsetInBytes, input.lengthInBytes);
    it.invoke();
    Float32List? lm;
    double logit = -10;
    final outs = it.getOutputTensors();
    for (var i = 0; i < outs.length; i++) {
      final t = outs[i];
      final v = _f32(t.data);
      if (v.length == 1434) {
        lm = v;
      } else if (v.length == 1 && (t.name == 'Identity_1' || logit == -10)) {
        logit = v[0];
      }
    }
    return (lm!, logit);
  }

  /// The face's 478 landmarks (source px + depth) refined from the BlazeFace eyes; null without the model
  /// or when the mesh does not find a face (presence < 0.5).
  Future<FaceResult?> withLandmarks(SourceImage src, FaceResult face) async {
    if (_mesh == null) return face;
    try {
      final (pts, score) = await lmk.detectLandmarks(src, face.elx, face.ely, face.erx, face.ery, _runMesh);
      if (score < 0.5) return face;
      return face.withLandmarks(pts.toList(), score);
    } catch (e) {
      debugPrint('landmarks failed: $e');
      return face;
    }
  }

  PartProbs? segment(SourceImage src) {
    final it = _seg;
    if (it == null) return null;
    final x = fd.selfieInput(src);
    it.getInputTensor(0).data = x.buffer.asUint8List();
    it.invoke();
    final out = _f32(it.getOutputTensor(0).data);
    return fd.softmaxParts(out, 256);
  }

  void close() {
    _face?.close();
    _seg?.close();
    _mesh?.close();
  }
}
