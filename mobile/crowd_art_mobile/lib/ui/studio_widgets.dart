// Controls of the studio screen: tool tab bar, segmented switch, parameter chips with one large
// slider, swatches, the brush bar of the area tools, and small buttons.
import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../app/theme.dart';

class ToolTab {
  final String id, label;
  final IconData icon;
  const ToolTab(this.id, this.label, this.icon);
}

class ToolTabBar extends StatelessWidget {
  final List<ToolTab> tabs;
  final String current;
  final void Function(String) onPick;
  final bool enabled;
  const ToolTabBar({super.key, required this.tabs, required this.current, required this.onPick, this.enabled = true});
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Container(
      decoration: BoxDecoration(
        color: p.surface,
        border: Border(top: BorderSide(color: p.line, width: 0.5)),
      ),
      padding: const EdgeInsets.fromLTRB(6, 6, 6, 4),
      child: Row(
        children: [
          for (final t in tabs)
            Expanded(
              child: Semantics(
                button: true,
                selected: t.id == current,
                label: t.label,
                excludeSemantics: true,
                child: InkResponse(
                  radius: 30,
                  onTap: !enabled
                      ? null
                      : () {
                          HapticFeedback.selectionClick();
                          onPick(t.id);
                        },
                  child: Opacity(
                    opacity: enabled ? 1 : 0.4,
                    child: Padding(
                      padding: const EdgeInsets.symmetric(vertical: 6),
                      child: Column(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          AnimatedContainer(
                            duration: const Duration(milliseconds: 220),
                            curve: Curves.easeOutCubic,
                            width: 44,
                            height: 30,
                            decoration: BoxDecoration(
                              color: t.id == current ? p.ink : Colors.transparent,
                              borderRadius: BorderRadius.circular(15),
                            ),
                            child: Icon(t.icon, size: 19, color: t.id == current ? p.bg : p.muted),
                          ),
                          const SizedBox(height: 4),
                          Text(
                            t.label,
                            maxLines: 1,
                            overflow: TextOverflow.fade,
                            softWrap: false,
                            style: body(context, 10.5,
                                weight: t.id == current ? 650 : 500, color: t.id == current ? p.ink : p.muted),
                          ),
                        ],
                      ),
                    ),
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

/// Two to four mutually exclusive options in a rounded track.
class Segmented<T> extends StatelessWidget {
  final List<(T, String)> items;
  final T value;
  final void Function(T)? onChanged;
  final bool dense;
  const Segmented({super.key, required this.items, required this.value, this.onChanged, this.dense = false});
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Container(
      padding: const EdgeInsets.all(3),
      decoration: BoxDecoration(
        color: p.bg,
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: p.line, width: 0.5),
      ),
      child: Row(
        children: [
          for (final (v, label) in items)
            Expanded(
              child: GestureDetector(
                behavior: HitTestBehavior.opaque,
                onTap: onChanged == null || v == value
                    ? null
                    : () {
                        HapticFeedback.selectionClick();
                        onChanged!(v);
                      },
                child: AnimatedContainer(
                  duration: const Duration(milliseconds: 200),
                  curve: Curves.easeOutCubic,
                  padding: EdgeInsets.symmetric(vertical: dense ? 7 : 9),
                  decoration: BoxDecoration(
                    color: v == value ? p.raised : Colors.transparent,
                    borderRadius: BorderRadius.circular(11),
                    boxShadow: v == value
                        ? [BoxShadow(color: Colors.black.withValues(alpha: 0.08), blurRadius: 6, offset: const Offset(0, 1))]
                        : null,
                  ),
                  alignment: Alignment.center,
                  child: Text(
                    label,
                    maxLines: 1,
                    style: body(context, 13, weight: v == value ? 620 : 500, color: v == value ? p.ink : p.muted),
                  ),
                ),
              ),
            ),
        ],
      ),
    );
  }
}

class ParamSpec {
  final String key, label;
  final IconData icon;
  final double lo, hi;
  final String hint;
  const ParamSpec(this.key, this.label, this.icon, this.lo, this.hi, this.hint);
}

const toneParams = [
  ParamSpec('gamma', 'Brightness', Icons.wb_sunny_outlined, 0.3, 3.0, 'Above 1 brightens, below 1 darkens'),
  ParamSpec('contrast', 'Contrast', Icons.contrast_rounded, 0.5, 2.0, 'How strongly light and dark are separated'),
  ParamSpec('density', 'Density', Icons.grain_rounded, 0.4, 1.8, 'More motifs and richer darks, or more paper'),
  ParamSpec('size', 'Motif size', Icons.zoom_out_map_rounded, 0.6, 1.6, 'Smaller motifs draw finer detail'),
  ParamSpec('sharpness', 'Sharpness', Icons.details_rounded, 0.0, 2.0, 'Crisper lines and finer motifs, or softer'),
];

/// A row of parameter chips (value under each) and one large slider for the chosen parameter.
class ParamEditor extends StatelessWidget {
  final List<ParamSpec> specs;
  final Map<String, double> values;
  final String current;
  final void Function(String) onPick;
  final void Function(String, double) onChanged;
  const ParamEditor({
    super.key,
    required this.specs,
    required this.values,
    required this.current,
    required this.onPick,
    required this.onChanged,
  });
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final spec = specs.firstWhere((s) => s.key == current);
    final v = values[spec.key] ?? 1.0;
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        SizedBox(
          height: 64,
          child: Row(
            children: [
              for (final s in specs)
                Expanded(
                  child: GestureDetector(
                    behavior: HitTestBehavior.opaque,
                    onTap: () {
                      HapticFeedback.selectionClick();
                      onPick(s.key);
                    },
                    child: Column(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        Stack(
                          clipBehavior: Clip.none,
                          children: [
                            AnimatedContainer(
                              duration: const Duration(milliseconds: 200),
                              width: 38,
                              height: 38,
                              decoration: BoxDecoration(
                                shape: BoxShape.circle,
                                color: s.key == current ? p.ink : p.raised,
                                border: Border.all(color: s.key == current ? p.ink : p.line),
                              ),
                              child: Icon(s.icon, size: 18, color: s.key == current ? p.bg : p.ink),
                            ),
                            if (((values[s.key] ?? 1.0) - 1.0).abs() > 0.005)
                              Positioned(
                                right: -1,
                                top: -1,
                                child: Container(
                                  width: 9,
                                  height: 9,
                                  decoration: BoxDecoration(
                                    color: p.accent,
                                    shape: BoxShape.circle,
                                    border: Border.all(color: p.surface, width: 1.5),
                                  ),
                                ),
                              ),
                          ],
                        ),
                        const SizedBox(height: 5),
                        Text(
                          s.label,
                          maxLines: 1,
                          overflow: TextOverflow.fade,
                          softWrap: false,
                          style: body(context, 10.5, weight: s.key == current ? 640 : 500,
                              color: s.key == current ? p.ink : p.muted),
                        ),
                      ],
                    ),
                  ),
                ),
            ],
          ),
        ),
        const SizedBox(height: 4),
        Row(
          children: [
            Text(spec.label, style: body(context, 14, weight: 600)),
            const SizedBox(width: 8),
            Expanded(
              child: Text(spec.hint, maxLines: 1, overflow: TextOverflow.ellipsis, style: body(context, 12, color: p.muted)),
            ),
            GestureDetector(
              onTap: () => onChanged(spec.key, 1.0),
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 3),
                decoration: BoxDecoration(
                  color: (v - 1).abs() > 0.005 ? p.accent.withValues(alpha: 0.12) : p.raised,
                  borderRadius: BorderRadius.circular(9),
                ),
                child: Text(v.toStringAsFixed(2),
                    style: body(context, 12.5, weight: 650, color: (v - 1).abs() > 0.005 ? p.accent : p.muted)),
              ),
            ),
          ],
        ),
        SliderTheme(
          data: SliderTheme.of(context).copyWith(trackHeight: 3, thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 9)),
          child: Slider(
            value: v.clamp(spec.lo, spec.hi),
            min: spec.lo,
            max: spec.hi,
            onChanged: (x) {
              // a gentle detent at 1.00
              if ((x - 1.0).abs() < 0.025 * (spec.hi - spec.lo)) x = 1.0;
              if ((x * 20).round() != (v * 20).round()) HapticFeedback.selectionClick();
              onChanged(spec.key, (x * 100).roundToDouble() / 100);
            },
          ),
        ),
      ],
    );
  }
}

/// Small rounded toggle / action button used in tool rows.
class ChipButton extends StatelessWidget {
  final String label;
  final IconData? icon;
  final bool selected;
  final VoidCallback? onTap;
  final bool accent;
  const ChipButton(this.label, {super.key, this.icon, this.selected = false, this.onTap, this.accent = false});
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final bg = accent ? p.ink : (selected ? p.ink : p.raised);
    final fg = accent ? p.bg : (selected ? p.bg : p.ink);
    return Opacity(
      opacity: onTap == null ? 0.4 : 1,
      child: Material(
        color: bg,
        shape: StadiumBorder(side: BorderSide(color: selected || accent ? bg : p.line)),
        child: InkWell(
          customBorder: const StadiumBorder(),
          onTap: onTap == null
              ? null
              : () {
                  HapticFeedback.selectionClick();
                  onTap!();
                },
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 8),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (icon != null) ...[Icon(icon, size: 16, color: fg), const SizedBox(width: 6)],
                Text(label, style: body(context, 13, weight: 580, color: fg)),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

/// Paint / erase / move, brush size, fill closed shapes, clear.
class BrushBar extends StatelessWidget {
  final String mode; // paint | erase | move
  final void Function(String) onMode;
  final double brush;
  final void Function(double) onBrush;
  final bool fillShapes;
  final void Function(bool) onFillShapes;
  final VoidCallback? onClear;
  const BrushBar({
    super.key,
    required this.mode,
    required this.onMode,
    required this.brush,
    required this.onBrush,
    required this.fillShapes,
    required this.onFillShapes,
    this.onClear,
  });
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    Widget mb(String m, IconData i, String tip) => Tooltip(
      message: tip,
      child: GestureDetector(
        onTap: () {
          HapticFeedback.selectionClick();
          onMode(m);
        },
        child: AnimatedContainer(
          duration: const Duration(milliseconds: 180),
          width: 38,
          height: 34,
          decoration: BoxDecoration(
            color: mode == m ? p.ink : Colors.transparent,
            borderRadius: BorderRadius.circular(10),
          ),
          child: Icon(i, size: 18, color: mode == m ? p.bg : p.ink),
        ),
      ),
    );
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Row(
          children: [
            Container(
              padding: const EdgeInsets.all(2),
              decoration: BoxDecoration(
                color: p.raised,
                borderRadius: BorderRadius.circular(12),
                border: Border.all(color: p.line, width: 0.5),
              ),
              child: Row(
                children: [
                  mb('paint', Icons.brush_rounded, 'Paint the area'),
                  mb('erase', Icons.auto_fix_normal_rounded, 'Erase part of the area'),
                  mb('move', Icons.pan_tool_alt_outlined, 'Move and zoom the picture'),
                ],
              ),
            ),
            const SizedBox(width: 6),
            Icon(Icons.circle, size: 7, color: p.muted),
            Expanded(
              child: SliderTheme(
                data: SliderTheme.of(context).copyWith(trackHeight: 2, thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 7)),
                child: Slider(value: brush, min: 6, max: 70, onChanged: onBrush),
              ),
            ),
            Icon(Icons.circle, size: 15, color: p.muted),
            const SizedBox(width: 4),
            IconButton(
              tooltip: 'Clear the selection',
              visualDensity: VisualDensity.compact,
              onPressed: onClear,
              icon: Icon(Icons.layers_clear_outlined, size: 20, color: onClear == null ? p.faint : p.ink),
            ),
          ],
        ),
        GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: () => onFillShapes(!fillShapes),
          child: Padding(
            padding: const EdgeInsets.only(top: 2, bottom: 2),
            child: Row(
              children: [
                SizedBox(
                  height: 24,
                  width: 40,
                  child: FittedBox(child: Switch(value: fillShapes, onChanged: onFillShapes)),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    'Fill closed shapes · paint around a part to select all of it',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: body(context, 12, color: p.muted),
                  ),
                ),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

/// A colour swatch (frame / wall).
class Swatch extends StatelessWidget {
  final Color color;
  final String label;
  final bool selected;
  final VoidCallback onTap;
  final Color? ring;
  const Swatch(this.color, this.label, {super.key, required this.selected, required this.onTap, this.ring});
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return GestureDetector(
      onTap: () {
        HapticFeedback.selectionClick();
        onTap();
      },
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          AnimatedContainer(
            duration: const Duration(milliseconds: 180),
            width: 40,
            height: 40,
            padding: const EdgeInsets.all(3),
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              border: Border.all(color: selected ? p.ink : Colors.transparent, width: 2),
            ),
            child: Container(
              decoration: BoxDecoration(
                shape: BoxShape.circle,
                color: color,
                border: Border.all(color: ring ?? p.line),
              ),
            ),
          ),
          const SizedBox(height: 3),
          Text(label, style: body(context, 11, weight: selected ? 640 : 500, color: selected ? p.ink : p.muted)),
        ],
      ),
    );
  }
}

/// A large tappable action card (Refine: Redraw / Fill in / Remove).
class ActionCard extends StatelessWidget {
  final IconData icon;
  final String title, subtitle;
  final VoidCallback? onTap;
  const ActionCard(this.icon, this.title, this.subtitle, {super.key, this.onTap});
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Opacity(
      opacity: onTap == null ? 0.45 : 1,
      child: Material(
        color: p.raised,
        borderRadius: BorderRadius.circular(16),
        child: InkWell(
          borderRadius: BorderRadius.circular(16),
          onTap: onTap == null
              ? null
              : () {
                  HapticFeedback.lightImpact();
                  onTap!();
                },
          child: Container(
            padding: const EdgeInsets.fromLTRB(12, 12, 10, 12),
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(16),
              border: Border.all(color: p.line, width: 0.5),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(icon, size: 20, color: p.ink),
                const SizedBox(height: 8),
                Text(title, style: body(context, 14, weight: 620)),
                const SizedBox(height: 2),
                Text(subtitle, maxLines: 2, style: body(context, 11.5, color: p.muted).copyWith(height: 1.25)),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
