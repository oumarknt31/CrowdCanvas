import 'dart:math' as math;
import 'dart:typed_data';

const lumaR = 0.2126, lumaG = 0.7152, lumaB = 0.0722;

double srgbToLinear(double x) => x <= 0.04045 ? x / 12.92 : math.pow((x + 0.055) / 1.055, 2.4).toDouble();

double linearToSrgb(double x) {
  x = x.clamp(0.0, 1.0);
  return x <= 0.0031308 ? x * 12.92 : 1.055 * math.pow(x, 1 / 2.4) - 0.055;
}

/// 256-entry table: sRGB8 code -> linear.
final Float32List srgb8ToLinearLut = Float32List.fromList(List.generate(256, (i) => srgbToLinear(i / 255.0)));

double lstar(double yRel) {
  final y = yRel.clamp(1e-4, 2.0);
  return y > 0.008856 ? 116.0 * math.pow(y, 1 / 3) - 16.0 : 903.3 * y;
}

/// CIE L*a*b* (D65) of an sRGB8 colour, in OpenCV's 8-bit convention (L*255/100, a+128, b+128).
(double, double, double) labCv8(int r, int g, int b) {
  final rl = srgb8ToLinearLut[r], gl = srgb8ToLinearLut[g], bl = srgb8ToLinearLut[b];
  final x = (0.412453 * rl + 0.357580 * gl + 0.180423 * bl) / 0.950456;
  final y = 0.212671 * rl + 0.715160 * gl + 0.072169 * bl;
  final z = (0.019334 * rl + 0.119193 * gl + 0.950227 * bl) / 1.088754;
  double f(double t) => t > 0.008856 ? math.pow(t, 1 / 3).toDouble() : 7.787 * t + 16 / 116;
  final L = y > 0.008856 ? 116 * math.pow(y, 1 / 3) - 16 : 903.3 * y;
  final a = 500 * (f(x) - f(y)), bb = 200 * (f(y) - f(z));
  return (L * 255 / 100, a + 128, bb + 128);
}

/// colorsys.rgb_to_hls / hls_to_rgb (components in [0, 1]).
(double, double, double) rgbToHls(double r, double g, double b) {
  final maxc = math.max(r, math.max(g, b)), minc = math.min(r, math.min(g, b));
  final l = (minc + maxc) / 2;
  if (minc == maxc) return (0, l, 0);
  final s = l <= 0.5 ? (maxc - minc) / (maxc + minc) : (maxc - minc) / (2 - maxc - minc);
  final rc = (maxc - r) / (maxc - minc), gc = (maxc - g) / (maxc - minc), bc = (maxc - b) / (maxc - minc);
  double h;
  if (r == maxc) {
    h = bc - gc;
  } else if (g == maxc) {
    h = 2 + rc - bc;
  } else {
    h = 4 + gc - rc;
  }
  h = (h / 6) % 1.0;
  return (h, l, s);
}

(double, double, double) hlsToRgb(double h, double l, double s) {
  if (s == 0) return (l, l, l);
  final m2 = l <= 0.5 ? l * (1 + s) : l + s - l * s;
  final m1 = 2 * l - m2;
  double v(double hue) {
    hue = hue % 1.0;
    if (hue < 1 / 6) return m1 + (m2 - m1) * hue * 6;
    if (hue < 0.5) return m2;
    if (hue < 2 / 3) return m1 + (m2 - m1) * (2 / 3 - hue) * 6;
    return m1;
  }

  return (v(h + 1 / 3), v(h), v(h - 1 / 3));
}
