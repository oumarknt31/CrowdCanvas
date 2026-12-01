// Gallery mockup (port of crowd_art/rendering/mockup.py): the artwork in a moulded frame with a
// bevelled white mat, on a softly lit wall, with a drop shadow and a faint glass sheen. Procedural;
// only the rendered artwork is used.
import 'dart:math' as math;
import 'dart:ui' as ui;

import 'package:material_ui/material_ui.dart';

const mockFrames = {
  'black': (Color(0xFF1C1B1A), Color(0xFF464442), false),
  'oak': (Color(0xFF9E764C), Color(0xFFCCA676), true),
  'walnut': (Color(0xFF583A28), Color(0xFF8C6446), true),
  'white': (Color(0xFFECEAE4), Color(0xFFFCFBF8), false),
};
const mockWalls = {
  'warm': Color(0xFFE2DCD2),
  'grey': Color(0xFFCECECC),
  'sage': Color(0xFFC4CCBE),
  'night': Color(0xFF34363A),
};

void paintMockup(Canvas c, Size size, ui.Image art, String frame, String wall) {
  final W = size.width, H = size.height;
  final wc = mockWalls[wall]!;
  final (base, lit, grain) = mockFrames[frame]!;
  // wall with a soft light from the upper left
  c.drawRect(Offset.zero & size, Paint()..color = wc);
  c.drawRect(
    Offset.zero & size,
    Paint()
      ..shader = ui.Gradient.radial(
        Offset(0.35 * W, 0.15 * H),
        1.2 * math.max(W, H),
        [Colors.white.withValues(alpha: 0.10), Colors.black.withValues(alpha: 0.16)],
      ),
  );
  // geometry: artwork 62 % of the height
  final ah = 0.62 * H, aw = ah * art.width / art.height;
  final mat = 0.085 * ah, fw = 0.045 * ah;
  final ow = aw + 2 * (mat + fw), oh = ah + 2 * (mat + fw);
  final x0 = (W - ow) / 2, y0 = 0.47 * H - oh / 2;
  final outer = Rect.fromLTWH(x0, y0, ow, oh);
  // drop shadow (down-right)
  c.drawRect(
    outer.shift(Offset(0.0075 * H, 0.0165 * H)),
    Paint()
      ..color = Colors.black.withValues(alpha: 0.30)
      ..maskFilter = MaskFilter.blur(BlurStyle.normal, 0.016 * H),
  );
  // moulding: lit top / left bevel, darker bottom / right
  c.drawRect(outer, Paint()..color = base);
  final tl = Path()
    ..moveTo(x0, y0)
    ..lineTo(x0 + ow, y0)
    ..lineTo(x0 + ow - fw, y0 + fw)
    ..lineTo(x0 + fw, y0 + fw)
    ..lineTo(x0 + fw, y0 + oh - fw)
    ..lineTo(x0, y0 + oh)
    ..close();
  c.drawPath(tl, Paint()..color = Color.lerp(base, lit, 0.75)!);
  final br = Path()
    ..moveTo(x0 + ow, y0)
    ..lineTo(x0 + ow, y0 + oh)
    ..lineTo(x0, y0 + oh)
    ..lineTo(x0 + fw, y0 + oh - fw)
    ..lineTo(x0 + ow - fw, y0 + oh - fw)
    ..lineTo(x0 + ow - fw, y0 + fw)
    ..close();
  c.drawPath(br, Paint()..color = Color.lerp(base, Colors.black, 0.18)!);
  if (grain) {
    final rnd = math.Random(3);
    final gp = Paint()..strokeWidth = math.max(0.6, fw * 0.02);
    for (var k = 0; k < 140; k++) {
      final t = rnd.nextDouble();
      gp.color = (rnd.nextBool() ? Colors.black : Colors.white).withValues(alpha: 0.05 + 0.04 * rnd.nextDouble());
      // grain runs along each side
      c.drawLine(Offset(x0 + t * ow, y0 + rnd.nextDouble() * fw), Offset(x0 + (t + 0.2) * ow, y0 + rnd.nextDouble() * fw), gp);
      c.drawLine(Offset(x0 + t * ow, y0 + oh - rnd.nextDouble() * fw), Offset(x0 + (t + 0.2) * ow, y0 + oh - rnd.nextDouble() * fw), gp);
      c.drawLine(Offset(x0 + rnd.nextDouble() * fw, y0 + t * oh), Offset(x0 + rnd.nextDouble() * fw, y0 + (t + 0.2) * oh), gp);
      c.drawLine(Offset(x0 + ow - rnd.nextDouble() * fw, y0 + t * oh), Offset(x0 + ow - rnd.nextDouble() * fw, y0 + (t + 0.2) * oh), gp);
    }
  }
  // mat with a bevel
  final matR = Rect.fromLTWH(x0 + fw, y0 + fw, ow - 2 * fw, oh - 2 * fw);
  c.drawRect(matR, Paint()..color = const Color(0xFFF6F4EE));
  final artR = Rect.fromLTWH(x0 + fw + mat, y0 + fw + mat, aw, ah);
  final bev = math.max(1.5, 0.004 * H);
  c.drawRect(artR.inflate(bev), Paint()..color = const Color(0xFFFCFBF7));
  c.drawRect(
    artR.inflate(bev),
    Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 0.6
      ..color = Colors.black.withValues(alpha: 0.10),
  );
  c.drawImageRect(
    art,
    Rect.fromLTWH(0, 0, art.width.toDouble(), art.height.toDouble()),
    artR,
    Paint()..filterQuality = FilterQuality.high,
  );
  // inner shadow of the mat on the artwork (top / left)
  c.save();
  c.clipRect(artR);
  final ish = Paint()
    ..color = Colors.black.withValues(alpha: 0.10)
    ..maskFilter = MaskFilter.blur(BlurStyle.normal, 0.004 * H);
  c.drawRect(Rect.fromLTWH(artR.left - 20, artR.top - 20, artR.width + 40, 20 + 0.002 * H), ish);
  c.drawRect(Rect.fromLTWH(artR.left - 20, artR.top - 20, 20 + 0.002 * H, artR.height + 40), ish);
  c.restore();
  // glass sheen
  c.save();
  c.clipRect(matR);
  c.drawRect(
    matR,
    Paint()
      ..shader = ui.Gradient.linear(matR.topLeft, matR.bottomRight, [
        Colors.white.withValues(alpha: 0),
        Colors.white.withValues(alpha: 0.07),
        Colors.white.withValues(alpha: 0),
      ], [0.42, 0.52, 0.62]),
  );
  c.restore();
}

class MockupPainter extends CustomPainter {
  final ui.Image art;
  final String frame, wall;
  MockupPainter(this.art, this.frame, this.wall);
  @override
  void paint(Canvas canvas, Size size) => paintMockup(canvas, size, art, frame, wall);
  @override
  bool shouldRepaint(MockupPainter o) => o.art != art || o.frame != frame || o.wall != wall;
}

Future<ui.Image> renderMockup(ui.Image art, String frame, String wall, {int w = 2400, int h = 1800}) async {
  final rec = ui.PictureRecorder();
  final c = Canvas(rec);
  paintMockup(c, Size(w.toDouble(), h.toDouble()), art, frame, wall);
  final pic = rec.endRecording();
  final img = await pic.toImage(w, h);
  pic.dispose();
  return img;
}
