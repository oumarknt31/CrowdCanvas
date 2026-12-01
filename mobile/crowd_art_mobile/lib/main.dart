import 'dart:io';

import 'package:flutter/services.dart';
import 'package:material_ui/material_ui.dart';
import 'package:path_provider/path_provider.dart';

import 'app/evidence.dart';
import 'app/studio.dart';
import 'app/theme.dart';
import 'ui/common.dart';
import 'ui/home.dart';
import 'ui/onboarding.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();
  SystemChrome.setEnabledSystemUIMode(SystemUiMode.edgeToEdge);
  final docs = await getApplicationDocumentsDirectory();
  final flag = File('${docs.path}/.onboarded');
  // warm up the engine (assets, models, worker isolate) while the first screen shows
  Studio.instance.ensureReady();
  runApp(CrowdArtApp(onboarded: flag.existsSync(), onboardedFlag: flag));
  if (evidenceMode) runEvidence();
}

class CrowdArtApp extends StatelessWidget {
  final bool onboarded;
  final File onboardedFlag;
  const CrowdArtApp({super.key, required this.onboarded, required this.onboardedFlag});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Crowd Art',
      debugShowCheckedModeBanner: false,
      theme: buildTheme(Brightness.light),
      darkTheme: buildTheme(Brightness.dark),
      themeMode: ThemeMode.system,
      home: onboarded
          ? const HomeScreen()
          : OnboardingScreen(
              onDone: (ctx) {
                onboardedFlag.writeAsStringSync('1');
                Navigator.of(ctx).pushReplacement(fadeRoute(const HomeScreen()));
              },
            ),
    );
  }
}
