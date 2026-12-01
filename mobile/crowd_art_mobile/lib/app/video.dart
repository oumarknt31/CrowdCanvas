// Assembly film export: frames are drawn by the same GPU drawer, read back as RGBA and encoded to
// H.264 MP4 by the platform's own encoder (AVAssetWriter on iOS, MediaCodec on Android) through a
// small method channel (ios/Runner/VideoEncoder.swift, android/.../VideoEncoder.kt). Offline.
import 'dart:io';
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:flutter/services.dart';
import 'package:path_provider/path_provider.dart';

import '../engine/animation.dart';
import '../render/scene_drawer.dart';
import 'studio.dart';

const _ch = MethodChannel('crowdart/video');

bool get videoSupported => Platform.isIOS || Platform.isAndroid;

Future<String> exportAssemblyVideo(
  Artwork art, {
  int width = 1080,
  int fps = 30,
  void Function(double)? onProgress,
  AnimParams params = const AnimParams(),
}) async {
  final d = art.drawer;
  final asm = Assembly(art.scene, d.kit.meta, p: params);
  final w = width, h = (width * art.scene.extentY / art.scene.extentX / 2).round() * 2;
  final dir = await getTemporaryDirectory();
  final path = '${dir.path}/crowd_art_${art.family}_${DateTime.now().millisecondsSinceEpoch}.mp4';
  await _ch.invokeMethod('start', {'path': path, 'width': w, 'height': h, 'fps': fps});
  final n = (asm.duration * fps).ceil() + 1;
  try {
    for (var k = 0; k < n; k++) {
      final t = k / fps;
      d.layoutFrame(asm, t, pxPerRef: w / (art.scene.extentX * kRefLong));
      final rec = ui.PictureRecorder();
      final c = ui.Canvas(rec);
      c.scale(w / (art.scene.extentX * kRefLong));
      d.drawFrame(c, lo: d.useLo(w / (art.scene.extentX * kRefLong)));
      final pic = rec.endRecording();
      final img = await pic.toImage(w, h);
      pic.dispose();
      final bd = await img.toByteData(format: ui.ImageByteFormat.rawRgba);
      img.dispose();
      await _ch.invokeMethod('frame', {'rgba': bd!.buffer.asUint8List(), 'index': k});
      onProgress?.call((k + 1) / n);
    }
    await _ch.invokeMethod('finish');
  } catch (e) {
    try {
      await _ch.invokeMethod('cancel');
    } catch (_) {}
    rethrow;
  } finally {
    d.layoutStill();
  }
  return path;
}

/// Reveal: the camera opens close on the eyes, where single motifs are seen, and pulls back to the
/// whole portrait (exponential zoom with smootherstep easing, as on the desktop). [revealView] gives
/// the visible window at time t; the UI plays the same curve on screen.
const revealSeconds = 6.0, revealZoom = 14.0, revealHold = 0.6;

/// Visible window (left, top, width) in canvas units at time [t] of the Reveal.
(double, double, double) revealView(double t, double ex, double ey, (double, double) eyes) {
  var u = ((t - revealHold) / (revealSeconds - 2 * revealHold)).clamp(0.0, 1.0);
  u = u * u * u * (u * (u * 6 - 15) + 10); // smootherstep
  final z = math.exp(math.log(revealZoom) * (1 - u));
  final vw = ex / z, vh = ey / z;
  final cx = eyes.$1 + (ex / 2 - eyes.$1) * u, cy = eyes.$2 + (ey / 2 - eyes.$2) * u;
  final l = (cx - vw / 2).clamp(0.0, ex - vw), tp = (cy - vh / 2).clamp(0.0, ey - vh);
  return (l, tp, vw);
}

Future<String> exportRevealVideo(
  Artwork art, {
  int width = 1080,
  int fps = 30,
  void Function(double)? onProgress,
}) async {
  final d = art.drawer;
  final ex = art.scene.extentX, ey = art.scene.extentY;
  final w = width, h = (width * ey / ex / 2).round() * 2;
  final dir = await getTemporaryDirectory();
  final path = '${dir.path}/crowd_art_reveal_${art.family}_${DateTime.now().millisecondsSinceEpoch}.mp4';
  await _ch.invokeMethod('start', {'path': path, 'width': w, 'height': h, 'fps': fps});
  final n = (revealSeconds * fps).ceil() + 1;
  d.layoutStill();
  try {
    for (var k = 0; k < n; k++) {
      final (l, tp, vw) = revealView(k / fps, ex, ey, art.eyes);
      final pxPerCanvas = w / vw;
      final pxPerRef = pxPerCanvas / kRefLong;
      final rec = ui.PictureRecorder();
      final c = ui.Canvas(rec);
      c.clipRect(ui.Rect.fromLTWH(0, 0, w.toDouble(), h.toDouble()));
      c.scale(pxPerCanvas);
      c.translate(-l, -tp);
      c.scale(1 / kRefLong);
      c.drawPicture(art.pictureFor(pxPerRef));
      final pic = rec.endRecording();
      final img = await pic.toImage(w, h);
      pic.dispose();
      final bd = await img.toByteData(format: ui.ImageByteFormat.rawRgba);
      img.dispose();
      await _ch.invokeMethod('frame', {'rgba': bd!.buffer.asUint8List(), 'index': k});
      onProgress?.call((k + 1) / n);
    }
    await _ch.invokeMethod('finish');
  } catch (e) {
    try {
      await _ch.invokeMethod('cancel');
    } catch (_) {}
    rethrow;
  }
  return path;
}
