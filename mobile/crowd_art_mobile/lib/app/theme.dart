import 'dart:ui' show FontVariation;

import 'package:material_ui/material_ui.dart';

/// Gallery palette: warm paper, ink, one vermilion accent (the red tie of the style).
class Palette {
  final Color bg, surface, raised, ink, muted, faint, accent, onAccent, line;
  const Palette(
    this.bg,
    this.surface,
    this.raised,
    this.ink,
    this.muted,
    this.faint,
    this.accent,
    this.onAccent,
    this.line,
  );
  static const light = Palette(
    Color(0xFFF4EEE5),
    Color(0xFFFBF8F3),
    Color(0xFFFFFFFF),
    Color(0xFF1F1B17),
    Color(0xFF6F665C),
    Color(0xFFB5ABA0),
    Color(0xFFB0412E),
    Color(0xFFFFF8F2),
    Color(0x1F1F1B17),
  );
  static const dark = Palette(
    Color(0xFF12100E),
    Color(0xFF1C1916),
    Color(0xFF26221E),
    Color(0xFFF1E9DE),
    Color(0xFFADA397),
    Color(0xFF6A6158),
    Color(0xFFE2664E),
    Color(0xFF1A0F0B),
    Color(0x26F1E9DE),
  );
  static Palette of(BuildContext c) => Theme.of(c).brightness == Brightness.dark ? dark : light;
}

TextStyle display(BuildContext c, double size, {bool italic = false, double weight = 500, Color? color}) => TextStyle(
  fontFamily: 'Cormorant',
  fontSize: size,
  height: 1.05,
  fontStyle: italic ? FontStyle.italic : FontStyle.normal,
  fontVariations: [FontVariation('wght', weight)],
  color: color ?? Palette.of(c).ink,
  letterSpacing: -0.2,
);

TextStyle body(BuildContext c, double size, {double weight = 400, Color? color, double spacing = 0}) => TextStyle(
  fontFamily: 'Inter',
  fontSize: size,
  height: 1.4,
  fontVariations: [FontVariation('wght', weight)],
  color: color ?? Palette.of(c).ink,
  letterSpacing: spacing,
);

TextStyle label(BuildContext c, {Color? color}) =>
    body(c, 11, weight: 600, color: color ?? Palette.of(c).muted, spacing: 1.6);

ThemeData buildTheme(Brightness b) {
  final p = b == Brightness.dark ? Palette.dark : Palette.light;
  final base = ThemeData(
    brightness: b,
    useMaterial3: true,
    fontFamily: 'Inter',
    scaffoldBackgroundColor: p.bg,
    colorScheme: ColorScheme.fromSeed(seedColor: p.accent, brightness: b, surface: p.surface, primary: p.accent),
  );
  return base.copyWith(
    sliderTheme: base.sliderTheme.copyWith(
      activeTrackColor: p.ink,
      inactiveTrackColor: p.line,
      thumbColor: p.ink,
      overlayColor: p.ink.withValues(alpha: 0.06),
      trackHeight: 2,
    ),
    pageTransitionsTheme: const PageTransitionsTheme(
      builders: {
        TargetPlatform.android: FadeForwardsPageTransitionsBuilder(),
        TargetPlatform.iOS: FadeForwardsPageTransitionsBuilder(),
      },
    ),
  );
}
