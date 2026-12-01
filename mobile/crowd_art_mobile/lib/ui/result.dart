// The studio: the finished portrait with a tool dock, as on the desktop.
//   Style    material (live thumbnails), new arrangement, colour accent
//   Tone     brightness, contrast, density, motif size, sharpness - for the whole picture or a painted area
//   Refine   paint an area (fill closed shapes), then redraw, fill in or remove it
//   Caption  a name or date written with the motifs
//   Animate  gather (order, duration) or reveal (the camera pulls back from the eyes); play or export video
//   Frame    the artwork framed on a gallery wall; save the mockup
//   Export   PNG at screen, print or large size
// Undo / redo cover every change. Every state is kept in the local gallery.
import 'dart:async';
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/scheduler.dart';
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';

import '../app/store.dart';
import '../app/studio.dart';
import '../app/theme.dart';
import '../app/video.dart';
import '../engine/aerial.dart' show resolveAerialEffects;
import '../engine/animation.dart';
import '../engine/target.dart';
import '../render/scene_drawer.dart';
import 'art_view.dart';
import 'common.dart';
import 'mockup.dart';
import 'reframe.dart';
import 'selection.dart';
import 'studio_widgets.dart';

const _tabs = [
  ToolTab('style', 'Style', Icons.palette_outlined),
  ToolTab('tone', 'Tone', Icons.tune_rounded),
  ToolTab('refine', 'Refine', Icons.brush_outlined),
  ToolTab('caption', 'Caption', Icons.text_fields_rounded),
  ToolTab('animate', 'Animate', Icons.play_circle_outline_rounded),
  ToolTab('frame', 'Frame', Icons.crop_portrait_rounded),
  ToolTab('export', 'Export', Icons.ios_share_rounded),
];

// Stage 29: the aerial crowd has Effects (Craig Alan) instead of area refining and captions
const _aerialTabs = [
  ToolTab('style', 'Style', Icons.palette_outlined),
  ToolTab('tone', 'Tone', Icons.tune_rounded),
  ToolTab('effects', 'Effects', Icons.auto_awesome_outlined),
  ToolTab('animate', 'Animate', Icons.play_circle_outline_rounded),
  ToolTab('frame', 'Frame', Icons.crop_portrait_rounded),
  ToolTab('export', 'Export', Icons.ios_share_rounded),
];

List<ToolTab> _tabsFor(String family) => family == 'aerial' ? _aerialTabs : _tabs;

class ResultScreen extends StatefulWidget {
  final Artwork? art;
  final Uint8List? photo;
  final Map<String, Artwork> cache;
  final SavedWork? saved;
  const ResultScreen._(this.art, this.photo, this.cache, this.saved);
  factory ResultScreen.fresh(Artwork art, Uint8List photo, Map<String, Artwork> cache) =>
      ResultScreen._(art, photo, cache, null);
  factory ResultScreen.saved(SavedWork w) => ResultScreen._(null, null, const {}, w);
  @override
  State<ResultScreen> createState() => _ResultScreenState();
}

class _ResultScreenState extends State<ResultScreen> with SingleTickerProviderStateMixin {
  Artwork? _art;
  Uint8List? _photo;
  final Map<String, Artwork> _cache = {};
  final List<Artwork> _hist = [];
  int _hi = -1;
  String? _workId;
  bool _photoOpened = false;
  String _tool = 'style';
  // busy
  bool _busy = false;
  String? _busyText;
  double? _progress;
  // canvas
  final _tc = TransformationController();
  double _zoom = 1;
  bool _comparing = false;
  // animation
  bool _playing = false;
  int _playKey = 0;
  String _animKind = 'gather';
  String _order = 'outside_in';
  double _gatherS = 5.0;
  late final Ticker _revealTicker = createTicker(_onReveal);
  final _revealT = ValueNotifier<double>(0);
  bool _revealing = false;
  // tone
  String _scope = 'whole';
  String _param = 'gamma';
  Map<String, double> _whole = {};
  final Map<String, double> _area = {for (final p in toneParams) p.key: 1.0};
  // selection
  SelectionController? _sel;
  String _brushMode = 'paint';
  // caption
  final _capText = TextEditingController();
  String _capPos = 'bottom';
  double _capSize = 0.05;
  // effects (aerial)
  String _fxMode = 'auto';
  Map<String, dynamic> _fx = resolveAerialEffects(null);
  // frame / export
  String _frame = 'black', _wall = 'warm';
  ui.Image? _mockArt;
  int _exportLong = 4096;

  @override
  void initState() {
    super.initState();
    _tc.addListener(() {
      final z = _tc.value.getMaxScaleOnAxis();
      if ((z - _zoom).abs() > 0.02) setState(() => _zoom = z);
    });
    if (widget.art != null) {
      _photo = widget.photo;
      _photoOpened = true;
      _cache.addAll(widget.cache);
      _show(widget.art!, push: true);
      _playing = true;
      _autosave();
    } else {
      _loadSaved();
    }
  }

  Future<void> _loadSaved() async {
    final w = widget.saved!;
    final scene = await WorkStore.instance.loadScene(w);
    final a = await Studio.instance.fromScene(w.family, scene, w.settings, info: w.info);
    _photo = await w.photo.readAsBytes();
    _workId = w.id;
    if (mounted) setState(() => _show(a, push: true));
  }

  /// Make [a] the displayed artwork (optionally a new undo step) and sync the controls to it.
  void _show(Artwork a, {bool push = false}) {
    if (push) {
      if (_hi < _hist.length - 1) _hist.removeRange(_hi + 1, _hist.length);
      _hist.add(a);
      if (_hist.length > 12) _hist.removeAt(0);
      _hi = _hist.length - 1;
    }
    final s = a.settings;
    _art = a;
    _whole = {'gamma': s.gamma, 'contrast': s.contrast, 'density': s.density, 'size': s.size, 'sharpness': s.sharpness};
    final cap = s.caption;
    _capText.text = s.hasCaption ? cap!['text'] as String : _capText.text;
    if (s.hasCaption) {
      _capPos = (cap!['position'] as String?) ?? 'bottom';
      _capSize = (cap['size'] as num?)?.toDouble() ?? 0.05;
    }
    final eff = s.effects;
    _fxMode = (eff?['mode'] as String?) ?? 'auto';
    _fx = resolveAerialEffects(eff);
    if (_fxMode != 'custom') {
      // My choice starts from what the automatic analysis applied to this portrait
      _fx = _fxFromApplied(a.info['effects']);
    }
    if (!_tabsFor(a.family).any((t) => t.id == _tool)) _tool = 'style';
    if (a.family == 'aerial') _scope = 'whole';
    if (_sel == null || _sel!.extentX != a.scene.extentX || _sel!.extentY != a.scene.extentY) {
      _sel?.dispose();
      _sel = SelectionController(a.scene.extentX, a.scene.extentY);
    }
    _mockArt?.dispose();
    _mockArt = null;
    if (_tool == 'frame') _prepareMockup();
  }

  Future<void> _autosave() async {
    final a = _art, p = _photo;
    if (a == null || p == null) return;
    final w = await WorkStore.instance.save(a, p, id: _workId);
    _workId = w.id;
  }

  void _setBusy(String? text, {double? progress}) => setState(() {
    _busy = text != null;
    _busyText = text;
    _progress = progress;
  });

  Future<void> _ensurePhoto() async {
    if (_photoOpened) return;
    _setBusy('Reading the photo again');
    await Studio.instance.openPhoto(_photo!);
    _photoOpened = true;
  }

  List<Map<String, dynamic>> _carried(UserSettings s) =>
      [for (final c in s.corrections) if (c['kind'] != 'redraw') c];

  Future<void> _recompose({String? family, UserSettings? settings, String? what}) async {
    final cur = _art!;
    final f = family ?? cur.family;
    var s = settings ?? cur.settings;
    s = s.copyWith(corrections: _carried(s));
    final key = '$f|${s.toJson()}';
    _setBusy(what ?? (family != null ? 'Changing material' : 'Redrawing'));
    try {
      await _ensurePhoto();
      _setBusy(what ?? (family != null ? 'Changing material' : 'Redrawing'));
      Artwork? a = _cache[key];
      if (a == null && s.toJson().toString() == const UserSettings().toJson().toString()) a = _cache[f];
      a ??= await Studio.instance.compose(f, s);
      _cache[key] = a;
      if (!mounted) return;
      HapticFeedback.lightImpact();
      setState(() {
        _show(a!, push: true);
        _busy = false;
        if (family != null) {
          _tc.value = Matrix4.identity();
          _playing = true;
          _playKey++;
        }
      });
      _autosave();
    } catch (e) {
      if (mounted) {
        _setBusy(null);
        toast(context, 'Could not redraw: $e');
      }
    }
  }

  Future<void> _applyArea(String kind, {Map<String, double>? adjust}) async {
    final a = _art, sel = _sel;
    if (a == null || sel == null) return;
    if (!sel.hasArea) {
      toast(context, 'Paint the area first: drag a finger over the part to change');
      return;
    }
    final corr = <String, dynamic>{
      'kind': kind,
      'amount': 2,
      'strokes': sel.recordStrokes(),
      if (adjust != null) 'adjust': adjust,
    };
    final s = a.settings.copyWith(corrections: [...a.settings.corrections, corr]);
    final names = {'adjust': 'Adjusting the area', 'redraw': 'Redrawing the area', 'fill': 'Filling in', 'remove': 'Clearing the area'};
    _setBusy(names[kind]);
    try {
      await _ensurePhoto();
      _setBusy(names[kind]);
      final sw = Stopwatch()..start();
      final b = await Studio.instance.correct(a, s, s.corrections.length);
      if (!mounted) return;
      HapticFeedback.mediumImpact();
      setState(() {
        _show(b, push: true);
        _busy = false;
      });
      toast(context, 'Area refined in ${(sw.elapsedMilliseconds / 1000).toStringAsFixed(1)} s · ${b.info['removed']} out, ${b.info['added']} in');
      _autosave();
    } catch (e) {
      if (mounted) {
        _setBusy(null);
        toast(context, 'Could not refine the area: $e');
      }
    }
  }

  void _undo() {
    if (_hi <= 0) return;
    HapticFeedback.selectionClick();
    setState(() {
      _hi--;
      _show(_hist[_hi]);
    });
    _autosave();
  }

  void _redo() {
    if (_hi >= _hist.length - 1) return;
    HapticFeedback.selectionClick();
    setState(() {
      _hi++;
      _show(_hist[_hi]);
    });
    _autosave();
  }

  // ------------------------------------------------------------------ animation
  void _play() {
    _stopReveal();
    _tc.value = Matrix4.identity();
    if (_animKind == 'reveal') {
      setState(() => _revealing = true);
      _revealT.value = 0;
      _revealTicker.start();
    } else {
      setState(() {
        _playing = true;
        _playKey++;
      });
    }
  }

  void _onReveal(Duration el) {
    final t = el.inMicroseconds / 1e6;
    _revealT.value = t;
    if (t >= revealSeconds) _stopReveal();
  }

  void _stopReveal() {
    if (_revealTicker.isActive) _revealTicker.stop();
    if (_revealing && mounted) setState(() => _revealing = false);
  }

  Future<void> _exportVideo() async {
    final a = _art;
    if (a == null) return;
    _stopReveal();
    _setBusy('Making the animation', progress: 0);
    try {
      void prog(double p) {
        if (mounted) _setBusy('Making the animation', progress: p);
      }

      final path = _animKind == 'reveal'
          ? await exportRevealVideo(a, onProgress: prog)
          : await exportAssemblyVideo(a, onProgress: prog, params: AnimParams(order: _order, gather: _gatherS));
      if (!mounted) return;
      _setBusy(null);
      await _share([XFile(path)]);
    } catch (e) {
      if (mounted) {
        _setBusy(null);
        toast(context, 'Video export failed: $e');
      }
    }
  }

  // ------------------------------------------------------------------ export / frame
  Future<void> _share(List<XFile> files) async {
    final box = context.findRenderObject() as RenderBox?;
    await SharePlus.instance.share(
      ShareParams(files: files, sharePositionOrigin: box == null ? null : box.localToGlobal(Offset.zero) & box.size),
    );
  }

  Future<void> _exportPng([int? long]) async {
    final a = _art;
    if (a == null) return;
    final L = long ?? _exportLong;
    _setBusy('Rendering $L px');
    try {
      final img = await a.drawer.renderImage(L);
      final bd = await img.toByteData(format: ui.ImageByteFormat.png);
      img.dispose();
      final dir = await getTemporaryDirectory();
      final f = File('${dir.path}/crowd_art_${a.family}_${L}px_${DateTime.now().millisecondsSinceEpoch}.png');
      await f.writeAsBytes(bd!.buffer.asUint8List());
      if (!mounted) return;
      _setBusy(null);
      await _share([XFile(f.path, mimeType: 'image/png')]);
    } catch (e) {
      if (mounted) {
        _setBusy(null);
        toast(context, 'Export failed at $L px: $e');
      }
    }
  }

  Future<void> _prepareMockup() async {
    final a = _art;
    if (a == null || _mockArt != null) return;
    final img = await a.drawer.renderImage(1400);
    a.drawer.layoutStill();
    if (!mounted || _art != a) {
      img.dispose();
      return;
    }
    setState(() => _mockArt = img);
  }

  Future<void> _saveMockup() async {
    final a = _art;
    if (a == null) return;
    _setBusy('Framing');
    try {
      final art = await a.drawer.renderImage(2000);
      final img = await renderMockup(art, _frame, _wall);
      art.dispose();
      final bd = await img.toByteData(format: ui.ImageByteFormat.png);
      img.dispose();
      final dir = await getTemporaryDirectory();
      final f = File('${dir.path}/crowd_art_mockup_${_frame}_$_wall.png');
      await f.writeAsBytes(bd!.buffer.asUint8List());
      if (!mounted) return;
      _setBusy(null);
      await _share([XFile(f.path, mimeType: 'image/png')]);
    } catch (e) {
      if (mounted) {
        _setBusy(null);
        toast(context, 'Could not save the mockup: $e');
      }
    }
  }

  void _pickTool(String t) {
    _stopReveal();
    setState(() {
      _tool = t;
      if (t == 'frame') _prepareMockup();
    });
  }

  @override
  void dispose() {
    _revealTicker.dispose();
    _revealT.dispose();
    _tc.dispose();
    _sel?.dispose();
    _capText.dispose();
    _mockArt?.dispose();
    super.dispose();
  }

  bool get _areaTools => _tool == 'refine' || (_tool == 'tone' && _scope == 'area');
  bool get _painting => _areaTools && _brushMode != 'move' && !_busy && !_playing && !_revealing;

  // ------------------------------------------------------------------ build
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final a = _art;
    final nCorr = a?.settings.corrections.length ?? 0;
    return Scaffold(
      resizeToAvoidBottomInset: true,
      body: SafeArea(
        bottom: false,
        child: Column(
          children: [
            _topBar(context, a, nCorr),
            Expanded(child: _canvas(context, a)),
            if (a != null) ...[
              AnimatedSize(
                duration: const Duration(milliseconds: 260),
                curve: Curves.easeOutCubic,
                alignment: Alignment.topCenter,
                child: Container(
                  width: double.infinity,
                  decoration: BoxDecoration(
                    color: p.surface,
                    borderRadius: const BorderRadius.vertical(top: Radius.circular(22)),
                    boxShadow: [BoxShadow(color: Colors.black.withValues(alpha: 0.06), blurRadius: 18, offset: const Offset(0, -4))],
                  ),
                  padding: const EdgeInsets.fromLTRB(18, 14, 18, 10),
                  child: AnimatedSwitcher(
                    duration: const Duration(milliseconds: 220),
                    child: KeyedSubtree(key: ValueKey('$_tool$_scope$_animKind'), child: _panel(context, a)),
                  ),
                ),
              ),
              ToolTabBar(tabs: _tabsFor(a.family), current: _tool, onPick: _pickTool, enabled: !_busy),
              SizedBox(height: MediaQuery.paddingOf(context).bottom * 0.6),
            ],
          ],
        ),
      ),
    );
  }

  Widget _circleButton(IconData i, String tip, VoidCallback? on) {
    final p = Palette.of(context);
    return Tooltip(
      message: tip,
      child: Material(
        color: p.raised,
        shape: CircleBorder(side: BorderSide(color: p.line, width: 0.5)),
        child: InkWell(
          customBorder: const CircleBorder(),
          onTap: on == null
              ? null
              : () {
                  HapticFeedback.selectionClick();
                  on();
                },
          child: SizedBox(width: 38, height: 38, child: Icon(i, size: 18, color: on == null ? p.faint : p.ink)),
        ),
      ),
    );
  }

  Widget _topBar(BuildContext context, Artwork? a, int nCorr) {
    final p = Palette.of(context);
    String sub;
    if (a == null) {
      sub = '';
    } else if (_zoom > 1.05) {
      sub = '${_zoom.toStringAsFixed(1)}× · pinch to explore';
    } else {
      sub = '${_fmt(a.scene.n)} motifs${nCorr > 0 ? ' · $nCorr area edit${nCorr > 1 ? 's' : ''}' : ''}';
    }
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 6, 12, 6),
      child: Row(
        children: [
          _circleButton(Icons.arrow_back_ios_new_rounded, 'Back', () => Navigator.pop(context)),
          Expanded(
            child: Column(
              children: [
                Text(a == null ? '' : 'Portrait in ${familyTitle(a.family).toLowerCase()}',
                    style: display(context, 21, italic: true)),
                const SizedBox(height: 1),
                Text(sub, style: body(context, 11.5, color: p.muted)),
              ],
            ),
          ),
          _circleButton(Icons.undo_rounded, 'Undo', _hi > 0 && !_busy ? _undo : null),
          const SizedBox(width: 6),
          _circleButton(Icons.redo_rounded, 'Redo', _hi < _hist.length - 1 && !_busy ? _redo : null),
        ],
      ),
    );
  }

  Widget _canvas(BuildContext context, Artwork? a) {
    final p = Palette.of(context);
    if (a == null) return const Center(child: CircularProgressIndicator(strokeWidth: 1.4));
    Widget content;
    if (_tool == 'frame') {
      content = Center(
        child: Padding(
          padding: const EdgeInsets.all(12),
          child: AspectRatio(
            aspectRatio: 4 / 3,
            child: ClipRRect(
              borderRadius: BorderRadius.circular(10),
              child: _mockArt == null
                  ? ColoredBox(color: mockWalls[_wall]!, child: const Center(child: CircularProgressIndicator(strokeWidth: 1.4)))
                  : CustomPaint(painter: MockupPainter(_mockArt!, _frame, _wall)),
            ),
          ),
        ),
      );
    } else {
      final Widget art;
      if (_playing) {
        art = AssemblyArtwork(
          a,
          key: ValueKey('anim$_playKey'),
          params: AnimParams(order: _order, gather: _gatherS),
          onDone: () {
            if (mounted) {
              HapticFeedback.mediumImpact();
              setState(() => _playing = false);
            }
          },
        );
      } else if (_revealing) {
        art = _RevealArtwork(a, _revealT);
      } else {
        art = Stack(
          children: [
            StillArtwork(a, key: ValueKey('still${a.hashCode}'), zoom: _tc),
            if (_sel != null && _areaTools)
              Positioned.fill(
                child: SelectionLayer(
                  controller: _sel!,
                  painting: _painting,
                  zoom: () => _tc.value.getMaxScaleOnAxis(),
                  onStrokeEnd: (filled) {
                    setState(() {});
                    if (filled) toast(context, 'Closed shape filled · use Erase to take part of it out');
                  },
                ),
              ),
          ],
        );
      }
      content = ClipRect(
        child: ZoomableArtwork(
          controller: _tc,
          panEnabled: !_painting,
          doubleTapEnabled: !_painting,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
            child: PrintFrame(
              radius: 2,
              child: AnimatedSwitcher(duration: const Duration(milliseconds: 380), child: art),
            ),
          ),
        ),
      );
    }
    return Stack(
      children: [
        Positioned.fill(child: content),
        if (_comparing && _photo != null)
          Positioned.fill(
            child: ColoredBox(
              color: p.bg,
              child: Padding(
                padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
                child: Center(child: PrintFrame(radius: 2, child: Image.memory(_photo!, fit: BoxFit.contain))),
              ),
            ),
          ),
        if (_tool != 'frame' && _photo != null)
          Positioned(
            right: 14,
            top: 8,
            child: Listener(
              onPointerDown: (_) {
                HapticFeedback.selectionClick();
                setState(() => _comparing = true);
              },
              onPointerUp: (_) => setState(() => _comparing = false),
              onPointerCancel: (_) => setState(() => _comparing = false),
              child: Tooltip(
                message: 'Hold to see the photo',
                child: _FloatingPill(icon: Icons.compare_rounded, label: _comparing ? 'Photo' : 'Hold'),
              ),
            ),
          ),
        if (_zoom > 1.05 && _tool != 'frame')
          Positioned(
            left: 14,
            top: 8,
            child: GestureDetector(
              onTap: () => _tc.value = Matrix4.identity(),
              child: _FloatingPill(icon: Icons.fit_screen_rounded, label: '${_zoom.toStringAsFixed(1)}×'),
            ),
          ),
        if (_painting && !(_sel?.hasArea ?? false))
          Positioned(
            left: 0,
            right: 0,
            top: 8,
            child: IgnorePointer(
              child: Center(
                child: _FloatingPill(
                icon: _brushMode == 'erase' ? Icons.auto_fix_normal_rounded : Icons.brush_rounded,
                label: _brushMode == 'erase' ? 'Drag to erase' : 'Drag to paint · pinch to zoom',
              ),
            ),
          ),
          ),
        if (_busy)
          Positioned.fill(
            child: ColoredBox(
              color: p.bg.withValues(alpha: 0.55),
              child: Center(
                child: Container(
                  padding: const EdgeInsets.fromLTRB(24, 20, 24, 18),
                  decoration: BoxDecoration(
                    color: p.raised,
                    borderRadius: BorderRadius.circular(20),
                    boxShadow: [BoxShadow(color: Colors.black.withValues(alpha: 0.12), blurRadius: 30, offset: const Offset(0, 10))],
                  ),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      SizedBox(
                        width: 28,
                        height: 28,
                        child: CircularProgressIndicator(strokeWidth: 1.6, color: p.ink, value: _progress),
                      ),
                      const SizedBox(height: 12),
                      Text('${_busyText ?? 'Working'}…', style: display(context, 21, italic: true)),
                      if (_progress != null)
                        Text('${(_progress! * 100).round()} %', style: body(context, 12, color: p.muted)),
                    ],
                  ),
                ),
              ),
            ),
          ),
      ],
    );
  }

  // ------------------------------------------------------------------ panels
  Widget _panel(BuildContext context, Artwork a) => switch (_tool) {
    'style' => _stylePanel(context, a),
    'tone' => _tonePanel(context, a),
    'refine' => _refinePanel(context, a),
    'caption' => _captionPanel(context, a),
    'animate' => _animatePanel(context, a),
    'frame' => _framePanel(context, a),
    'effects' => _effectsPanel(context, a),
    _ => _exportPanel(context, a),
  };

  // ------------------------------------------------------------------ reframe
  Future<void> _reframe() async {
    final a = _art;
    if (a == null) return;
    try {
      await _ensurePhoto();
    } catch (e) {
      if (mounted) toast(context, 'Could not read the photo: $e');
      return;
    }
    if (_busy) _setBusy(null);
    final ses = Studio.instance.session;
    if (ses == null || !mounted) return;
    final kit = await Studio.instance.kit(a.family);
    final (ex, ey) = kit.style.extent;
    final ar = a.info['auto_frame_rect'];
    final auto = ar is List && ar.length == 4 ? [for (final v in ar) (v as num).toDouble()] : <double>[0, 0, 1, 1];
    if (!mounted) return;
    final res = await Navigator.of(context).push<Object?>(fadeRoute(ReframePage(
      source: ses.source,
      aspect: ex / ey,
      autoRect: auto,
      startRect: a.settings.frame ?? auto,
    )));
    if (res == null || !mounted) return;
    if (res == 'auto') {
      if (a.settings.frame != null) await _recompose(settings: a.settings.copyWith(clearFrame: true), what: 'Reframing');
    } else {
      await _recompose(settings: a.settings.copyWith(frame: (res as List).cast<double>()), what: 'Reframing');
    }
  }

  // ------------------------------------------------------------------ effects (aerial)
  static const _fxDirs = [('auto', 'Best spot'), (315.0, '↗'), (270.0, '↑'), (225.0, '↖'), (180.0, '←'), (0.0, '→'),
    (135.0, '↙'), (90.0, '↓'), (45.0, '↘')];

  Map<String, dynamic> _fxFromApplied(dynamic applied) {
    final out = resolveAerialEffects({
      'disperse': {'on': false},
      'stream': {'on': false},
      'open_side': {'on': false},
    });
    if (applied is! List || applied.isEmpty) return resolveAerialEffects(null);
    for (final e in applied.cast<Map>()) {
      double d45(num v) => ((v / 45).round() * 45 % 360).toDouble();
      switch (e['kind']) {
        case 'disperse':
          out['disperse'] = {'on': true, 'dir': d45(e['dir'] as num), 'amount': (e['amount'] as num).toDouble()};
        case 'stream':
          out['stream'] = {'on': true, 'dir': d45(e['dir'] as num), 'kind': e['stream_kind'] ?? 'exit',
            'amount': (e['amount'] as num).toDouble()};
        case 'open_side':
          out['open_side'] = {'on': true, 'side': e['side'], 'amount': 1.0};
      }
    }
    return out;
  }

  Map<String, dynamic>? _fxSettings() => switch (_fxMode) {
    'auto' => null,
    'off' => {'mode': 'off'},
    _ => {'mode': 'custom', 'disperse': _fx['disperse'], 'stream': _fx['stream'], 'open_side': _fx['open_side']},
  };

  String _fxDescribe(dynamic applied) {
    if (applied is! List || applied.isEmpty) return _fxMode == 'off' ? 'No effects.' : 'No effect fitted this portrait.';
    String dirName(num d) => const {0: 'right', 45: 'bottom right', 90: 'bottom', 135: 'bottom left', 180: 'left',
      225: 'top left', 270: 'top', 315: 'top right'}[((d / 45).round() * 45) % 360]!;
    return 'On this portrait: ${[
      for (final e in applied.cast<Map>())
        switch (e['kind']) {
          'disperse' => 'breaking away ${dirName(e['dir'] as num)}',
          'stream' => 'trail ${e['stream_kind'] == 'entry' ? 'arriving' : 'leaving'} ${dirName(e['dir'] as num)}',
          _ => 'open ${e['side']} side',
        }
    ].join(' · ')}.';
  }

  Widget _dirChips(String key) {
    final cur = (_fx[key] as Map)['dir'];
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      child: Row(children: [
        for (final (v, t) in _fxDirs) ...[
          ChipButton(t, selected: v == cur || (v is double && cur is double && (v - cur).abs() < 1),
              onTap: () => setState(() => _fx[key] = {...(_fx[key] as Map), 'dir': v})),
          const SizedBox(width: 6),
        ],
      ]),
    );
  }

  Widget _fxRow(String key, String title, String hint) {
    final m = _fx[key] as Map;
    return Row(children: [
      Expanded(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title, style: body(context, 14, weight: 600)),
          Text(hint, style: body(context, 11.5, color: Palette.of(context).muted)),
        ]),
      ),
      Switch(value: m['on'] == true, onChanged: (v) => setState(() => _fx[key] = {...m, 'on': v})),
    ]);
  }

  Widget _effectsPanel(BuildContext context, Artwork a) {
    final p = Palette.of(context);
    final can = !_busy && !_playing;
    final changed = jsonish(_fxSettings()) != jsonish(a.settings.effects);
    final custom = _fxMode == 'custom';
    final d = _fx['disperse'] as Map, st = _fx['stream'] as Map, o = _fx['open_side'] as Map;
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _heading(context, 'Effects', 'The crowd breaks away, a trail leaves or arrives'),
        Segmented<String>(
          items: const [('auto', 'Automatic'), ('custom', 'My choice'), ('off', 'Off')],
          value: _fxMode,
          dense: true,
          onChanged: (v) => setState(() => _fxMode = v),
        ),
        if (custom)
          ConstrainedBox(
            constraints: const BoxConstraints(maxHeight: 300),
            child: SingleChildScrollView(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                const SizedBox(height: 10),
                _fxRow('disperse', 'Crowd breaking away', 'Part of the edge drifts into the open ground'),
                if (d['on'] == true) ...[
                  _dirChips('disperse'),
                  Slider(value: (d['amount'] as num).toDouble(), min: 0.1, max: 1.0,
                      onChanged: (v) => setState(() => _fx['disperse'] = {...d, 'amount': v})),
                ],
                _fxRow('stream', 'Trail of walkers', 'A file of people leaves the picture, or arrives'),
                if (st['on'] == true) ...[
                  _dirChips('stream'),
                  const SizedBox(height: 6),
                  Segmented<String>(
                    items: const [('exit', 'Leaving'), ('entry', 'Arriving')],
                    value: (st['kind'] as String?) ?? 'exit',
                    dense: true,
                    onChanged: (v) => setState(() => _fx['stream'] = {...st, 'kind': v}),
                  ),
                  Slider(value: (st['amount'] as num).toDouble(), min: 0.1, max: 1.0,
                      onChanged: (v) => setState(() => _fx['stream'] = {...st, 'amount': v})),
                ],
                _fxRow('open_side', 'Open lit side', 'The lit side’s outline is left out'),
                if (o['on'] == true)
                  Segmented<String>(
                    items: const [('auto', 'Lit side'), ('left', 'Left'), ('right', 'Right')],
                    value: (o['side'] as String?) ?? 'auto',
                    dense: true,
                    onChanged: (v) => setState(() => _fx['open_side'] = {...o, 'side': v}),
                  ),
              ]),
            ),
          ),
        const SizedBox(height: 8),
        Text(_fxDescribe(a.info['effects']), style: body(context, 12, color: p.muted)),
        const SizedBox(height: 6),
        Align(
          alignment: Alignment.centerRight,
          child: PillButton('Redraw with effects', icon: Icons.auto_awesome_outlined, onTap: !can || !changed
              ? null
              : () => _fxSettings() == null
                  ? _recompose(settings: a.settings.copyWith(clearEffects: true), what: 'Drawing the effects')
                  : _recompose(settings: a.settings.copyWith(effects: _fxSettings()), what: 'Drawing the effects')),
        ),
      ],
    );
  }

  static String jsonish(Object? o) => o == null ? 'null' : o.toString();

  Widget _heading(BuildContext context, String t, [String? hint]) {
    final p = Palette.of(context);
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          Text(t.toUpperCase(), style: label(context)),
          if (hint != null) ...[
            const SizedBox(width: 10),
            Expanded(
              child: Text(hint, maxLines: 1, overflow: TextOverflow.ellipsis, style: body(context, 12, color: p.muted)),
            ),
          ],
        ],
      ),
    );
  }

  Widget _stylePanel(BuildContext context, Artwork a) {
    final p = Palette.of(context);
    final can = !_busy && !_playing;
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _heading(context, 'Material', 'The same portrait, drawn with other motifs'),
        Row(
          children: [
            for (final f in families) ...[
              Expanded(
                child: GestureDetector(
                  onTap: !can || f == a.family ? null : () => _recompose(family: f),
                  child: Column(
                    children: [
                      AnimatedContainer(
                        duration: const Duration(milliseconds: 200),
                        padding: const EdgeInsets.all(2.5),
                        decoration: BoxDecoration(
                          borderRadius: BorderRadius.circular(12),
                          border: Border.all(color: f == a.family ? p.ink : Colors.transparent, width: 2),
                        ),
                        child: ClipRRect(
                          borderRadius: BorderRadius.circular(9),
                          child: AspectRatio(
                            aspectRatio: 1.15,
                            child: f == a.family
                                ? FittedBox(fit: BoxFit.cover, clipBehavior: Clip.hardEdge, child: SizedBox(width: 400, child: StillArtwork(a)))
                                : _cache[f] != null
                                ? FittedBox(fit: BoxFit.cover, clipBehavior: Clip.hardEdge, child: SizedBox(width: 400, child: StillArtwork(_cache[f]!)))
                                : Image.asset('assets/onboarding/$f.jpg', fit: BoxFit.cover),
                          ),
                        ),
                      ),
                      const SizedBox(height: 6),
                      Text(familyTitle(f),
                          style: body(context, 12.5, weight: f == a.family ? 650 : 500, color: f == a.family ? p.ink : p.muted)),
                    ],
                  ),
                ),
              ),
              if (f != families.last) const SizedBox(width: 10),
            ],
          ],
        ),
        const SizedBox(height: 12),
        Row(
          children: [
            ChipButton('New arrangement', icon: Icons.shuffle_rounded, onTap: !can
                ? null
                : () => _recompose(settings: a.settings.copyWith(seed: a.settings.seed + 7919), what: 'Rearranging')),
            const SizedBox(width: 8),
            ChipButton(a.settings.frame == null ? 'Reframe' : 'Reframed', icon: Icons.crop_rounded,
                selected: a.settings.frame != null, onTap: !can ? null : _reframe),
          ],
        ),
        const SizedBox(height: 4),
        Row(
          children: [
            const Spacer(),
            Text('Colour accent', style: body(context, 13, weight: 540)),
            const SizedBox(width: 4),
            Tooltip(
              message: 'Keep a strongly coloured detail (a red tie) in its own colour',
              child: Switch(
                value: a.settings.accent,
                onChanged: !can ? null : (v) => _recompose(settings: a.settings.copyWith(accent: v)),
              ),
            ),
          ],
        ),
      ],
    );
  }

  Widget _tonePanel(BuildContext context, Artwork a) {
    final p = Palette.of(context);
    final area = _scope == 'area';
    final vals = area ? _area : _whole;
    final s = a.settings;
    final changedWhole = (_whole['gamma'] != s.gamma) ||
        (_whole['contrast'] != s.contrast) ||
        (_whole['density'] != s.density) ||
        (_whole['size'] != s.size) ||
        (_whole['sharpness'] != s.sharpness);
    final areaAdj = {for (final e in _area.entries) if ((e.value - 1).abs() > 0.005) e.key: e.value};
    final can = !_busy && !_playing;
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (a.family != 'aerial')
          Segmented<String>(
            items: const [('whole', 'Whole picture'), ('area', 'Selected area')],
            value: _scope,
            dense: true,
            onChanged: (v) => setState(() => _scope = v),
          ),
        const SizedBox(height: 8),
        if (area) _brushBar(),
        ParamEditor(
          specs: toneParams,
          values: vals,
          current: _param,
          onPick: (k) => setState(() => _param = k),
          onChanged: (k, v) => setState(() => vals[k] = v),
        ),
        Row(
          children: [
            TextButton.icon(
              onPressed: () => setState(() {
                for (final k in vals.keys.toList()) {
                  vals[k] = 1.0;
                }
              }),
              icon: Icon(Icons.restart_alt_rounded, size: 18, color: p.muted),
              label: Text('Reset', style: body(context, 13, weight: 560, color: p.muted)),
            ),
            const Spacer(),
            if (area)
              PillButton('Apply to the area', icon: Icons.check_rounded,
                  onTap: !can || areaAdj.isEmpty || !(_sel?.hasArea ?? false) ? null : () => _applyArea('adjust', adjust: areaAdj))
            else
              PillButton('Redraw portrait', icon: Icons.brush_outlined, onTap: !can || !changedWhole
                  ? null
                  : () => _recompose(
                      settings: s.copyWith(
                        gamma: _whole['gamma'],
                        contrast: _whole['contrast'],
                        density: _whole['density'],
                        size: _whole['size'],
                        sharpness: _whole['sharpness'],
                      ),
                    )),
          ],
        ),
      ],
    );
  }

  Widget _brushBar() {
    final sel = _sel!;
    return Padding(
      padding: const EdgeInsets.only(bottom: 4),
      child: BrushBar(
        mode: _brushMode,
        onMode: (m) => setState(() {
          _brushMode = m;
          sel.erase = m == 'erase';
        }),
        brush: sel.brushScreen,
        onBrush: (v) => setState(() => sel.brushScreen = v),
        fillShapes: sel.fillShapes,
        onFillShapes: (v) => setState(() => sel.fillShapes = v),
        onClear: sel.strokes.isEmpty ? null : () => setState(sel.clear),
      ),
    );
  }

  Widget _refinePanel(BuildContext context, Artwork a) {
    final can = !_busy && !_playing && (_sel?.hasArea ?? false);
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _heading(context, 'Refine an area', 'Paint over a part, or just around it'),
        _brushBar(),
        const SizedBox(height: 6),
        Row(
          children: [
            Expanded(child: ActionCard(Icons.autorenew_rounded, 'Redraw', 'A fresh arrangement, same tone', onTap: can ? () => _applyArea('redraw') : null)),
            const SizedBox(width: 8),
            Expanded(child: ActionCard(Icons.format_color_fill_rounded, 'Fill in', 'Add motifs where some are missing', onTap: can ? () => _applyArea('fill') : null)),
            const SizedBox(width: 8),
            Expanded(child: ActionCard(Icons.layers_clear_rounded, 'Remove', 'Back to blank paper', onTap: can ? () => _applyArea('remove') : null)),
          ],
        ),
        const SizedBox(height: 6),
        Text('For brightness, density or size of an area: Tone › Selected area.',
            style: body(context, 11.5, color: Palette.of(context).muted)),
      ],
    );
  }

  Widget _captionPanel(BuildContext context, Artwork a) {
    final p = Palette.of(context);
    final can = !_busy && !_playing;
    final has = a.settings.hasCaption;
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _heading(context, 'Caption', 'A name or date written with the motifs'),
        TextField(
          controller: _capText,
          maxLength: 40,
          textCapitalization: TextCapitalization.characters,
          style: display(context, 22, weight: 600),
          decoration: InputDecoration(
            hintText: 'e.g. MAXWELL · 2026',
            hintStyle: display(context, 22, color: p.faint),
            counterText: '',
            filled: true,
            fillColor: p.raised,
            contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
            border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide(color: p.line)),
            enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide(color: p.line)),
          ),
          onChanged: (_) => setState(() {}),
        ),
        const SizedBox(height: 10),
        Row(
          children: [
            SizedBox(
              width: 150,
              child: Segmented<String>(
                items: const [('top', 'Top'), ('bottom', 'Bottom')],
                value: _capPos,
                dense: true,
                onChanged: (v) => setState(() => _capPos = v),
              ),
            ),
            const SizedBox(width: 10),
            Text('Size', style: body(context, 12.5, color: p.muted)),
            Expanded(
              child: Slider(value: _capSize, min: 0.03, max: 0.08, onChanged: (v) => setState(() => _capSize = v)),
            ),
          ],
        ),
        Row(
          children: [
            if (has)
              TextButton.icon(
                onPressed: !can ? null : () => _recompose(settings: a.settings.copyWith(clearCaption: true), what: 'Removing the caption'),
                icon: Icon(Icons.close_rounded, size: 18, color: p.muted),
                label: Text('Remove', style: body(context, 13, weight: 560, color: p.muted)),
              ),
            const Spacer(),
            PillButton(has ? 'Update caption' : 'Write caption', icon: Icons.edit_outlined, onTap: !can || _capText.text.trim().isEmpty
                ? null
                : () {
                    FocusScope.of(context).unfocus();
                    _recompose(
                      settings: a.settings.copyWith(caption: {'text': _capText.text.trim(), 'position': _capPos, 'size': _capSize}),
                      what: 'Writing the caption',
                    );
                  }),
          ],
        ),
      ],
    );
  }

  Widget _animatePanel(BuildContext context, Artwork a) {
    final p = Palette.of(context);
    final can = !_busy;
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Segmented<String>(
          items: const [('gather', 'Gather'), ('reveal', 'Reveal')],
          value: _animKind,
          dense: true,
          onChanged: (v) => setState(() => _animKind = v),
        ),
        const SizedBox(height: 10),
        if (_animKind == 'gather') ...[
          Text(
            a.family == 'butterflies'
                ? 'The butterflies fly in and settle into the portrait.'
                : a.family == 'pin_nails'
                ? 'The nails drop in from above and land in place.'
                : 'The crowd walks in from all sides and forms the portrait.',
            style: body(context, 12.5, color: p.muted),
          ),
          const SizedBox(height: 8),
          Row(
            children: [
              for (final (k, l) in const [('outside_in', 'Edges first'), ('center_out', 'Centre first'), ('random', 'Random')]) ...[
                ChipButton(l, selected: _order == k, onTap: () => setState(() => _order = k)),
                const SizedBox(width: 6),
              ],
            ],
          ),
          Row(
            children: [
              Text('Duration', style: body(context, 12.5, color: p.muted)),
              Expanded(
                child: Slider(value: _gatherS, min: 3, max: 12, divisions: 18, onChanged: (v) => setState(() => _gatherS = v)),
              ),
              Text('${_gatherS.toStringAsFixed(1)} s', style: body(context, 12.5, weight: 600)),
            ],
          ),
        ] else ...[
          Text('The camera opens close on the eyes, where single motifs are seen, and pulls back to the whole portrait.',
              style: body(context, 12.5, color: p.muted)),
          const SizedBox(height: 14),
        ],
        Row(
          children: [
            PillButton(_playing || _revealing ? 'Play again' : 'Play', icon: Icons.play_arrow_rounded, onTap: can ? _play : null),
            const SizedBox(width: 10),
            PillButton('Export video', icon: Icons.movie_outlined, primary: false, onTap: can && videoSupported && !_playing ? _exportVideo : null),
          ],
        ),
      ],
    );
  }

  Widget _framePanel(BuildContext context, Artwork a) {
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _heading(context, 'Frame'),
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            for (final e in mockFrames.entries)
              Swatch(e.value.$2, e.key[0].toUpperCase() + e.key.substring(1),
                  selected: _frame == e.key, onTap: () => setState(() => _frame = e.key)),
          ],
        ),
        const SizedBox(height: 10),
        _heading(context, 'Wall'),
        Row(
          mainAxisAlignment: MainAxisAlignment.spaceBetween,
          children: [
            for (final e in mockWalls.entries)
              Swatch(e.value, e.key[0].toUpperCase() + e.key.substring(1),
                  selected: _wall == e.key, onTap: () => setState(() => _wall = e.key)),
          ],
        ),
        const SizedBox(height: 10),
        Align(
          alignment: Alignment.centerRight,
          child: PillButton('Save mockup', icon: Icons.download_rounded, onTap: _busy ? null : _saveMockup),
        ),
      ],
    );
  }

  Widget _exportPanel(BuildContext context, Artwork a) {
    final p = Palette.of(context);
    final cm = _exportLong / 300 * 2.54;
    return Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _heading(context, 'Export', 'The scene is drawn again at this size, so motifs stay sharp'),
        Segmented<int>(
          items: const [(2048, 'Screen'), (4096, 'Print'), (6144, 'Large')],
          value: _exportLong,
          onChanged: (v) => setState(() => _exportLong = v),
        ),
        const SizedBox(height: 8),
        Text(
          '$_exportLong px on the long edge · prints up to ${cm.toStringAsFixed(0)} cm at 300 dpi'
          '${_exportLong > 4096 ? ' · slower, uses more memory' : ''}',
          style: body(context, 12.5, color: p.muted),
        ),
        const SizedBox(height: 12),
        Container(
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: p.raised,
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: p.line, width: 0.5),
          ),
          child: Row(
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('A crowd of ${_fmtLong(a.scene.n)} ${a.family == 'people' ? 'people' : a.family == 'butterflies' ? 'butterflies' : 'nails'}',
                        style: display(context, 19)),
                    Text(
                      '${familyTitle(a.family)} · variation ${a.settings.seed}'
                      '${a.settings.corrections.isNotEmpty ? ' · ${a.settings.corrections.length} area edits' : ''}',
                      style: body(context, 12, color: p.muted),
                    ),
                  ],
                ),
              ),
              PillButton('Share PNG', icon: Icons.ios_share_rounded, onTap: _busy ? null : () => _exportPng()),
            ],
          ),
        ),
      ],
    );
  }

  static String _fmt(int n) => n >= 1000 ? '${(n / 1000).toStringAsFixed(1)}k' : '$n';
  static String _fmtLong(int n) {
    final s = n.toString();
    final b = StringBuffer();
    for (var i = 0; i < s.length; i++) {
      if (i > 0 && (s.length - i) % 3 == 0) b.write(',');
      b.write(s[i]);
    }
    return b.toString();
  }
}

class _FloatingPill extends StatelessWidget {
  final IconData icon;
  final String label;
  const _FloatingPill({required this.icon, required this.label});
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 7),
      decoration: BoxDecoration(
        color: p.raised.withValues(alpha: 0.94),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: p.line, width: 0.5),
        boxShadow: [BoxShadow(color: Colors.black.withValues(alpha: 0.08), blurRadius: 10, offset: const Offset(0, 2))],
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(icon, size: 15, color: p.ink),
          const SizedBox(width: 6),
          Text(label, style: body(context, 12, weight: 580)),
        ],
      ),
    );
  }
}

/// The Reveal on screen: the still drawn through the moving camera window of [revealView].
class _RevealArtwork extends StatelessWidget {
  final Artwork art;
  final ValueNotifier<double> t;
  const _RevealArtwork(this.art, this.t);
  @override
  Widget build(BuildContext context) {
    final ex = art.scene.extentX, ey = art.scene.extentY;
    return AspectRatio(
      aspectRatio: ex / ey,
      child: RepaintBoundary(
        child: CustomPaint(painter: _RevealPainter(art, t, MediaQuery.devicePixelRatioOf(context))),
      ),
    );
  }
}

class _RevealPainter extends CustomPainter {
  final Artwork art;
  final ValueNotifier<double> t;
  final double dpr;
  _RevealPainter(this.art, this.t, this.dpr) : super(repaint: t);
  @override
  void paint(Canvas canvas, Size size) {
    final (l, tp, vw) = revealView(t.value, art.scene.extentX, art.scene.extentY, art.eyes);
    final s = size.width / vw;
    canvas.save();
    canvas.clipRect(Offset.zero & size);
    canvas.saveLayer(Offset.zero & size, Paint());
    canvas.scale(s);
    canvas.translate(-l, -tp);
    canvas.scale(1 / kRefLong);
    canvas.drawPicture(art.pictureFor(s / kRefLong * dpr));
    canvas.restore();
    canvas.restore();
  }

  @override
  bool shouldRepaint(_RevealPainter o) => o.art != art;
}
