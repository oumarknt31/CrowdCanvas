import 'dart:math' as math;

/// Small, fast, seeded PRNG (xoshiro128**, 32-bit lanes) so the same seed gives the same
/// artwork on every device. Seeded through splitmix32 like the reference implementation.
class Rng {
  int _a = 0, _b = 0, _c = 0, _d = 0;
  double? _spare;

  Rng(int seed) {
    var s = seed & 0xffffffff;
    int next() {
      s = (s + 0x9e3779b9) & 0xffffffff;
      var z = s;
      z = ((z ^ (z >> 16)) * 0x85ebca6b) & 0xffffffff;
      z = ((z ^ (z >> 13)) * 0xc2b2ae35) & 0xffffffff;
      return (z ^ (z >> 16)) & 0xffffffff;
    }

    _a = next();
    _b = next();
    _c = next();
    _d = next();
    if ((_a | _b | _c | _d) == 0) _a = 1;
  }

  static int _rotl(int x, int k) => ((x << k) | (x >> (32 - k))) & 0xffffffff;

  /// Uniform 32-bit unsigned integer.
  int nextU32() {
    final result = (_rotl((_b * 5) & 0xffffffff, 7) * 9) & 0xffffffff;
    final t = (_b << 9) & 0xffffffff;
    _c ^= _a;
    _d ^= _b;
    _b ^= _c;
    _a ^= _d;
    _c ^= t;
    _d = _rotl(_d, 11);
    return result;
  }

  /// Uniform double in [0, 1) with 53 random bits.
  double next() {
    final hi = nextU32() >> 5; // 27 bits
    final lo = nextU32() >> 6; // 26 bits
    return (hi * 67108864.0 + lo) / 9007199254740992.0;
  }

  double uniform(double a, double b) => a + (b - a) * next();

  int nextInt(int n) => (next() * n).floor().clamp(0, n - 1);

  /// Standard normal (Marsaglia polar method).
  double normal() {
    final s0 = _spare;
    if (s0 != null) {
      _spare = null;
      return s0;
    }
    double u, v, s;
    do {
      u = 2 * next() - 1;
      v = 2 * next() - 1;
      s = u * u + v * v;
    } while (s >= 1 || s == 0);
    final m = math.sqrt(-2 * math.log(s) / s);
    _spare = v * m;
    return u * m;
  }

  /// Poisson draw (exact for small means, normal approximation for large ones).
  int poisson(double lam) {
    if (lam <= 0) return 0;
    if (lam < 30) {
      final l = math.exp(-lam);
      var k = 0;
      var p = 1.0;
      do {
        k++;
        p *= next();
      } while (p > l);
      return k - 1;
    }
    return math.max(0, (lam + math.sqrt(lam) * normal()).round());
  }

  /// Fisher-Yates permutation of 0..n-1.
  List<int> permutation(int n) {
    final p = List<int>.generate(n, (i) => i);
    for (var i = n - 1; i > 0; i--) {
      final j = nextInt(i + 1);
      final t = p[i];
      p[i] = p[j];
      p[j] = t;
    }
    return p;
  }
}
