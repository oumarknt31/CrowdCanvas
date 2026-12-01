// The placement scene: every motif's asset, feet anchor (canvas units, long edge = 1), projected
// height, 5 palette colours, shadow strength and painter order. It is the reproducibility
// authority: the GPU renders it at any size; it contains no photo data.
import 'dart:typed_data';

import 'rng.dart';
import 'style.dart';

class Scene {
  final int n;
  final double extentX, extentY;
  final Float32List x, y, h; // feet anchor + projected height (canvas units)
  final Int32List asset;
  final Float32List colors; // n * 15 linear RGB (palette gain applied)
  final Float32List shadowK; // ground-shadow multiplier
  final Uint8List group, layer; // palette group; 0 foreground, 1 scatter
  Scene(
    this.n,
    this.extentX,
    this.extentY,
    this.x,
    this.y,
    this.h,
    this.asset,
    this.colors,
    this.shadowK,
    this.group,
    this.layer,
  );

  /// Compact binary form for isolate transfer and the local gallery.
  Uint8List toBytes() {
    final bd = BytesBuilder(copy: false);
    final head = ByteData(16)
      ..setInt32(0, 0x43524f57, Endian.little) // 'CROW'
      ..setInt32(4, n, Endian.little)
      ..setFloat32(8, extentX, Endian.little)
      ..setFloat32(12, extentY, Endian.little);
    bd.add(head.buffer.asUint8List());
    for (final a in [x, y, h]) {
      bd.add(a.buffer.asUint8List(a.offsetInBytes, a.lengthInBytes));
    }
    bd.add(asset.buffer.asUint8List(asset.offsetInBytes, asset.lengthInBytes));
    bd.add(colors.buffer.asUint8List(colors.offsetInBytes, colors.lengthInBytes));
    bd.add(shadowK.buffer.asUint8List(shadowK.offsetInBytes, shadowK.lengthInBytes));
    bd.add(group);
    bd.add(layer);
    return bd.toBytes();
  }

  static Scene fromBytes(Uint8List b) {
    final bd = ByteData.sublistView(b);
    if (bd.getInt32(0, Endian.little) != 0x43524f57) throw const FormatException('not a scene');
    final n = bd.getInt32(4, Endian.little);
    var o = 16;
    Float32List f32(int len) {
      final out = Float32List(len);
      for (var i = 0; i < len; i++) {
        out[i] = bd.getFloat32(o + 4 * i, Endian.little);
      }
      o += 4 * len;
      return out;
    }

    final x = f32(n), y = f32(n), h = f32(n);
    final asset = Int32List(n);
    for (var i = 0; i < n; i++) {
      asset[i] = bd.getInt32(o + 4 * i, Endian.little);
    }
    o += 4 * n;
    final colors = f32(n * 15), sk = f32(n);
    final group = Uint8List.fromList(b.sublist(o, o + n));
    o += n;
    final layer = Uint8List.fromList(b.sublist(o, o + n));
    return Scene(
      n,
      bd.getFloat32(8, Endian.little),
      bd.getFloat32(12, Endian.little),
      x,
      y,
      h,
      asset,
      colors,
      sk,
      group,
      layer,
    );
  }

  /// Order-independent content hash (FNV-1a over the canonical bytes) for determinism checks.
  int contentHash() {
    var hsh = 0xcbf29ce484222325;
    for (final v in toBytes()) {
      hsh ^= v;
      hsh = (hsh * 0x100000001b3) & 0xffffffffffffffff;
    }
    return hsh;
  }
}

class SceneBuilder {
  final AtlasMeta atlas;
  final _x = <double>[], _y = <double>[], _h = <double>[], _depth = <double>[], _sk = <double>[];
  final _asset = <int>[], _group = <int>[], _layer = <int>[];
  final _cols = <Float32List>[];
  SceneBuilder(this.atlas);

  /// Add a motif whose visual mass should sit at (cx, cy): the feet anchor is offset by the
  /// asset's mass offset, so dense features stay where the target puts them.
  void add(
    int asset,
    double cx,
    double cy,
    double h,
    int group,
    PaletteGroup pal,
    Rng prng,
    double? tone,
    double jit,
    Style style,
    bool scatter, {
    double? shadowK,
    double jitter = 6.0,
  }) {
    final a = atlas.assets[asset];
    final ax = cx - a.massX * h, ay = cy - a.massY * h;
    final c = Float32List(15);
    pal.sample(prng, c, 0, tone: tone, jitter: jitter);
    _x.add(ax);
    _y.add(ay);
    _h.add(h);
    _asset.add(asset);
    _group.add(group);
    _layer.add(scatter ? 1 : 0);
    _cols.add(c);
    _depth.add(ay + 1e-4 * jit);
    _sk.add(shadowK ?? style.shadowScaleFor(groupNames[group], scatter));
  }

  Scene build(Style style) {
    final n = _x.length;
    final order = List<int>.generate(n, (i) => i)
      ..sort((a, b) {
        final c = _depth[a].compareTo(_depth[b]);
        return c != 0 ? c : a.compareTo(b);
      });
    final x = Float32List(n), y = Float32List(n), h = Float32List(n), sk = Float32List(n);
    final asset = Int32List(n), cols = Float32List(n * 15);
    final group = Uint8List(n), layer = Uint8List(n);
    for (var k = 0; k < n; k++) {
      final i = order[k];
      x[k] = _x[i];
      y[k] = _y[i];
      h[k] = _h[i];
      sk[k] = _sk[i];
      asset[k] = _asset[i];
      group[k] = _group[i];
      layer[k] = _layer[i];
      cols.setRange(k * 15, k * 15 + 15, _cols[i]);
    }
    final (ex, ey) = style.extent;
    return Scene(n, ex, ey, x, y, h, asset, cols, sk, group, layer);
  }
}
