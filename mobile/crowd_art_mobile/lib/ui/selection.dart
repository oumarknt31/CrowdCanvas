// Area selection on the artwork: one finger paints (or erases), two fingers zoom and pan. Strokes are
// kept in canvas units (the desktop's correction format) and rasterised with the engine's own
// StrokeRaster, so the tinted overlay is exactly the area a correction edits. Releasing a stroke that
// encloses a region selects its inside ("fill closed shapes").
import 'dart:async';
import 'dart:math' as math;
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../engine/edits.dart';

class SelectionController extends ChangeNotifier {
  final double extentX, extentY;
  late final int w, h;
  late Uint8List mask;
  late StrokeRaster _raster;
  final List<List<num>> strokes = [];
  bool erase = false;
  bool fillShapes = true;
  double brushScreen = 12; // brush radius in screen px (the same feel at any zoom)
  ui.Image? image;
  int _gen = 0;
  bool _imgBusy = false, _imgAgain = false;

  SelectionController(this.extentX, this.extentY, {int long = 640}) {
    final L = math.max(extentX, extentY);
    w = (long * extentX / L).round();
    h = (long * extentY / L).round();
    mask = Uint8List(w * h);
    _raster = StrokeRaster(mask, w, h);
  }

  bool get isEmpty => !strokes.any((s) => s[5] == 1);
  bool get hasArea {
    for (final v in mask) {
      if (v != 0) return true;
    }
    return false;
  }

  /// Segment from (x0, y0) to (x1, y1) in canvas units with radius r (canvas units).
  void segment(double x0, double y0, double x1, double y1, double r) {
    final s = <num>[x0, y0, x1, y1, r, erase ? 0 : 1];
    strokes.add(s);
    _raster.add(s);
    _refresh();
  }

  /// End of a stroke; returns true when a closed shape was filled.
  bool end() {
    if (strokes.isEmpty || strokes.last.length == 6 && strokes.last[5] >= endFill) return false;
    final before = _count();
    final mk = <num>[0, 0, 0, 0, 0, (!erase && fillShapes) ? endFill : endOnly];
    strokes.add(mk);
    _raster.add(mk);
    final filled = _count() > before;
    _refresh();
    return filled;
  }

  int _count() {
    var c = 0;
    for (final v in mask) {
      c += v;
    }
    return c;
  }

  void clear() {
    strokes.clear();
    mask.fillRange(0, mask.length, 0);
    _raster = StrokeRaster(mask, w, h);
    image?.dispose();
    image = null;
    _gen++;
    notifyListeners();
  }

  /// A copy of the strokes for a correction record (ends with an end marker).
  List<List<num>> recordStrokes() {
    final out = [for (final s in strokes) List<num>.from(s)];
    if (out.isNotEmpty && out.last[5] < endFill) out.add([0, 0, 0, 0, 0, endOnly]);
    return out;
  }

  void _refresh() {
    if (_imgBusy) {
      _imgAgain = true;
      return;
    }
    _imgBusy = true;
    final gen = _gen;
    final px = Uint8List(w * h * 4);
    for (var i = 0; i < w * h; i++) {
      if (mask[i] == 0) continue;
      // edge pixels strong, inside a light tint
      final x = i % w, y = i ~/ w;
      final edge = x == 0 || y == 0 || x == w - 1 || y == h - 1 ||
          mask[i - 1] == 0 || mask[i + 1] == 0 || mask[i - w] == 0 || mask[i + w] == 0;
      // premultiplied alpha
      final a = edge ? 235 : 56;
      px[i * 4] = 30 * a ~/ 255;
      px[i * 4 + 1] = 120 * a ~/ 255;
      px[i * 4 + 2] = 255 * a ~/ 255;
      px[i * 4 + 3] = a;
    }
    ui.decodeImageFromPixels(px, w, h, ui.PixelFormat.rgba8888, (img) {
      _imgBusy = false;
      if (gen != _gen) {
        img.dispose();
      } else {
        image?.dispose();
        image = img;
        notifyListeners();
      }
      if (_imgAgain) {
        _imgAgain = false;
        _refresh();
      }
    });
  }

  @override
  void dispose() {
    image?.dispose();
    super.dispose();
  }
}

class _SelectionPainter extends CustomPainter {
  final SelectionController c;
  final Offset? cursor;
  final double cursorR;
  _SelectionPainter(this.c, this.cursor, this.cursorR) : super(repaint: c);
  @override
  void paint(Canvas canvas, Size size) {
    final img = c.image;
    if (img != null) {
      canvas.drawImageRect(
        img,
        Rect.fromLTWH(0, 0, img.width.toDouble(), img.height.toDouble()),
        Offset.zero & size,
        Paint()..filterQuality = FilterQuality.low,
      );
    }
    if (cursor != null) {
      canvas.drawCircle(
        cursor!,
        cursorR,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = cursorR * 0.06
          ..color = const Color(0xE6FFFFFF),
      );
      canvas.drawCircle(
        cursor!,
        cursorR,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = cursorR * 0.03
          ..color = const Color(0xFF1E78FF),
      );
    }
  }

  @override
  bool shouldRepaint(_SelectionPainter o) => o.cursor != cursor || o.cursorR != cursorR;
}

/// Overlay laid exactly over the artwork (same size). [scale] reports the current zoom so the brush
/// keeps its on-screen size. Painting is enabled with [painting].
class SelectionLayer extends StatefulWidget {
  final SelectionController controller;
  final bool painting;
  final double Function() zoom;
  final void Function(bool filled)? onStrokeEnd;
  const SelectionLayer({
    super.key,
    required this.controller,
    required this.painting,
    required this.zoom,
    this.onStrokeEnd,
  });
  @override
  State<SelectionLayer> createState() => _SelectionLayerState();
}

class _SelectionLayerState extends State<SelectionLayer> {
  final Set<int> _down = {};
  Offset? _last, _cursor;
  int? _painter;
  Timer? _hide;

  @override
  void dispose() {
    _hide?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    return LayoutBuilder(
      builder: (ctx, box) {
        final size = box.biggest;
        final perCanvas = size.width / c.extentX; // local px per canvas unit
        double rLocal() => c.brushScreen / math.max(widget.zoom(), 1e-3);
        Offset toCanvas(Offset p) => p / perCanvas;
        void seg(Offset a, Offset b) {
          final ca = toCanvas(a), cb = toCanvas(b);
          c.segment(ca.dx, ca.dy, cb.dx, cb.dy, rLocal() / perCanvas);
        }

        final paint = CustomPaint(
          size: size,
          painter: _SelectionPainter(c, widget.painting ? _cursor : null, rLocal()),
        );
        if (!widget.painting) return IgnorePointer(child: paint);
        return Listener(
          behavior: HitTestBehavior.translucent,
          onPointerDown: (e) {
            _down.add(e.pointer);
            if (_down.length == 1) {
              _painter = e.pointer;
              _last = e.localPosition;
              _hide?.cancel();
              setState(() => _cursor = e.localPosition);
              // paint on the first move, so a two-finger pinch that lands one finger first paints nothing
            } else {
              // a second finger: this is a zoom / pan, not a stroke
              if (_painter != null && c.strokes.isNotEmpty && c.strokes.last[5] < endFill) c.end();
              _painter = null;
              setState(() => _cursor = null);
            }
          },
          onPointerMove: (e) {
            if (e.pointer != _painter || _last == null) return;
            final p = e.localPosition;
            if ((p - _last!).distance >= 0.25 * rLocal() || c.strokes.isEmpty || c.strokes.last[5] >= endFill) {
              seg(_last!, p);
              _last = p;
            }
            setState(() => _cursor = p);
          },
          onPointerUp: (e) {
            _down.remove(e.pointer);
            if (e.pointer == _painter) {
              if (_last != null && (c.strokes.isEmpty || c.strokes.last[5] >= endFill)) seg(_last!, _last!); // a tap = a dab
              final filled = c.end();
              if (filled) HapticFeedback.mediumImpact();
              widget.onStrokeEnd?.call(filled);
              _painter = null;
              _last = null;
              _hide = Timer(const Duration(milliseconds: 600), () {
                if (mounted) setState(() => _cursor = null);
              });
            }
          },
          onPointerCancel: (e) {
            _down.remove(e.pointer);
            if (e.pointer == _painter) {
              c.end();
              _painter = null;
            }
          },
          child: paint,
        );
      },
    );
  }
}
