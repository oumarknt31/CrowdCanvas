// Home: start a portrait (library, camera, samples) and the gallery of past works (filter by
// material, featured latest work, long-press for share / delete).
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' as ui;

import 'package:flutter/services.dart';
import 'package:image_picker/image_picker.dart';
import 'package:material_ui/material_ui.dart';
import 'package:path_provider/path_provider.dart';
import 'package:share_plus/share_plus.dart';

import '../app/store.dart';
import '../app/studio.dart';
import '../app/theme.dart';
import 'common.dart';
import 'create.dart';
import 'result.dart';

class HomeScreen extends StatefulWidget {
  const HomeScreen({super.key});
  @override
  State<HomeScreen> createState() => _HomeScreenState();
}

class _HomeScreenState extends State<HomeScreen> {
  List<SavedWork>? _works;
  String _filter = 'all';

  @override
  void initState() {
    super.initState();
    _reload();
  }

  Future<void> _reload() async {
    final w = await WorkStore.instance.list();
    if (mounted) setState(() => _works = w);
  }

  Future<void> _start(Uint8List bytes) async {
    await Navigator.of(context).push(fadeRoute(CreateScreen(photo: bytes)));
    _reload();
  }

  Future<void> _pick(String source) async {
    HapticFeedback.selectionClick();
    Uint8List? bytes;
    if (source.startsWith('sample')) {
      bytes = (await rootBundle.load('assets/samples/$source.jpg')).buffer.asUint8List();
    } else {
      try {
        final x = await ImagePicker().pickImage(
          source: source == 'camera' ? ImageSource.camera : ImageSource.gallery,
          maxWidth: 2048,
          maxHeight: 2048,
          imageQuality: 95,
          preferredCameraDevice: CameraDevice.front,
        );
        if (x != null) bytes = await x.readAsBytes();
      } catch (e) {
        if (mounted) toast(context, 'Could not open the ${source == 'camera' ? 'camera' : 'library'}');
      }
    }
    if (bytes != null && mounted) _start(bytes);
  }

  Future<void> _open(SavedWork w) async {
    await Navigator.of(context).push(fadeRoute(ResultScreen.saved(w)));
    _reload();
  }

  Future<void> _actions(SavedWork w) async {
    HapticFeedback.mediumImpact();
    final p = Palette.of(context);
    final choice = await showModalBottomSheet<String>(
      context: context,
      backgroundColor: p.surface,
      showDragHandle: true,
      shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(28))),
      builder: (ctx) => SafeArea(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Padding(
              padding: const EdgeInsets.fromLTRB(24, 0, 24, 8),
              child: Row(
                children: [
                  ClipRRect(
                    borderRadius: BorderRadius.circular(8),
                    child: Image.file(w.thumb, width: 54, height: 66, fit: BoxFit.cover),
                  ),
                  const SizedBox(width: 14),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('Portrait in ${familyTitle(w.family).toLowerCase()}', style: display(ctx, 22, italic: true)),
                        Text('${_count(w.figures)} motifs · ${_date(w.created)}', style: body(ctx, 12.5, color: p.muted)),
                      ],
                    ),
                  ),
                ],
              ),
            ),
            for (final (v, i, t) in const [
              ('open', Icons.open_in_full_rounded, 'Open in the studio'),
              ('share', Icons.ios_share_rounded, 'Share as a picture'),
              ('delete', Icons.delete_outline_rounded, 'Remove from the gallery'),
            ])
              ListTile(
                contentPadding: const EdgeInsets.symmetric(horizontal: 24),
                leading: Icon(i, color: v == 'delete' ? p.accent : p.ink),
                title: Text(t, style: body(ctx, 15, weight: 540, color: v == 'delete' ? p.accent : p.ink)),
                onTap: () => Navigator.pop(ctx, v),
              ),
            const SizedBox(height: 8),
          ],
        ),
      ),
    );
    if (!mounted || choice == null) return;
    if (choice == 'open') {
      _open(w);
    } else if (choice == 'share') {
      await _shareWork(w);
    } else if (choice == 'delete') {
      final ok = await showDialog<bool>(
        context: context,
        builder: (ctx) => AlertDialog(
          title: Text('Remove this portrait?', style: display(ctx, 24)),
          content: Text('It is deleted from this phone.', style: body(ctx, 14)),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Keep')),
            TextButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Remove')),
          ],
        ),
      );
      if (ok == true) {
        await WorkStore.instance.delete(w);
        _reload();
      }
    }
  }

  Future<void> _shareWork(SavedWork w) async {
    try {
      final scene = await WorkStore.instance.loadScene(w);
      final a = await Studio.instance.fromScene(w.family, scene, w.settings);
      final img = await a.drawer.renderImage(3000);
      final bd = await img.toByteData(format: ui.ImageByteFormat.png);
      img.dispose();
      final f = File('${(await getTemporaryDirectory()).path}/crowd_art_${w.id}.png');
      await f.writeAsBytes(bd!.buffer.asUint8List());
      if (!mounted) return;
      final box = context.findRenderObject() as RenderBox?;
      await SharePlus.instance.share(ShareParams(
        files: [XFile(f.path, mimeType: 'image/png')],
        sharePositionOrigin: box == null ? null : box.localToGlobal(Offset.zero) & box.size,
      ));
    } catch (e) {
      if (mounted) toast(context, 'Could not share: $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final all = _works ?? const <SavedWork>[];
    final works = _filter == 'all' ? all : all.where((w) => w.family == _filter).toList();
    final wide = MediaQuery.sizeOf(context).width > 600;
    final featured = all.isNotEmpty ? all.first : null;
    return Scaffold(
      body: CustomScrollView(
        slivers: [
          SliverSafeArea(
            bottom: false,
            sliver: SliverPadding(
              padding: const EdgeInsets.fromLTRB(22, 14, 22, 0),
              sliver: SliverToBoxAdapter(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        ClipRRect(
                          borderRadius: BorderRadius.circular(9),
                          child: Image.asset('assets/onboarding/logo.png', width: 34, height: 34),
                        ),
                        const SizedBox(width: 10),
                        Text('Crowd Art', style: display(context, 24, weight: 600)),
                        const SizedBox(width: 8),
                        Padding(
                          padding: const EdgeInsets.only(top: 4),
                          child: Text('OFFLINE STUDIO', style: label(context).copyWith(fontSize: 9.5)),
                        ),
                        const Spacer(),
                        if (all.isNotEmpty)
                          Container(
                            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                            decoration: BoxDecoration(
                              color: p.raised,
                              borderRadius: BorderRadius.circular(14),
                              border: Border.all(color: p.line, width: 0.5),
                            ),
                            child: Text('${all.length} work${all.length == 1 ? '' : 's'}',
                                style: body(context, 12, weight: 560, color: p.muted)),
                          ),
                      ],
                    ),
                    const SizedBox(height: 26),
                    Text('Portraits drawn\nby a crowd.', style: display(context, 42)),
                    const SizedBox(height: 10),
                    Text(
                      'Thousands of tiny people, an aerial crowd, butterflies or nail heads gather to draw a face. On this phone, offline.',
                      style: body(context, 14.5, color: p.muted),
                    ),
                    const SizedBox(height: 20),
                    Row(
                      children: [
                        Expanded(
                          child: _StartCard(
                            icon: Icons.photo_library_outlined,
                            title: 'Choose a photo',
                            sub: 'Front-facing works best',
                            primary: true,
                            onTap: () => _pick('gallery'),
                          ),
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: _StartCard(
                            icon: Icons.photo_camera_outlined,
                            title: 'Take a photo',
                            sub: 'Even light, look ahead',
                            onTap: () => _pick('camera'),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 14),
                    Row(
                      children: [
                        Text('OR TRY A SAMPLE', style: label(context)),
                        const SizedBox(width: 12),
                        for (final s in ['sample_1', 'sample_2'])
                          Padding(
                            padding: const EdgeInsets.only(right: 10),
                            child: GestureDetector(
                              onTap: () => _pick(s),
                              child: Container(
                                decoration: BoxDecoration(
                                  shape: BoxShape.circle,
                                  border: Border.all(color: p.line, width: 2),
                                ),
                                child: ClipOval(child: Image.asset('assets/samples/$s.jpg', width: 44, height: 44, fit: BoxFit.cover)),
                              ),
                            ),
                          ),
                      ],
                    ),
                    if (featured != null) ...[
                      const SizedBox(height: 30),
                      Text('LATEST', style: label(context)),
                      const SizedBox(height: 10),
                      GestureDetector(
                        onTap: () => _open(featured),
                        onLongPress: () => _actions(featured),
                        child: Container(
                          padding: const EdgeInsets.all(12),
                          decoration: BoxDecoration(
                            color: p.surface,
                            borderRadius: BorderRadius.circular(20),
                            border: Border.all(color: p.line, width: 0.5),
                          ),
                          child: Row(
                            children: [
                              SizedBox(
                                width: 112,
                                child: AspectRatio(
                                  aspectRatio: 0.8,
                                  child: PrintFrame(child: Image.file(featured.thumb, fit: BoxFit.cover, gaplessPlayback: true)),
                                ),
                              ),
                              const SizedBox(width: 16),
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text('Portrait in ${familyTitle(featured.family).toLowerCase()}',
                                        style: display(context, 22, italic: true)),
                                    const SizedBox(height: 4),
                                    Text('${_count(featured.figures)} motifs', style: body(context, 13, weight: 560)),
                                    Text(_date(featured.created), style: body(context, 12.5, color: p.muted)),
                                    if (featured.settings.corrections.isNotEmpty || featured.settings.hasCaption)
                                      Text(
                                        [
                                          if (featured.settings.corrections.isNotEmpty)
                                            '${featured.settings.corrections.length} area edits',
                                          if (featured.settings.hasCaption) 'captioned',
                                        ].join(' · '),
                                        style: body(context, 12.5, color: p.muted),
                                      ),
                                    const SizedBox(height: 10),
                                    Row(
                                      children: [
                                        Text('Open in the studio', style: body(context, 13, weight: 620, color: p.accent)),
                                        const SizedBox(width: 4),
                                        Icon(Icons.arrow_forward_rounded, size: 16, color: p.accent),
                                      ],
                                    ),
                                  ],
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ],
                    const SizedBox(height: 30),
                    Row(
                      children: [
                        Text('Your gallery', style: display(context, 26)),
                        const Spacer(),
                        if (all.isNotEmpty) Text('Hold a work for more', style: body(context, 11.5, color: p.faint)),
                      ],
                    ),
                    const SizedBox(height: 10),
                    if (all.isNotEmpty)
                      SingleChildScrollView(
                        scrollDirection: Axis.horizontal,
                        child: Row(
                          children: [
                            for (final f in ['all', ...families])
                              Padding(
                                padding: const EdgeInsets.only(right: 8),
                                child: _FilterChip(
                                  f == 'all' ? 'All' : familyTitle(f),
                                  count: f == 'all' ? all.length : all.where((w) => w.family == f).length,
                                  selected: _filter == f,
                                  onTap: () => setState(() => _filter = f),
                                ),
                              ),
                          ],
                        ),
                      ),
                    const SizedBox(height: 16),
                  ],
                ),
              ),
            ),
          ),
          if (_works != null && all.isEmpty)
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(22, 0, 22, 40),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.end,
                  children: [
                    for (final f in families) ...[
                      Expanded(
                        child: AspectRatio(
                          aspectRatio: 0.8,
                          child: PrintFrame(child: Image.asset('assets/onboarding/$f.jpg', fit: BoxFit.cover)),
                        ),
                      ),
                      if (f != families.last) const SizedBox(width: 10),
                    ],
                  ],
                ),
              ),
            ),
          if (_works != null && all.isEmpty)
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(22, 0, 22, 40),
                child: Text('Nothing here yet. Your portraits will hang here; the four materials look like this.',
                    style: body(context, 13, color: p.muted)),
              ),
            ),
          SliverPadding(
            padding: const EdgeInsets.fromLTRB(22, 0, 22, 40),
            sliver: SliverGrid(
              gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
                crossAxisCount: wide ? 4 : 2,
                mainAxisSpacing: 20,
                crossAxisSpacing: 16,
                childAspectRatio: 0.62,
              ),
              delegate: SliverChildBuilderDelegate(
                (ctx, i) => _WorkTile(works[i], onOpen: () => _open(works[i]), onMore: () => _actions(works[i])),
                childCount: works.length,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

String _count(int n) {
  final s = n.toString();
  final b = StringBuffer();
  for (var i = 0; i < s.length; i++) {
    if (i > 0 && (s.length - i) % 3 == 0) b.write(',');
    b.write(s[i]);
  }
  return b.toString();
}

String _date(DateTime d) {
  const m = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return '${d.day} ${m[d.month - 1]} ${d.year}';
}

class _StartCard extends StatelessWidget {
  final IconData icon;
  final String title, sub;
  final bool primary;
  final VoidCallback onTap;
  const _StartCard({required this.icon, required this.title, required this.sub, required this.onTap, this.primary = false});
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final bg = primary ? p.ink : p.raised;
    final fg = primary ? p.bg : p.ink;
    return Material(
      color: bg,
      borderRadius: BorderRadius.circular(18),
      child: InkWell(
        borderRadius: BorderRadius.circular(18),
        onTap: onTap,
        child: Container(
          padding: const EdgeInsets.fromLTRB(14, 14, 12, 14),
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(18),
            border: primary ? null : Border.all(color: p.line, width: 0.5),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Icon(icon, size: 22, color: fg),
              const SizedBox(height: 14),
              Text(title, style: body(context, 15, weight: 620, color: fg)),
              Text(sub, maxLines: 1, overflow: TextOverflow.ellipsis,
                  style: body(context, 11.5, color: primary ? p.bg.withValues(alpha: 0.7) : p.muted)),
            ],
          ),
        ),
      ),
    );
  }
}

class _FilterChip extends StatelessWidget {
  final String text;
  final int count;
  final bool selected;
  final VoidCallback onTap;
  const _FilterChip(this.text, {required this.count, required this.selected, required this.onTap});
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return GestureDetector(
      onTap: () {
        HapticFeedback.selectionClick();
        onTap();
      },
      child: AnimatedContainer(
        duration: const Duration(milliseconds: 200),
        padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 7),
        decoration: BoxDecoration(
          color: selected ? p.ink : p.raised,
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: selected ? p.ink : p.line, width: 0.5),
        ),
        child: Text('$text  $count', style: body(context, 12.5, weight: 580, color: selected ? p.bg : p.ink)),
      ),
    );
  }
}

class _WorkTile extends StatelessWidget {
  final SavedWork w;
  final VoidCallback onOpen, onMore;
  const _WorkTile(this.w, {required this.onOpen, required this.onMore});
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return GestureDetector(
      onTap: onOpen,
      onLongPress: onMore,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          AspectRatio(
            aspectRatio: 0.8,
            child: PrintFrame(child: Image.file(w.thumb, fit: BoxFit.cover, gaplessPlayback: true)),
          ),
          const SizedBox(height: 10),
          Row(
            children: [
              Expanded(child: Text(familyTitle(w.family), style: display(context, 18))),
              GestureDetector(
                onTap: onMore,
                child: Icon(Icons.more_horiz_rounded, size: 20, color: p.muted),
              ),
            ],
          ),
          Text('${_count(w.figures)} motifs · ${_date(w.created)}',
              maxLines: 1, overflow: TextOverflow.ellipsis, style: body(context, 11.5, color: p.muted)),
        ],
      ),
    );
  }
}
