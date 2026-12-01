/// Tiny step profiler (enabled by the benchmark tool only).
class Prof {
  static bool on = false;
  static final Map<String, int> us = {};
  static final Stopwatch _sw = Stopwatch()..start();
  static int _last = 0;
  static void start() => _last = _sw.elapsedMicroseconds;
  static void mark(String name) {
    if (!on) return;
    final t = _sw.elapsedMicroseconds;
    us[name] = (us[name] ?? 0) + t - _last;
    _last = t;
  }
}
