// Raster utilities on flat typed arrays (row-major, w x h): Gaussian filters and derivatives,
// box blurs, distance transforms, binary morphology, connected components, hole filling,
// bilinear sampling, percentiles. Pure Dart so the engine runs in isolates and host tests.
import 'dart:math' as math;
import 'dart:typed_data';

const double _inf = 1e20;

/// 1-D Gaussian (order 0) or derivative kernel (order 1, 2), truncated at 4 sigma (scipy).
Float64List gaussKernel(double sigma, int order) {
  final r = math.max(1, (4.0 * sigma + 0.5).floor());
  final k = Float64List(2 * r + 1);
  var sum = 0.0;
  for (var i = -r; i <= r; i++) {
    final v = math.exp(-0.5 * i * i / (sigma * sigma));
    k[i + r] = v;
    sum += v;
  }
  for (var i = 0; i < k.length; i++) {
    k[i] /= sum;
  }
  if (order == 1) {
    // phi'(i) = -i / s^2 phi(i); sepFilter convolves, so this gives d/dx of the smoothed signal
    for (var i = -r; i <= r; i++) {
      k[i + r] *= -i / (sigma * sigma);
    }
  } else if (order == 2) {
    for (var i = -r; i <= r; i++) {
      k[i + r] *= (i * i - sigma * sigma) / (sigma * sigma * sigma * sigma);
    }
  }
  return k;
}

int _reflect(int i, int n) {
  // scipy 'reflect' (d c b a | a b c d | d c b a)
  if (n == 1) return 0;
  while (i < 0 || i >= n) {
    if (i < 0) i = -i - 1;
    if (i >= n) i = 2 * n - i - 1;
  }
  return i;
}

/// Correlate rows with kernel kx and columns with ky (reflect borders).
Float32List sepFilter(Float32List src, int w, int h, Float64List kx, Float64List ky) {
  final tmp = Float32List(w * h);
  final out = Float32List(w * h);
  final rx = kx.length ~/ 2, ry = ky.length ~/ 2;
  // horizontal: dst[x] = sum_i src[x + i] * k[i + r]  (correlation, matches scipy for symmetric k;
  // for the odd derivative kernel we use convolution orientation: sum src[x - i] k[i + r])
  final row = Float64List(w + 2 * rx);
  for (var y = 0; y < h; y++) {
    final o = y * w;
    for (var x = -rx; x < w + rx; x++) {
      row[x + rx] = src[o + _reflect(x, w)];
    }
    for (var x = 0; x < w; x++) {
      var s = 0.0;
      for (var i = -rx; i <= rx; i++) {
        s += row[x + rx - i] * kx[i + rx];
      }
      tmp[o + x] = s;
    }
  }
  final col = Float64List(h + 2 * ry);
  for (var x = 0; x < w; x++) {
    for (var y = -ry; y < h + ry; y++) {
      col[y + ry] = tmp[_reflect(y, h) * w + x];
    }
    for (var y = 0; y < h; y++) {
      var s = 0.0;
      for (var i = -ry; i <= ry; i++) {
        s += col[y + ry - i] * ky[i + ry];
      }
      out[y * w + x] = s;
    }
  }
  return out;
}

/// Gaussian blur. Exact separable kernel for small sigma, three box passes for large sigma.
Float32List gaussianBlur(Float32List src, int w, int h, double sigma) {
  if (sigma <= 0.05) return Float32List.fromList(src);
  if (sigma <= 3.0) {
    final k = gaussKernel(sigma, 0);
    return sepFilter(src, w, h, k, k);
  }
  return _boxGauss(src, w, h, sigma);
}

/// Derivative-of-Gaussian filter: orderY along rows (y), orderX along columns (x), like
/// scipy.ndimage.gaussian_filter(order=(oy, ox)).
Float32List gaussianDeriv(Float32List src, int w, int h, double sigma, int orderY, int orderX) {
  return sepFilter(src, w, h, gaussKernel(sigma, orderX), gaussKernel(sigma, orderY));
}

List<int> _boxSizes(double sigma, int n) {
  final wIdeal = math.sqrt((12 * sigma * sigma / n) + 1);
  var wl = wIdeal.floor();
  if (wl % 2 == 0) wl--;
  final wu = wl + 2;
  final mIdeal = (12 * sigma * sigma - n * wl * wl - 4 * n * wl - 3 * n) / (-4 * wl - 4);
  final m = mIdeal.round();
  return List<int>.generate(n, (i) => i < m ? wl : wu);
}

Float32List _boxGauss(Float32List src, int w, int h, double sigma) {
  var a = Float32List.fromList(src);
  var b = Float32List(w * h);
  for (final bs in _boxSizes(sigma, 3)) {
    final r = (bs - 1) ~/ 2;
    _boxH(a, b, w, h, r);
    _boxV(b, a, w, h, r);
  }
  return a;
}

final Map<int, (Int32List, Int32List, Int32List)> _reflIdx = {};

/// Reflected indices for a running box sum of radius r over n samples: initial window,
/// sample entering at step x, sample leaving at step x.
(Int32List, Int32List, Int32List) _boxIdx(int n, int r) => _reflIdx.putIfAbsent(n * 4096 + r, () {
  final init = Int32List(2 * r + 1), add = Int32List(n), sub = Int32List(n);
  for (var i = -r; i <= r; i++) {
    init[i + r] = _reflect(i, n);
  }
  for (var x = 0; x < n; x++) {
    add[x] = _reflect(x + r + 1, n);
    sub[x] = _reflect(x - r, n);
  }
  return (init, add, sub);
});

void _boxH(Float32List src, Float32List dst, int w, int h, int r) {
  final inv = 1.0 / (2 * r + 1);
  final (init, add, sub) = _boxIdx(w, r);
  for (var y = 0; y < h; y++) {
    final o = y * w;
    var acc = 0.0;
    for (var i = 0; i < init.length; i++) {
      acc += src[o + init[i]];
    }
    for (var x = 0; x < w; x++) {
      dst[o + x] = acc * inv;
      acc += src[o + add[x]] - src[o + sub[x]];
    }
  }
}

void _boxV(Float32List src, Float32List dst, int w, int h, int r) {
  final inv = 1.0 / (2 * r + 1);
  final (init, add, sub) = _boxIdx(h, r);
  final acc = Float64List(w);
  for (var i = 0; i < init.length; i++) {
    final o = init[i] * w;
    for (var x = 0; x < w; x++) {
      acc[x] += src[o + x];
    }
  }
  for (var y = 0; y < h; y++) {
    final o = y * w, oa = add[y] * w, os = sub[y] * w;
    for (var x = 0; x < w; x++) {
      dst[o + x] = acc[x] * inv;
      acc[x] += src[oa + x] - src[os + x];
    }
  }
}

/// Box filter with radius r (window 2r+1), reflect borders.
Float32List boxFilter(Float32List src, int w, int h, int r) {
  final t = Float32List(w * h);
  final o = Float32List(w * h);
  _boxH(src, t, w, h, r);
  _boxV(t, o, w, h, r);
  return o;
}

/// He et al. guided filter (grey guide I, input p).
Float32List guidedFilter(Float32List I, Float32List p, int w, int h, int r, double eps) {
  final n = w * h;
  final ip = Float32List(n), ii = Float32List(n);
  for (var i = 0; i < n; i++) {
    ip[i] = I[i] * p[i];
    ii[i] = I[i] * I[i];
  }
  final mI = boxFilter(I, w, h, r), mp = boxFilter(p, w, h, r);
  final mIp = boxFilter(ip, w, h, r), mII = boxFilter(ii, w, h, r);
  final a = Float32List(n), b = Float32List(n);
  for (var i = 0; i < n; i++) {
    final cov = mIp[i] - mI[i] * mp[i];
    final v = mII[i] - mI[i] * mI[i];
    a[i] = cov / (v + eps);
    b[i] = mp[i] - a[i] * mI[i];
  }
  final ma = boxFilter(a, w, h, r), mb = boxFilter(b, w, h, r);
  final out = Float32List(n);
  for (var i = 0; i < n; i++) {
    out[i] = ma[i] * I[i] + mb[i];
  }
  return out;
}

/// Guided filter of several inputs with one guide (guide statistics computed once).
List<Float32List> guidedFilterMulti(Float32List I, List<Float32List> ps, int w, int h, int r, double eps) {
  final n = w * h;
  final ii = Float32List(n);
  for (var i = 0; i < n; i++) {
    ii[i] = I[i] * I[i];
  }
  final mI = boxFilter(I, w, h, r), mII = boxFilter(ii, w, h, r);
  final out = <Float32List>[];
  final ip = Float32List(n), a = Float32List(n), b = Float32List(n);
  for (final p in ps) {
    for (var i = 0; i < n; i++) {
      ip[i] = I[i] * p[i];
    }
    final mp = boxFilter(p, w, h, r), mIp = boxFilter(ip, w, h, r);
    for (var i = 0; i < n; i++) {
      final cov = mIp[i] - mI[i] * mp[i];
      final v = mII[i] - mI[i] * mI[i];
      a[i] = cov / (v + eps);
      b[i] = mp[i] - a[i] * mI[i];
    }
    final ma = boxFilter(a, w, h, r), mb = boxFilter(b, w, h, r);
    final o = Float32List(n);
    for (var i = 0; i < n; i++) {
      o[i] = ma[i] * I[i] + mb[i];
    }
    out.add(o);
  }
  return out;
}

/// Gradient magnitude of a Gaussian-smoothed field (smooth, then central differences), x sigma.
Float32List gradMagnitude(Float32List src, int w, int h, double sigma) {
  final b = gaussianBlur(src, w, h, sigma);
  final g = Float32List(w * h);
  for (var y = 0; y < h; y++) {
    final y0 = y > 0 ? y - 1 : y, y1 = y < h - 1 ? y + 1 : y;
    for (var x = 0; x < w; x++) {
      final x0 = x > 0 ? x - 1 : x, x1 = x < w - 1 ? x + 1 : x;
      final gx = (b[y * w + x1] - b[y * w + x0]) / (x1 - x0);
      final gy = (b[y1 * w + x] - b[y0 * w + x]) / (y1 - y0);
      g[y * w + x] = (gx * gx + gy * gy) * sigma * sigma;
    }
  }
  for (var i = 0; i < w * h; i++) {
    g[i] = g[i] <= 0 ? 0 : _sqrt(g[i]);
  }
  return g;
}

double _sqrt(double v) => math.sqrt(v);

/// Normalised convolution: blur(x * m) / blur(m) (m a 0/1 mask), fallback where blur(m) small.
Float32List maskedBlur(Float32List x, Uint8List m, int w, int h, double sigma, {double fallback = 0}) {
  final n = w * h;
  final xm = Float32List(n), mf = Float32List(n);
  for (var i = 0; i < n; i++) {
    if (m[i] != 0) {
      xm[i] = x[i];
      mf[i] = 1;
    }
  }
  final a = gaussianBlur(xm, w, h, sigma), b = gaussianBlur(mf, w, h, sigma);
  final out = Float32List(n);
  for (var i = 0; i < n; i++) {
    out[i] = b[i] > 1e-3 ? a[i] / b[i] : fallback;
  }
  return out;
}

// ------------------------------------------------------------------ distance transforms

void _dt1d(Float64List f, int n, Float64List d, Int32List v, Float64List z) {
  var k = 0;
  v[0] = 0;
  z[0] = -_inf;
  z[1] = _inf;
  for (var q = 1; q < n; q++) {
    var s = ((f[q] + q * q) - (f[v[k]] + v[k] * v[k])) / (2 * q - 2 * v[k]);
    while (s <= z[k]) {
      k--;
      s = ((f[q] + q * q) - (f[v[k]] + v[k] * v[k])) / (2 * q - 2 * v[k]);
    }
    k++;
    v[k] = q;
    z[k] = s;
    z[k + 1] = _inf;
  }
  k = 0;
  for (var q = 0; q < n; q++) {
    while (z[k + 1] < q) {
      k++;
    }
    final dq = q - v[k];
    d[q] = dq * dq + f[v[k]];
  }
}

/// Euclidean distance (px) from every pixel to the nearest pixel where [feature] != 0
/// (scipy distance_transform_edt(~feature)). Pixels on features get 0.
Float32List edt(Uint8List feature, int w, int h) {
  final n = math.max(w, h);
  final f = Float64List(n), d = Float64List(n), z = Float64List(n + 1);
  final v = Int32List(n);
  final g = Float64List(w * h);
  for (var x = 0; x < w; x++) {
    for (var y = 0; y < h; y++) {
      f[y] = feature[y * w + x] != 0 ? 0 : _inf;
    }
    _dt1d(f, h, d, v, z);
    for (var y = 0; y < h; y++) {
      g[y * w + x] = d[y];
    }
  }
  final out = Float32List(w * h);
  for (var y = 0; y < h; y++) {
    for (var x = 0; x < w; x++) {
      f[x] = g[y * w + x];
    }
    _dt1d(f, w, d, v, z);
    for (var x = 0; x < w; x++) {
      out[y * w + x] = math.sqrt(math.min(d[x], 1e12));
    }
  }
  return out;
}

/// City-block (L1, 4-neighbour) distance to the nearest feature pixel. [outsideIsFeature]
/// treats pixels beyond the border as features (for erosion with border value 0).
Int32List _cityBlock(Uint8List feature, int w, int h, {bool outsideIsFeature = false, bool chess = false}) {
  const big = 1 << 28;
  final d = Int32List(w * h);
  for (var i = 0; i < w * h; i++) {
    d[i] = feature[i] != 0 ? 0 : big;
  }
  int edge(int x, int y) => outsideIsFeature ? math.min(math.min(x + 1, y + 1), math.min(w - x, h - y)) : big;
  for (var y = 0; y < h; y++) {
    for (var x = 0; x < w; x++) {
      final i = y * w + x;
      var v = d[i];
      if (v == 0) continue;
      if (outsideIsFeature) v = math.min(v, edge(x, y));
      if (x > 0) v = math.min(v, d[i - 1] + 1);
      if (y > 0) {
        v = math.min(v, d[i - w] + 1);
        if (chess) {
          if (x > 0) v = math.min(v, d[i - w - 1] + 1);
          if (x < w - 1) v = math.min(v, d[i - w + 1] + 1);
        }
      }
      d[i] = v;
    }
  }
  for (var y = h - 1; y >= 0; y--) {
    for (var x = w - 1; x >= 0; x--) {
      final i = y * w + x;
      var v = d[i];
      if (v == 0) continue;
      if (x < w - 1) v = math.min(v, d[i + 1] + 1);
      if (y < h - 1) {
        v = math.min(v, d[i + w] + 1);
        if (chess) {
          if (x < w - 1) v = math.min(v, d[i + w + 1] + 1);
          if (x > 0) v = math.min(v, d[i + w - 1] + 1);
        }
      }
      d[i] = v;
    }
  }
  return d;
}

Uint8List not(Uint8List m) {
  final o = Uint8List(m.length);
  for (var i = 0; i < m.length; i++) {
    o[i] = m[i] == 0 ? 1 : 0;
  }
  return o;
}

/// scipy binary_erosion(m, iterations=n) with the default cross structure (border value 0).
Uint8List erode(Uint8List m, int w, int h, int n) {
  if (n <= 0) return Uint8List.fromList(m);
  final d = _cityBlock(not(m), w, h, outsideIsFeature: true);
  final o = Uint8List(w * h);
  for (var i = 0; i < w * h; i++) {
    o[i] = d[i] > n ? 1 : 0;
  }
  return o;
}

/// scipy binary_dilation(m, iterations=n): cross structure (square=false) or 3x3 square (true).
Uint8List dilate(Uint8List m, int w, int h, int n, {bool square = false}) {
  if (n <= 0) return Uint8List.fromList(m);
  final d = _cityBlock(m, w, h, chess: square);
  final o = Uint8List(w * h);
  for (var i = 0; i < w * h; i++) {
    o[i] = d[i] <= n ? 1 : 0;
  }
  return o;
}

Uint8List opening(Uint8List m, int w, int h, int n) => dilate(erode(m, w, h, n), w, h, n);

Uint8List closing(Uint8List m, int w, int h, int n) => erode(dilate(m, w, h, n), w, h, n);

/// 4-connected (or 8-connected) component labels (0 = background); returns (labels, count).
(Int32List, int) label(Uint8List m, int w, int h, {bool eight = false}) {
  if (eight) return _label8(m, w, h);
  final lab = Int32List(w * h);
  final stack = Int32List(w * h);
  var n = 0;
  for (var s = 0; s < w * h; s++) {
    if (m[s] == 0 || lab[s] != 0) continue;
    n++;
    var sp = 0;
    stack[sp++] = s;
    lab[s] = n;
    while (sp > 0) {
      final i = stack[--sp];
      final x = i % w, y = i ~/ w;
      if (x > 0 && m[i - 1] != 0 && lab[i - 1] == 0) {
        lab[i - 1] = n;
        stack[sp++] = i - 1;
      }
      if (x < w - 1 && m[i + 1] != 0 && lab[i + 1] == 0) {
        lab[i + 1] = n;
        stack[sp++] = i + 1;
      }
      if (y > 0 && m[i - w] != 0 && lab[i - w] == 0) {
        lab[i - w] = n;
        stack[sp++] = i - w;
      }
      if (y < h - 1 && m[i + w] != 0 && lab[i + w] == 0) {
        lab[i + w] = n;
        stack[sp++] = i + w;
      }
    }
  }
  return (lab, n);
}

(Int32List, int) _label8(Uint8List m, int w, int h) {
  final lab = Int32List(w * h);
  final stack = Int32List(w * h);
  var n = 0;
  for (var s = 0; s < w * h; s++) {
    if (m[s] == 0 || lab[s] != 0) continue;
    n++;
    var sp = 0;
    stack[sp++] = s;
    lab[s] = n;
    while (sp > 0) {
      final i = stack[--sp];
      final x = i % w, y = i ~/ w;
      for (var dy = -1; dy <= 1; dy++) {
        final yy = y + dy;
        if (yy < 0 || yy >= h) continue;
        for (var dx = -1; dx <= 1; dx++) {
          final xx = x + dx;
          if (xx < 0 || xx >= w || (dx == 0 && dy == 0)) continue;
          final j = yy * w + xx;
          if (m[j] != 0 && lab[j] == 0) {
            lab[j] = n;
            stack[sp++] = j;
          }
        }
      }
    }
  }
  return (lab, n);
}

/// Largest bounding-box side (px) of every label (scipy find_objects extents).
Int32List labelExtents(Int32List lab, int n, int w) {
  final x0 = Int32List(n + 1)..fillRange(0, n + 1, 1 << 30), y0 = Int32List(n + 1)..fillRange(0, n + 1, 1 << 30);
  final x1 = Int32List(n + 1)..fillRange(0, n + 1, -1), y1 = Int32List(n + 1)..fillRange(0, n + 1, -1);
  for (var i = 0; i < lab.length; i++) {
    final l = lab[i];
    if (l == 0) continue;
    final x = i % w, y = i ~/ w;
    if (x < x0[l]) x0[l] = x;
    if (x > x1[l]) x1[l] = x;
    if (y < y0[l]) y0[l] = y;
    if (y > y1[l]) y1[l] = y;
  }
  final out = Int32List(n + 1);
  for (var l = 1; l <= n; l++) {
    out[l] = math.max(x1[l] - x0[l] + 1, y1[l] - y0[l] + 1);
  }
  return out;
}

/// scipy binary_opening with a disk structure of radius r (erosion treats outside as background).
Uint8List openDisk(Uint8List m, int w, int h, int r) {
  final d = edt(not(m), w, h);
  final er = Uint8List(w * h);
  for (var y = 0; y < h; y++) {
    for (var x = 0; x < w; x++) {
      final i = y * w + x;
      final b = math.min(math.min(x + 1, y + 1), math.min(w - x, h - y)).toDouble();
      // the disk around p fits in m iff the nearest non-m pixel (or the border) is farther than r
      er[i] = (m[i] != 0 && d[i] > r && b > r) ? 1 : 0;
    }
  }
  final d2 = edt(er, w, h);
  final out = Uint8List(w * h);
  for (var i = 0; i < w * h; i++) {
    out[i] = d2[i] <= r ? 1 : 0;
  }
  return out;
}

Int32List labelSizes(Int32List lab, int n) {
  final s = Int32List(n + 1);
  for (final l in lab) {
    s[l]++;
  }
  return s;
}

/// scipy binary_fill_holes: background not 4-connected to the border becomes foreground.
Uint8List fillHoles(Uint8List m, int w, int h) {
  final reach = Uint8List(w * h);
  final stack = Int32List(w * h);
  var sp = 0;
  void push(int i) {
    if (m[i] == 0 && reach[i] == 0) {
      reach[i] = 1;
      stack[sp++] = i;
    }
  }

  for (var x = 0; x < w; x++) {
    push(x);
    push((h - 1) * w + x);
  }
  for (var y = 0; y < h; y++) {
    push(y * w);
    push(y * w + w - 1);
  }
  while (sp > 0) {
    final i = stack[--sp];
    final x = i % w, y = i ~/ w;
    if (x > 0) push(i - 1);
    if (x < w - 1) push(i + 1);
    if (y > 0) push(i - w);
    if (y < h - 1) push(i + w);
  }
  final o = Uint8List(w * h);
  for (var i = 0; i < w * h; i++) {
    o[i] = reach[i] == 0 ? 1 : 0;
  }
  return o;
}

/// Minimum filter over a (2r+1)^2 square window (edges clamp).
Float32List minFilter(Float32List src, int w, int h, int r) {
  final t = Float32List(w * h), o = Float32List(w * h);
  for (var y = 0; y < h; y++) {
    for (var x = 0; x < w; x++) {
      var v = double.infinity;
      for (var i = math.max(0, x - r); i <= math.min(w - 1, x + r); i++) {
        final s = src[y * w + i];
        if (s < v) v = s;
      }
      t[y * w + x] = v;
    }
  }
  for (var x = 0; x < w; x++) {
    for (var y = 0; y < h; y++) {
      var v = double.infinity;
      for (var i = math.max(0, y - r); i <= math.min(h - 1, y + r); i++) {
        final s = t[i * w + x];
        if (s < v) v = s;
      }
      o[y * w + x] = v;
    }
  }
  return o;
}

/// Linear-interpolated percentile (numpy default) of values where mask != 0 (all if mask null).
double percentile(Float32List v, double q, [Uint8List? mask]) {
  var m = 0;
  for (var i = 0; i < v.length; i++) {
    if (mask == null || mask[i] != 0) m++;
  }
  if (m == 0) return double.nan;
  final vals = Float32List(m);
  var k = 0;
  for (var i = 0; i < v.length; i++) {
    if (mask == null || mask[i] != 0) vals[k++] = v[i];
  }
  vals.sort();
  final pos = (m - 1) * q / 100.0;
  final lo = pos.floor(), hi = pos.ceil();
  return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo);
}

double median(Float32List v, [Uint8List? mask]) => percentile(v, 50, mask);

bool any(Uint8List m) {
  for (final v in m) {
    if (v != 0) return true;
  }
  return false;
}

int count(Uint8List m) {
  var c = 0;
  for (final v in m) {
    if (v != 0) c++;
  }
  return c;
}

/// Bilinear sample of a single-channel raster at (x, y) in pixel-centre coordinates
/// (pixel i covers [i, i+1), centre i + 0.5); outside -> [outside].
double sampleBilinear(Float32List src, int w, int h, double x, double y, {double outside = 0}) {
  final fx = x - 0.5, fy = y - 0.5;
  if (fx < -0.5 || fy < -0.5 || fx > w - 0.5 || fy > h - 0.5) return outside;
  final x0 = fx.floor().clamp(0, w - 1), y0 = fy.floor().clamp(0, h - 1);
  final x1 = math.min(x0 + 1, w - 1), y1 = math.min(y0 + 1, h - 1);
  final tx = (fx - x0).clamp(0.0, 1.0), ty = (fy - y0).clamp(0.0, 1.0);
  final a = src[y0 * w + x0], b = src[y0 * w + x1], c = src[y1 * w + x0], d = src[y1 * w + x1];
  return (a * (1 - tx) + b * tx) * (1 - ty) + (c * (1 - tx) + d * tx) * ty;
}

/// Area-average downscale of a multi-channel float raster by an integer factor.
Float32List downscaleInt(Float32List src, int w, int h, int ch, int f) {
  final nw = w ~/ f, nh = h ~/ f;
  final out = Float32List(nw * nh * ch);
  final inv = 1.0 / (f * f);
  for (var y = 0; y < nh; y++) {
    for (var x = 0; x < nw; x++) {
      for (var c = 0; c < ch; c++) {
        var s = 0.0;
        for (var j = 0; j < f; j++) {
          final row = ((y * f + j) * w + x * f) * ch + c;
          for (var i = 0; i < f; i++) {
            s += src[row + i * ch];
          }
        }
        out[(y * nw + x) * ch + c] = s * inv;
      }
    }
  }
  return out;
}

double smoothstep(double e0, double e1, double x) {
  final t = ((x - e0) / (e1 - e0)).clamp(0.0, 1.0);
  return t * t * (3 - 2 * t);
}

double interp(double x, List<double> xp, List<double> fp) {
  // numpy.interp (xp increasing), clamped at the ends
  if (x <= xp.first) return fp.first;
  if (x >= xp.last) return fp.last;
  var lo = 0, hi = xp.length - 1;
  while (hi - lo > 1) {
    final m = (lo + hi) >> 1;
    if (xp[m] <= x) {
      lo = m;
    } else {
      hi = m;
    }
  }
  final t = (x - xp[lo]) / (xp[hi] - xp[lo]);
  return fp[lo] + (fp[hi] - fp[lo]) * t;
}
