// GPU rendering of a Scene with Canvas.drawRawAtlas.
//
// Image model (same as the desktop compositor, crowd_art/rendering/compositor.py):
//   1. paper (baked from the desktop's procedural paper)
//   2. ground shadows, max-combined (one sun, overlapping shadows do not double-darken):
//      a layer cleared to black receives every shadow tile with BlendMode.lighten (= max); on
//      restore it is inverted and multiplied onto the paper: paper * (1 - k S)
//   3. figures in painter order; each figure is up to five quads in one drawAtlas call:
//      silhouette tinted with its "top" colour, then the bottom / skin / hair / shoes part
//      masks tinted with their colours (BlendMode.modulate: sheet grey shading x colour).
// Only paper, shadows and motif sprites are drawn: no photo pixel can reach the artwork.
import 'dart:math' as math;
import 'dart:typed_data';
import 'dart:ui' as ui;

import '../engine/animation.dart';
import '../engine/color.dart';
import '../engine/scene.dart';
import '../engine/style.dart';

/// Reference drawing scale: canvas units -> px (the caller scales the canvas).
const double kRefLong = 1000.0;

class MotifKit {
  final String family;
  final ui.Image figures, shadows, paper;
  final AtlasMeta meta;
  final Style style;
  final ui.Image? figuresLo; // overview sheet (tiles minified in linear light by meta.loFactor)
  MotifKit(this.family, this.figures, this.shadows, this.paper, this.meta, this.style, {this.figuresLo});
  bool get hasLo => figuresLo != null && meta.loLevels.isNotEmpty;
}

class QuadBuf {
  Float32List xf, rc;
  Int32List col;
  int n = 0;
  QuadBuf(int cap) : xf = Float32List(cap * 4), rc = Float32List(cap * 4), col = Int32List(cap);
  void ensure(int cap) {
    if (col.length >= cap) return;
    xf = Float32List(cap * 4);
    rc = Float32List(cap * 4);
    col = Int32List(cap);
  }
}

int _argb(double r, double g, double b, [int a = 255]) =>
    (a << 24) |
    ((r * 255).round().clamp(0, 255) << 16) |
    ((g * 255).round().clamp(0, 255) << 8) |
    (b * 255).round().clamp(0, 255);

/// Colour headroom: palette colour x gain x shade_max reaches ~1.6 (sunlit light skin is
/// brighter than the paper). Colours are stored divided by kHeadroom and the figure paint's
/// colour filter multiplies the drawn result back (sRGB-domain factor), so nothing clips early.
const double kHeadroom = 2.0;
final double _headroomSrgb = math.pow(kHeadroom, 1 / 2.2).toDouble();
List<double> _gainMatrix(double g) => [g, 0, 0, 0, 0, 0, g, 0, 0, 0, 0, 0, g, 0, 0, 0, 0, 0, 1, 0];


class SceneDrawer {
  final Scene scene;
  final MotifKit kit;
  late final Int32List partColors; // n * 5 ARGB (sRGB, x shade_max)
  late final Float32List shadowGrey; // per figure shadow strength in the lighten layer
  final QuadBuf figs, shads;
  final QuadBuf figsLo; // same quads into the overview sheet (colours shared with figs)
  final double kSh;
  late final double _paperS = () {
    final p = kit.style.paperSrgb8;
    return (0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2]) / 255.0;
  }();
  // painter-order bands (index ranges) with bounds for display-list culling
  final List<(int, int, ui.Rect)> _bands = [];

  SceneDrawer(this.scene, this.kit)
    : figs = QuadBuf(scene.n * 5),
      figsLo = QuadBuf(kit.hasLo ? scene.n * 5 : 1),
      shads = QuadBuf(scene.n),
      kSh = ((kit.style.light['shadow_strength'] ?? 0.35) as num).toDouble() {
    final n = scene.n;
    partColors = Int32List(n * 5);
    shadowGrey = Float32List(n);
    final sm = kit.meta.shadeMax / kHeadroom;
    for (var i = 0; i < n; i++) {
      for (var k = 0; k < 5; k++) {
        final o = i * 15 + k * 3;
        partColors[i * 5 + k] = _argb(
          linearToSrgb(scene.colors[o] * sm),
          linearToSrgb(scene.colors[o + 1] * sm),
          linearToSrgb(scene.colors[o + 2] * sm),
        );
      }
      // sRGB-space amount subtracted from the paper at full shadow: paper_s - srgb(paper_lin (1 - k fg))
      final lin = (1 - kSh * scene.shadowK[i]).clamp(0.0, 1.0);
      shadowGrey[i] = (_paperS - linearToSrgb(srgbToLinear(_paperS) * lin)).clamp(0.0, 1.0);
    }
    layoutStill();
  }

  /// Write one figure's quads (5 part slots + 1 shadow slot) at feet (X, Y) in reference px.
  void _write(int i, int slot, int assetIdx, double X, double Y, double lift, double shadowF, {bool visible = true}) {
    final a = kit.meta.assets[assetIdx];
    final hpx = scene.h[i] * kRefLong;
    final k = hpx / a.fh;
    final fo = slot * 5;
    final xf = figs.xf, rc = figs.rc;
    final lo = kit.hasLo;
    final lxf = figsLo.xf, lrc = figsLo.rc;
    var lvl = 0;
    if (lo) {
      // the chain level whose resolution is closest to (not below half of) the on-screen size
      final screen = math.max(hpx * _loPx, 1e-3);
      final levels = kit.meta.loLevels;
      while (lvl < levels.length - 1 && a.fh / levels[lvl + 1] >= screen) {
        lvl++;
      }
    }
    final lf = lo ? kit.meta.loLevels[lvl] : 1.0;
    for (var p = 0; p < 5; p++) {
      final t = a.tiles[p];
      final q = (fo + p) * 4;
      if (lo) {
        final tlv = a.tilesLo.length > p ? a.tilesLo[p] : null;
        final tl = tlv?[lvl];
        if (t == null || tl == null || !visible) {
          lxf[q] = 1;
          lxf[q + 1] = 0;
          lxf[q + 2] = X;
          lxf[q + 3] = Y;
          lrc[q] = 0;
          lrc[q + 1] = 0;
          lrc[q + 2] = 1;
          lrc[q + 3] = 1;
        } else {
          lxf[q] = k * lf;
          lxf[q + 1] = 0;
          lxf[q + 2] = X + (t[4] - a.ax) * k;
          lxf[q + 3] = Y - lift + (t[5] - a.ay) * k;
          lrc[q] = tl[0];
          lrc[q + 1] = tl[1];
          lrc[q + 2] = tl[0] + tl[2];
          lrc[q + 3] = tl[1] + tl[3];
        }
      }
      if (t == null || !visible) {
        // a transparent 1x1 texel of the sheet's corner gutter (degenerate quads can make a
        // backend drop the whole atlas call)
        xf[q] = 1;
        xf[q + 1] = 0;
        xf[q + 2] = X;
        xf[q + 3] = Y;
        rc[q] = 0;
        rc[q + 1] = 0;
        rc[q + 2] = 1;
        rc[q + 3] = 1;
        continue;
      }
      xf[q] = k;
      xf[q + 1] = 0;
      xf[q + 2] = X + (t[4] - a.ax) * k;
      xf[q + 3] = Y - lift + (t[5] - a.ay) * k;
      rc[q] = t[0];
      rc[q + 1] = t[1];
      rc[q + 2] = t[0] + t[2];
      rc[q + 3] = t[1] + t[3];
    }
    final s = a.shadow;
    final q = slot * 4;
    final sx = shads.xf, sr = shads.rc;
    if (s == null || !visible || shadowF <= 0) {
      // shadow tiles are opaque black outside the shadow: a black texel adds nothing under "lighten"
      sx[q] = 1;
      sx[q + 1] = 0;
      sx[q + 2] = X;
      sx[q + 3] = Y;
      sr[q] = 0;
      sr[q + 1] = 0;
      sr[q + 2] = 1;
      sr[q + 3] = 1;
    } else {
      final ks = k / kit.meta.shadowScale;
      sx[q] = ks;
      sx[q + 1] = 0;
      sx[q + 2] = X + (s[4] / kit.meta.shadowScale - a.ax) * k + lift * _shDx;
      sx[q + 3] = Y + (s[5] / kit.meta.shadowScale - a.ay) * k + lift * _shDy;
      sr[q] = s[0];
      sr[q + 1] = s[1];
      sr[q + 2] = s[0] + s[2];
      sr[q + 3] = s[1] + s[3];
    }
    final g = (shadowGrey[i] * shadowF * 255).round().clamp(0, 255);
    shads.col[slot] = (255 << 24) | (g << 16) | (g << 8) | g;
    for (var p = 0; p < 5; p++) {
      figs.col[fo + p] = partColors[i * 5 + p];
    }
  }

  double _shDx = 0.63, _shDy = 0.77;

  /// Quads of the finished artwork, split into painter-order bands with bounds.
  void layoutStill() {
    final n = scene.n;
    figs.n = n * 5;
    shads.n = n;
    for (var i = 0; i < n; i++) {
      _write(i, i, scene.asset[i], scene.x[i] * kRefLong, scene.y[i] * kRefLong, 0, 1);
    }
    _bands.clear();
    const nb = 28;
    for (var b = 0; b < nb; b++) {
      final i0 = b * n ~/ nb, i1 = (b + 1) * n ~/ nb;
      if (i1 <= i0) continue;
      var x0 = double.infinity, y0 = double.infinity, x1 = -double.infinity, y1 = -double.infinity;
      for (var i = i0; i < i1; i++) {
        final X = scene.x[i] * kRefLong, Y = scene.y[i] * kRefLong, hp = scene.h[i] * kRefLong;
        x0 = math.min(x0, X - 1.6 * hp);
        x1 = math.max(x1, X + 1.6 * hp);
        y0 = math.min(y0, Y - 1.6 * hp);
        y1 = math.max(y1, Y + 1.2 * hp);
      }
      _bands.add((i0, i1, ui.Rect.fromLTRB(x0, y0, x1, y1)));
    }
  }

  static const _exp = int.fromEnvironment('EXP');
  ui.Paint figurePaint() {
    final p = ui.Paint()..filterQuality = _exp == 3 ? ui.FilterQuality.high : (_exp == 4 ? ui.FilterQuality.low : ui.FilterQuality.medium);
    if (_exp != 2) p.colorFilter = ui.ColorFilter.matrix(_gainMatrix(_headroomSrgb));
    return p;
  }

  ui.Rect get bounds => ui.Rect.fromLTWH(0, 0, scene.extentX * kRefLong, scene.extentY * kRefLong);

  void drawPaper(ui.Canvas c) {
    final p = kit.paper;
    c.drawImageRect(
      p,
      ui.Rect.fromLTWH(0, 0, p.width.toDouble(), p.height.toDouble()),
      bounds,
      ui.Paint()..filterQuality = ui.FilterQuality.medium,
    );
  }

  /// Median on-reference figure height and median sprite height: decides when the overview sheet
  /// (sprites pre-minified in linear light) is used instead of the full-resolution one.
  late final double _medFigRef = () {
    if (scene.n == 0) return 1.0;
    final v = Float32List.fromList(scene.h)..sort();
    return v[v.length ~/ 2] * kRefLong;
  }();
  late final double _medSpriteLo = () {
    if (!kit.hasLo || scene.n == 0) return 0.0;
    final v = Float32List(scene.n);
    for (var i = 0; i < scene.n; i++) {
      v[i] = kit.meta.assets[scene.asset[i]].fh;
    }
    v.sort();
    return v[v.length ~/ 2] / kit.meta.loLevels.first;
  }();

  /// True when figures drawn at [pxPerRef] device pixels per reference unit are no larger than the
  /// overview sheet's resolution (so that sheet is only ever minified, never magnified).
  bool useLo(double pxPerRef) => kit.hasLo && _medFigRef * pxPerRef <= _medSpriteLo;

  /// Last on-screen scale of animation frames (device px per reference unit).
  double framePx = 2.0;

  /// Device pixels per reference unit the overview quads are laid out for (chain level choice).
  double _loPx = 1.0;
  final Map<int, ui.Picture> _loPictures = {};

  /// The still from the overview sheet for this on-screen scale (cached per power-of-two bucket).
  ui.Picture pictureLoFor(double pxPerRef) {
    final b = (math.log(math.max(pxPerRef, 1e-3)) / math.ln2).round();
    return _loPictures.putIfAbsent(b, () {
      setLoScale(math.pow(2.0, b).toDouble());
      return recordStill(lo: true);
    });
  }

  /// Re-lay the still's overview quads for [pxPerRef] (levels chosen per figure).
  void setLoScale(double pxPerRef) {
    if (!kit.hasLo) return;
    _loPx = pxPerRef;
    for (var i = 0; i < scene.n; i++) {
      _write(i, i, scene.asset[i], scene.x[i] * kRefLong, scene.y[i] * kRefLong, 0, 1);
    }
  }

  /// Draw the finished artwork in reference coordinates (long edge = kRefLong).
  void drawStill(ui.Canvas c, {bool lo = false}) {
    drawPaper(c);
    _drawShadows(c, _bands);
    final paint = figurePaint();
    final q = lo && kit.hasLo ? figsLo : figs;
    final img = lo && kit.hasLo ? kit.figuresLo! : kit.figures;
    for (final (i0, i1, r) in _bands) {
      c.drawRawAtlas(
        img,
        Float32List.sublistView(q.xf, i0 * 20, i1 * 20),
        Float32List.sublistView(q.rc, i0 * 20, i1 * 20),
        Int32List.sublistView(figs.col, i0 * 5, i1 * 5),
        ui.BlendMode.modulate,
        r,
        paint,
      );
    }
  }

  void _drawShadows(ui.Canvas c, List<(int, int, ui.Rect)> bands) {
    if (_exp == 1) return;
    // Shadow opacities are max-combined (BlendMode.lighten) in a transparent layer, which is then
    // subtracted from the paper on restore (BlendMode.difference: |paper - L| = paper - L).
    // Colours carry k x fg x paper, so paper - L = paper (1 - k fg S) as in the desktop model.
    // (A multiply layer with an inverting colour filter was clean too, but Impeller ignored the
    // parent clip for it when zoomed.)
    c.saveLayer(bounds, ui.Paint()..blendMode = ui.BlendMode.difference);
    final sp = ui.Paint()
      ..blendMode = ui.BlendMode.lighten
      ..filterQuality = ui.FilterQuality.medium;
    for (final (i0, i1, r) in bands) {
      c.drawRawAtlas(
        kit.shadows,
        Float32List.sublistView(shads.xf, i0 * 4, i1 * 4),
        Float32List.sublistView(shads.rc, i0 * 4, i1 * 4),
        Int32List.sublistView(shads.col, i0, i1),
        ui.BlendMode.modulate,
        r.inflate(30),
        sp,
      );
    }
    c.restore();
  }

  /// Record the still as a Picture at reference scale (draw it with any transform: the GPU
  /// resamples the sprites at the current scale, so zoomed views stay crisp).
  ui.Picture recordStill({bool lo = false}) {
    final rec = ui.PictureRecorder();
    final c = ui.Canvas(rec, bounds);
    drawStill(c, lo: lo);
    return rec.endRecording();
  }

  // ------------------------------------------------------------------ animation frames
  Float32List? _ax, _ay, _alt, _shf;
  Int32List? _aa;

  /// Fill the quad buffers for animation time t (painter order: scene order).
  void layoutFrame(Assembly asm, double t, {double pxPerRef = 2.0}) {
    final n = scene.n;
    _loPx = pxPerRef;
    _ax ??= Float32List(n);
    _ay ??= Float32List(n);
    _alt ??= Float32List(n);
    _shf ??= Float32List(n);
    _aa ??= Int32List(n);
    _shDx = asm.shadowDirX;
    _shDy = asm.shadowDirY;
    asm.state(t, _ax!, _ay!, _aa!, _alt!, _shf!);
    for (var i = 0; i < n; i++) {
      final alt = _alt![i];
      _write(
        i,
        i,
        _aa![i],
        _ax![i] * kRefLong,
        _ay![i] * kRefLong,
        math.max(alt, 0) * kRefLong,
        _shf![i],
        visible: alt >= 0,
      );
    }
  }

  void drawFrame(ui.Canvas c, {bool lo = false}) {
    drawPaper(c);
    final all = [(0, scene.n, bounds.inflate(400))];
    _drawShadows(c, all);
    final useL = lo && kit.hasLo;
    final q = useL ? figsLo : figs;
    c.drawRawAtlas(useL ? kit.figuresLo! : kit.figures, q.xf, q.rc, figs.col, ui.BlendMode.modulate, null,
        figurePaint());
  }

  /// Render the still to an image of [longPx] on the long edge (export).
  Future<ui.Image> renderImage(int longPx) async {
    layoutStill();
    final s = longPx / kRefLong;
    final w = (scene.extentX * longPx).round(), h = (scene.extentY * longPx).round();
    final rec = ui.PictureRecorder();
    final c = ui.Canvas(rec, ui.Rect.fromLTWH(0, 0, w.toDouble(), h.toDouble()));
    c.scale(s);
    final lo = useLo(s);
    if (lo) setLoScale(s);
    drawStill(c, lo: lo);
    final pic = rec.endRecording();
    final img = await pic.toImage(w, h);
    pic.dispose();
    return img;
  }
}
