import 'package:crowd_art_mobile/app/theme.dart';
import 'package:crowd_art_mobile/ui/onboarding.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

void main() {
  testWidgets('onboarding pages through to Begin', (tester) async {
    var done = false;
    await tester.pumpWidget(MaterialApp(
      theme: buildTheme(Brightness.light),
      home: OnboardingScreen(onDone: (_) => done = true),
    ));
    expect(find.text('Next'), findsOneWidget);
    await tester.tap(find.text('Next'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Next'));
    await tester.pumpAndSettle();
    expect(find.text('Begin'), findsOneWidget);
    await tester.tap(find.text('Begin'));
    expect(done, isTrue);
  });
}
