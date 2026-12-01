// Reframe (desktop Stage 27 on the phone): the photo with a crop frame at the style's canvas aspect. One
// finger moves the frame, two fingers make it larger or smaller. "Automatic" goes back to the app's own
// framing. Returns the frame as [x0, y0, w, h] in fractions of the photo, or the string 'auto'.
import 'dart:math' as math;
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../app/theme.dart';
import '../engine/analysis.dart';
import 'common.dart';

const _reach = 0.25; // the frame may reach this far past the photo (open ground there)

class ReframePage extends StatefulWidget {
  final SourceImage source;
  final double aspect; // canvas width / height
  final List<double> autoRect, startRect;
  const ReframePage({super.key, required this.source, required this.aspect, required this.autoRect, required this.startRect});
  @override
  State<ReframePage> createState() => _ReframePageState();
}

class _ReframePageState extends State<ReframePage> {
  ui.Image? _img;
  late Rect _r; // frame in photo px
  Rect? _start;
  Offset? _focal0;

  double get _w => widget.source.w.toDouble();
  double get _h => widget.source.h.toDouble();

  @override
  void initState() {
    super.initState();
    _r = _fit(widget.startRect);
    final s = widget.source;
    final rgba = Uint8List(s.w * s.h * 4);
    for (var i = 0; i < s.w * s.h; i++) {
      rgba[i * 4] = s.rgb[i * 3];
      rgba[i * 4 + 1] = s.rgb[i * 3 + 1];
      rgba[i * 4 + 2] = s.rgb[i * 3 + 2];
      rgba[i * 4 + 3] = 255;
    }
    ui.decodeImageFromPixels(rgba, s.w, s.h, ui.PixelFormat.rgba8888, (im) {
      if (mounted) setState(() => _img = im);
    });
  }

  @override
  void dispose() {
    _img?.dispose();
    super.dispose();
  }

  /// A rectangle in photo fractions -> photo px, at the canvas aspect, same centre and area.
  Rect _fit(List<double> f) {
    final cx = (f[0] + f[2] / 2) * _w, cy = (f[1] + f[3] / 2) * _h;
    final area = math.max(f[2] * _w * f[3] * _h, 1.0);
    final hp = math.sqrt(area / widget.aspect), wp = hp * widget.aspect;
    return _clamp(Rect.fromCenter(center: Offset(cx, cy), width: wp, height: hp));
  }

  Rect _clamp(Rect r) {
    final mw = _reach * _w, mh = _reach * _h;
    final maxW = math.min(_w + 2 * mw, (_h + 2 * mh) * widget.aspect);
    final minW = 0.06 * math.max(_w, _h) * math.min(1.0, widget.aspect);
    final w = r.width.clamp(minW, maxW), h = w / widget.aspect;
    final x = (r.center.dx - w / 2).clamp(-mw, _w + mw - w), y = (r.center.dy - h / 2).clamp(-mh, _h + mh - h);
    return Rect.fromLTWH(x, y, w, h);
  }

  List<double> get _fraction => [_r.left / _w, _r.top / _h, _r.width / _w, _r.height / _h];

  (double, Offset) _view(Size sz) {
    final mw = _reach * _w, mh = _reach * _h;
    final vw = _w + 2 * mw, vh = _h + 2 * mh;
    final k = math.min(sz.width / vw, sz.height / vh);
    final o = Offset((sz.width - vw * k) / 2 + mw * k, (sz.height - vh * k) / 2 + mh * k);
    return (k, o);
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final auto = widget.autoRect;
    final f = _fraction;
    final rel = f[2] / math.max(auto[2], 1e-6);
    return Scaffold(
      backgroundColor: p.bg,
      body: SafeArea(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 14, 20, 4),
              child: Text('Reframe', style: display(context, 30)),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 0, 20, 10),
              child: Text(
                'The portrait shows what is inside the frame. Drag to move it, pinch to make it larger or smaller.',
                style: body(context, 13, color: p.muted),
              ),
            ),
            Expanded(
              child: LayoutBuilder(builder: (context, c) {
                final sz = Size(c.maxWidth, c.maxHeight);
                final (k, o) = _view(sz);
                return GestureDetector(
                  onScaleStart: (d) {
                    _start = _r;
                    _focal0 = d.localFocalPoint;
                  },
                  onScaleUpdate: (d) {
                    final s0 = _start!;
                    final dv = (d.localFocalPoint - _focal0!) / k;
                    final w = s0.width / math.max(d.scale, 0.05);
                    setState(() => _r = _clamp(Rect.fromCenter(center: s0.center + dv, width: w, height: w / widget.aspect)));
                  },
                  onScaleEnd: (_) => HapticFeedback.selectionClick(),
                  child: CustomPaint(size: sz, painter: _FramePainter(_img, _w, _h, _r, k, o, p.surface, p.bg)),
                );
              }),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(20, 8, 20, 4),
              child: Text(
                'Frame ${(f[2] * 100).round()} % of the photo’s width · '
                '${rel < 0.995 ? 'closer than' : rel > 1.005 ? 'wider than' : 'same as'} the automatic framing',
                style: body(context, 12, color: p.muted),
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 6, 16, 14),
              child: Row(
                children: [
                  TextButton(
                    onPressed: () => Navigator.of(context).pop('auto'),
                    child: Text('Automatic', style: body(context, 14, weight: 560, color: p.ink)),
                  ),
                  TextButton(
                    onPressed: () => setState(() => _r = _fit(auto)),
                    child: Text('Show automatic', style: body(context, 14, weight: 500, color: p.muted)),
                  ),
                  const Spacer(),
                  PillButton('Use', icon: Icons.check_rounded, onTap: () {
                    final r = _fraction;
                    final same = [for (var i = 0; i < 4; i++) (r[i] - auto[i]).abs()].reduce(math.max) < 1e-4;
                    Navigator.of(context).pop(same ? 'auto' : [for (final v in r) double.parse(v.toStringAsFixed(5))]);
                  }),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _FramePainter extends CustomPainter {
  final ui.Image? img;
  final double w, h, k;
  final Rect r;
  final Offset o;
  final Color reach, bg;
  _FramePainter(this.img, this.w, this.h, this.r, this.k, this.o, this.reach, this.bg);

  Rect _toW(Rect q) => Rect.fromLTWH(o.dx + q.left * k, o.dy + q.top * k, q.width * k, q.height * k);

  @override
  void paint(Canvas canvas, Size size) {
    canvas.drawRect(Offset.zero & size, Paint()..color = bg);
    canvas.drawRect(_toW(Rect.fromLTWH(-_reach * w, -_reach * h, w * (1 + 2 * _reach), h * (1 + 2 * _reach))),
        Paint()..color = reach);
    final photo = _toW(Rect.fromLTWH(0, 0, w, h));
    if (img != null) {
      canvas.drawImageRect(img!, Rect.fromLTWH(0, 0, w, h), photo, Paint()..filterQuality = FilterQuality.medium);
    }
    final fr = _toW(r);
    final dim = Path()
      ..fillType = PathFillType.evenOdd
      ..addRect(Offset.zero & size)
      ..addRect(fr);
    canvas.drawPath(dim, Paint()..color = const Color(0x8C000000));
    canvas.drawRect(fr, Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2
      ..color = const Color(0xE6FFFFFF));
    final thin = Paint()
      ..strokeWidth = 1
      ..color = const Color(0x59FFFFFF);
    for (final t in [1 / 3, 2 / 3]) {
      canvas.drawLine(Offset(fr.left + fr.width * t, fr.top), Offset(fr.left + fr.width * t, fr.bottom), thin);
      canvas.drawLine(Offset(fr.left, fr.top + fr.height * t), Offset(fr.right, fr.top + fr.height * t), thin);
    }
    final c = Paint()
      ..strokeWidth = 4
      ..color = const Color(0xFFFFFFFF)
      ..strokeCap = StrokeCap.square;
    const L = 14.0;
    for (final (x, y, sx, sy) in [
      (fr.left, fr.top, 1.0, 1.0),
      (fr.right, fr.top, -1.0, 1.0),
      (fr.left, fr.bottom, 1.0, -1.0),
      (fr.right, fr.bottom, -1.0, -1.0),
    ]) {
      canvas.drawLine(Offset(x, y), Offset(x + sx * L, y), c);
      canvas.drawLine(Offset(x, y), Offset(x, y + sy * L), c);
    }
  }

  @override
  bool shouldRepaint(_FramePainter old) => old.r != r || old.img != img || old.k != k;
}
