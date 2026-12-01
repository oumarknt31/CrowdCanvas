// Photo chosen -> on-device analysis -> style picker with live thumbnails of this very portrait
// in each material -> result (which opens with the crowd gathering).
import 'dart:async';
import 'dart:typed_data';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../app/studio.dart';
import '../app/theme.dart';
import '../engine/target.dart';
import 'art_view.dart';
import 'common.dart';
import 'result.dart';

class CreateScreen extends StatefulWidget {
  final Uint8List photo;
  const CreateScreen({super.key, required this.photo});
  @override
  State<CreateScreen> createState() => _CreateScreenState();
}

class _CreateScreenState extends State<CreateScreen> with TickerProviderStateMixin {
  PhotoSession? _session;
  final Map<String, Artwork> _arts = {};
  String? _error;
  int _caption = 0;
  Timer? _captionTimer;
  late final AnimationController _breath = AnimationController(
    vsync: this,
    duration: const Duration(milliseconds: 1800),
  )..repeat(reverse: true);
  final _pc = PageController(viewportFraction: 0.78);
  int _sel = 0;
  bool _alive = true;

  static const _captions = [
    'Finding the eyes',
    'Reading light and shadow',
    'Calling the crowd',
    'Placing every figure',
  ];

  @override
  void initState() {
    super.initState();
    _captionTimer = Timer.periodic(const Duration(milliseconds: 1500), (_) {
      if (mounted) setState(() => _caption = (_caption + 1) % _captions.length);
    });
    _run();
  }

  Future<void> _run() async {
    try {
      final s = await Studio.instance.openPhoto(widget.photo);
      if (!mounted) return;
      setState(() => _session = s);
      for (final f in families) {
        final a = await Studio.instance.compose(f, const UserSettings());
        if (!_alive) return;
        debugPrint('compose $f: ${a.scene.n} figures ${a.timings}');
        setState(() => _arts[f] = a);
        if (f == families.first) HapticFeedback.lightImpact();
      }
    } catch (e, st) {
      debugPrint('$e\n$st');
      if (mounted) setState(() => _error = '$e');
    }
  }

  @override
  void dispose() {
    _alive = false;
    _captionTimer?.cancel();
    _breath.dispose();
    _pc.dispose();
    super.dispose();
  }

  void _open(String f) {
    final a = _arts[f];
    if (a == null) return;
    HapticFeedback.mediumImpact();
    Navigator.of(context).pushReplacement(fadeRoute(ResultScreen.fresh(a, widget.photo, Map.of(_arts))));
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final ready = _arts.isNotEmpty;
    return Scaffold(
      body: SafeArea(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(8, 4, 20, 0),
              child: Row(
                children: [
                  IconButton(
                    onPressed: () => Navigator.pop(context),
                    icon: Icon(Icons.arrow_back_ios_new_rounded, size: 20, color: p.ink),
                    tooltip: 'Back',
                  ),
                  const Spacer(),
                  ClipOval(child: Image.memory(widget.photo, width: 34, height: 34, fit: BoxFit.cover)),
                ],
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(24, 10, 24, 0),
              child: AnimatedSwitcher(
                duration: const Duration(milliseconds: 500),
                child: ready
                    ? Column(
                        key: const ValueKey('r'),
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text('CHOOSE A MATERIAL', style: label(context)),
                          const SizedBox(height: 8),
                          Text('How should we\ndraw you?', style: display(context, 38)),
                          if (_session?.face == null) ...[
                            const SizedBox(height: 8),
                            Text(
                              'No face found, so the whole photo is drawn.',
                              style: body(context, 13, color: p.muted),
                            ),
                          ],
                        ],
                      )
                    : Column(
                        key: const ValueKey('a'),
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text('ON-DEVICE ANALYSIS', style: label(context)),
                          const SizedBox(height: 8),
                          AnimatedSwitcher(
                            duration: const Duration(milliseconds: 400),
                            child: Text(
                              '${_captions[_caption]}…',
                              key: ValueKey(_caption),
                              style: display(context, 38, italic: true),
                            ),
                          ),
                        ],
                      ),
              ),
            ),
            const SizedBox(height: 22),
            Expanded(
              child: _error != null
                  ? Center(
                      child: Padding(
                        padding: const EdgeInsets.all(32),
                        child: Text(
                          'Something went wrong while drawing.\n$_error',
                          textAlign: TextAlign.center,
                          style: body(context, 14, color: p.muted),
                        ),
                      ),
                    )
                  : PageView.builder(
                      controller: _pc,
                      itemCount: families.length,
                      onPageChanged: (i) {
                        HapticFeedback.selectionClick();
                        setState(() => _sel = i);
                      },
                      itemBuilder: (ctx, i) {
                        final f = families[i];
                        final a = _arts[f];
                        return AnimatedPadding(
                          duration: const Duration(milliseconds: 300),
                          curve: Curves.easeOutCubic,
                          padding: EdgeInsets.symmetric(horizontal: 8, vertical: _sel == i ? 0 : 18),
                          child: GestureDetector(
                            onTap: () => _open(f),
                            child: Column(
                              children: [
                                Expanded(
                                  child: Center(
                                    child: AspectRatio(
                                      aspectRatio: 0.8,
                                      child: PrintFrame(
                                        child: AnimatedSwitcher(
                                          duration: const Duration(milliseconds: 700),
                                          child: a != null
                                              ? ColoredBox(
                                                  key: ValueKey(f),
                                                  // a square canvas (aerial crowd) sits on its own paper in the 4:5 card
                                                  color: () {
                                                    final pp = a.drawer.kit.style.paperSrgb8;
                                                    return Color.fromARGB(255, pp[0].round(), pp[1].round(), pp[2].round());
                                                  }(),
                                                  child: Center(child: StillArtwork(a)),
                                                )
                                              : _Waiting(breath: _breath, photo: widget.photo),
                                        ),
                                      ),
                                    ),
                                  ),
                                ),
                                const SizedBox(height: 14),
                                Text(familyTitle(f), style: display(context, 26)),
                                Text(
                                  a != null ? '${_fmt(a.scene.n)} motifs · ${familyLine(f)}' : familyLine(f),
                                  style: body(context, 13, color: p.muted),
                                ),
                              ],
                            ),
                          ),
                        );
                      },
                    ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(24, 18, 24, 18),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      ready ? 'Swipe to compare, tap to open.' : 'Everything happens on this phone.',
                      style: body(context, 13, color: p.muted),
                    ),
                  ),
                  PillButton(
                    'Gather the crowd',
                    icon: Icons.arrow_forward_rounded,
                    onTap: _arts[families[_sel]] == null ? null : () => _open(families[_sel]),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  static String _fmt(int n) => n >= 1000 ? '${(n / 1000).toStringAsFixed(1)}k' : '$n';
}

class _Waiting extends StatelessWidget {
  final Animation<double> breath;
  final Uint8List photo;
  const _Waiting({required this.breath, required this.photo});
  @override
  Widget build(BuildContext context) {
    // paper with a faint breathing pulse; the photo itself is never part of the artwork
    return AnimatedBuilder(
      animation: breath,
      builder: (ctx, _) => Container(
        color: Color.lerp(const Color(0xFFEFE7DD), const Color(0xFFE6DCCF), breath.value),
        child: Center(
          child: SizedBox(
            width: 28,
            height: 28,
            child: CircularProgressIndicator(strokeWidth: 1.4, color: Palette.light.muted),
          ),
        ),
      ),
    );
  }
}
