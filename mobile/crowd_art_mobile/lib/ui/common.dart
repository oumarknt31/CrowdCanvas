import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';

import '../app/theme.dart';

PageRoute<T> fadeRoute<T>(Widget page) => PageRouteBuilder<T>(
  transitionDuration: const Duration(milliseconds: 520),
  reverseTransitionDuration: const Duration(milliseconds: 360),
  pageBuilder: (_, __, ___) => page,
  transitionsBuilder: (_, a, __, child) => FadeTransition(
    opacity: CurvedAnimation(parent: a, curve: Curves.easeOutCubic),
    child: SlideTransition(
      position: Tween(
        begin: const Offset(0, 0.02),
        end: Offset.zero,
      ).animate(CurvedAnimation(parent: a, curve: Curves.easeOutCubic)),
      child: child,
    ),
  ),
);

/// Primary pill button (ink on paper / paper on ink).
class PillButton extends StatelessWidget {
  final String text;
  final IconData? icon;
  final VoidCallback? onTap;
  final bool primary;
  const PillButton(this.text, {super.key, this.icon, this.onTap, this.primary = true});
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final bg = primary ? p.ink : Colors.transparent;
    final fg = primary ? p.bg : p.ink;
    return Semantics(
      button: true,
      label: text,
      excludeSemantics: true,
      enabled: onTap != null,
      child: AnimatedOpacity(
        duration: const Duration(milliseconds: 250),
        opacity: onTap == null ? 0.38 : 1,
        child: Material(
          color: bg,
          shape: StadiumBorder(side: primary ? BorderSide.none : BorderSide(color: p.line, width: 1)),
          child: InkWell(
            customBorder: const StadiumBorder(),
            onTap: onTap == null
                ? null
                : () {
                    HapticFeedback.selectionClick();
                    onTap!();
                  },
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 22, vertical: 14),
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  if (icon != null) ...[Icon(icon, size: 18, color: fg), const SizedBox(width: 10)],
                  Text(text, style: body(context, 15, weight: 560, color: fg)),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

/// Round icon action with a small caption (bottom toolbars).
class ToolAction extends StatelessWidget {
  final IconData icon;
  final String label;
  final VoidCallback? onTap;
  final bool active;
  const ToolAction(this.icon, this.label, {super.key, this.onTap, this.active = false});
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    return Semantics(
      button: true,
      label: label,
      excludeSemantics: true,
      child: InkResponse(
        radius: 34,
        onTap: onTap == null
            ? null
            : () {
                HapticFeedback.lightImpact();
                onTap!();
              },
        child: Opacity(
          opacity: onTap == null ? 0.35 : 1,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              AnimatedContainer(
                duration: const Duration(milliseconds: 220),
                width: 46,
                height: 46,
                decoration: BoxDecoration(
                  shape: BoxShape.circle,
                  color: active ? p.ink : p.raised,
                  border: Border.all(color: p.line),
                ),
                child: Icon(icon, size: 20, color: active ? p.bg : p.ink),
              ),
              const SizedBox(height: 6),
              Text(label, style: body(context, 11, weight: 500, color: p.muted)),
            ],
          ),
        ),
      ),
    );
  }
}

/// A framed artwork: soft shadow, hairline border, like a print on a gallery wall.
class PrintFrame extends StatelessWidget {
  final Widget child;
  final double radius;
  const PrintFrame({super.key, required this.child, this.radius = 4});
  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final dark = Theme.of(context).brightness == Brightness.dark;
    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(radius),
        boxShadow: [
          BoxShadow(
            color: Colors.black.withValues(alpha: dark ? 0.5 : 0.10),
            blurRadius: 30,
            offset: const Offset(0, 14),
          ),
          BoxShadow(
            color: Colors.black.withValues(alpha: dark ? 0.3 : 0.06),
            blurRadius: 4,
            offset: const Offset(0, 1),
          ),
        ],
      ),
      child: ClipRRect(
        borderRadius: BorderRadius.circular(radius),
        child: DecoratedBox(
          position: DecorationPosition.foreground,
          decoration: BoxDecoration(
            border: Border.all(color: p.line, width: 0.5),
            borderRadius: BorderRadius.circular(radius),
          ),
          child: child,
        ),
      ),
    );
  }
}

void toast(BuildContext context, String msg) {
  final p = Palette.of(context);
  ScaffoldMessenger.of(context).showSnackBar(
    SnackBar(
      content: Text(msg, style: body(context, 14, color: p.bg)),
      backgroundColor: p.ink,
      behavior: SnackBarBehavior.floating,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
      margin: const EdgeInsets.fromLTRB(20, 0, 20, 24),
      duration: const Duration(milliseconds: 2200),
    ),
  );
}
