// Artwork widgets: the still (a recorded Picture of drawAtlas calls, re-rasterised by the GPU at
// whatever zoom InteractiveViewer applies, so motifs never turn into pixels) and the assembly
// animation (quads rebuilt every vsync from the motion plan).

import 'package:flutter/scheduler.dart';
import 'package:material_ui/material_ui.dart';

import '../app/studio.dart';
import '../engine/animation.dart';
import '../render/scene_drawer.dart';

class StillPainter extends CustomPainter {
  final Artwork art;
  final double refW, dpr;
  final TransformationController? zoom;
  StillPainter(this.art, this.refW, this.dpr, this.zoom) : super(repaint: zoom);
  @override
  void paint(Canvas canvas, Size size) {
    // small on screen: draw from the overview sheet (sprites pre-minified in linear light, true
    // average colours); zoomed in: the full-resolution sheet (crisp people)
    final z = zoom?.value.getMaxScaleOnAxis() ?? 1.0;
    final pxPerRef = size.width / refW * dpr * z;
    final picture = art.pictureFor(pxPerRef);
    canvas.save();
    canvas.clipRect(Offset.zero & size);
    // an isolating layer: Impeller let the artwork's blended shadow layer ignore the parent
    // clip when zoomed; inside a plain layer the overflow is confined and clipped normally
    canvas.saveLayer(Offset.zero & size, Paint());
    canvas.scale(size.width / refW);
    canvas.drawPicture(picture);
    canvas.restore();
    canvas.restore();
  }

  @override
  bool shouldRepaint(StillPainter old) => old.art != art || old.dpr != dpr;
}

class StillArtwork extends StatelessWidget {
  final Artwork art;
  final TransformationController? zoom;
  const StillArtwork(this.art, {super.key, this.zoom});
  @override
  Widget build(BuildContext context) {
    final ex = art.scene.extentX, ey = art.scene.extentY;
    final dpr = MediaQuery.devicePixelRatioOf(context);
    return AspectRatio(
      aspectRatio: ex / ey,
      child: RepaintBoundary(
        child: CustomPaint(isComplex: true, painter: StillPainter(art, ex * kRefLong, dpr, zoom)),
      ),
    );
  }
}

/// Zoomable artwork: pinch / double-tap to zoom up to 40x.
class ZoomableArtwork extends StatefulWidget {
  final Widget child;
  final TransformationController? controller;
  final bool panEnabled, doubleTapEnabled;
  const ZoomableArtwork({
    super.key,
    required this.child,
    this.controller,
    this.panEnabled = true,
    this.doubleTapEnabled = true,
  });
  @override
  State<ZoomableArtwork> createState() => _ZoomableArtworkState();
}

class _ZoomableArtworkState extends State<ZoomableArtwork> with SingleTickerProviderStateMixin {
  late final TransformationController _tc = widget.controller ?? TransformationController();
  late final AnimationController _ac = AnimationController(vsync: this, duration: const Duration(milliseconds: 380));
  Animation<Matrix4>? _anim;
  TapDownDetails? _tap;

  @override
  void initState() {
    super.initState();
    _ac.addListener(() {
      if (_anim != null) _tc.value = _anim!.value;
    });
  }

  @override
  void dispose() {
    _ac.dispose();
    if (widget.controller == null) _tc.dispose();
    super.dispose();
  }

  void _doubleTap() {
    final cur = _tc.value.getMaxScaleOnAxis();
    Matrix4 target;
    // double-tap steps 1x -> 4x -> 12x -> 1x, keeping the tapped point under the finger
    if (cur > 8) {
      target = Matrix4.identity();
    } else {
      final p = _tap?.localPosition ?? Offset.zero;
      final q = _tc.toScene(p);
      final s = cur > 1.5 ? 12.0 : 4.0;
      target = Matrix4.identity()
        ..translateByDouble(p.dx - s * q.dx, p.dy - s * q.dy, 0, 1)
        ..scaleByDouble(s, s, 1, 1);
    }
    _anim = Matrix4Tween(begin: _tc.value, end: target).animate(CurveTween(curve: Curves.easeOutCubic).animate(_ac));
    _ac.forward(from: 0);
  }

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onDoubleTapDown: widget.doubleTapEnabled ? (d) => _tap = d : null,
      onDoubleTap: widget.doubleTapEnabled ? _doubleTap : null,
      child: InteractiveViewer(
        transformationController: _tc,
        panEnabled: widget.panEnabled,
        minScale: 1,
        maxScale: 40,
        clipBehavior: Clip.hardEdge,
        child: Center(child: widget.child),
      ),
    );
  }
}

class _FramePainter extends CustomPainter {
  final SceneDrawer drawer;
  final double refW, dpr;
  _FramePainter(this.drawer, this.refW, this.dpr, Listenable repaint) : super(repaint: repaint);
  @override
  void paint(Canvas canvas, Size size) {
    canvas.save();
    canvas.clipRect(Offset.zero & size);
    // an isolating layer: Impeller let the artwork's blended shadow layer ignore the parent
    // clip when zoomed; inside a plain layer the overflow is confined and clipped normally
    canvas.saveLayer(Offset.zero & size, Paint());
    canvas.scale(size.width / refW);
    final px = size.width / refW * dpr;
    drawer.framePx = px;
    drawer.drawFrame(canvas, lo: drawer.useLo(px));
    canvas.restore();
    canvas.restore();
  }

  @override
  bool shouldRepaint(_FramePainter old) => old.drawer != drawer;
}

/// Plays the assembly animation of [art]; [onDone] fires when the crowd has settled.
class AssemblyArtwork extends StatefulWidget {
  final Artwork art;
  final VoidCallback? onDone;
  final AnimParams params;
  const AssemblyArtwork(this.art, {super.key, this.onDone, this.params = const AnimParams()});
  @override
  State<AssemblyArtwork> createState() => AssemblyArtworkState();
}

class AssemblyArtworkState extends State<AssemblyArtwork> with SingleTickerProviderStateMixin {
  late Ticker _ticker;
  late Assembly _asm;
  final _tick = ValueNotifier<int>(0);
  double _t = 0;
  bool _done = false;
  int _frames = 0;
  int _layoutUs = 0;

  @override
  void initState() {
    super.initState();
    _asm = Assembly(widget.art.scene, widget.art.drawer.kit.meta, p: widget.params);
    widget.art.drawer.layoutFrame(_asm, 0, pxPerRef: widget.art.drawer.framePx);
    _ticker = createTicker(_onTick)..start();
  }

  void _onTick(Duration el) {
    _t = el.inMicroseconds / 1e6;
    final sw = Stopwatch()..start();
    widget.art.drawer.layoutFrame(_asm, _t, pxPerRef: widget.art.drawer.framePx);
    _layoutUs += sw.elapsedMicroseconds;
    _frames++;
    _tick.value++;
    if (_t >= _asm.duration && !_done) {
      _done = true;
      _ticker.stop();
      debugPrint(
        'assembly: ${widget.art.scene.n} figures, $_frames frames in ${_t.toStringAsFixed(2)} s '
        '(${(_frames / _t).toStringAsFixed(1)} fps), mean layout ${(_layoutUs / _frames / 1000).toStringAsFixed(2)} ms',
      );
      widget.art.drawer.layoutStill();
      widget.onDone?.call();
    }
  }

  double get progress => (_t / _asm.duration).clamp(0.0, 1.0);

  @override
  void dispose() {
    _ticker.dispose();
    _tick.dispose();
    widget.art.drawer.layoutStill();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ex = widget.art.scene.extentX, ey = widget.art.scene.extentY;
    return AspectRatio(
      aspectRatio: ex / ey,
      child: RepaintBoundary(child: CustomPaint(painter: _FramePainter(widget.art.drawer, ex * kRefLong, MediaQuery.devicePixelRatioOf(context), _tick))),
    );
  }
}
