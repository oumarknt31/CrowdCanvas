import 'package:material_ui/material_ui.dart';

import '../app/theme.dart';
import 'common.dart';

class OnboardingScreen extends StatefulWidget {
  final void Function(BuildContext) onDone;
  const OnboardingScreen({super.key, required this.onDone});
  @override
  State<OnboardingScreen> createState() => _OnboardingScreenState();
}

class _Page {
  final String image, kicker, title, text;
  const _Page(this.image, this.kicker, this.title, this.text);
}

const _pages = [
  _Page(
    'assets/onboarding/people.jpg',
    'CROWD ART',
    'A portrait,\nmade of people.',
    'Thousands of tiny figures gather on pale paper. Where they crowd, your features appear.',
  ),
  _Page(
    'assets/onboarding/butterflies.jpg',
    'THREE MATERIALS',
    'People, butterflies\nor pin nails.',
    'Every motif is chosen for the tone it must make: dark for the eyes, light for the highlights.',
  ),
  _Page(
    'assets/onboarding/pin_nails.jpg',
    'PRIVATE BY DESIGN',
    'Nothing leaves\nyour phone.',
    'Analysis and drawing run entirely on this device. No uploads, no network, no photo in the art.',
  ),
];

class _OnboardingScreenState extends State<OnboardingScreen> {
  final _pc = PageController();
  double _page = 0;

  @override
  void initState() {
    super.initState();
    _pc.addListener(() => setState(() => _page = _pc.page ?? 0));
  }

  @override
  void dispose() {
    _pc.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final p = Palette.of(context);
    final last = _page > _pages.length - 1.5;
    return Scaffold(
      body: SafeArea(
        child: Column(
          children: [
            Expanded(
              child: PageView.builder(
                controller: _pc,
                itemCount: _pages.length,
                itemBuilder: (ctx, i) {
                  final pg = _pages[i];
                  final d = (_page - i).clamp(-1.0, 1.0);
                  return Padding(
                    padding: const EdgeInsets.fromLTRB(28, 18, 28, 0),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Expanded(
                          child: Center(
                            child: Transform.translate(
                              offset: Offset(d * -40, 0),
                              child: AspectRatio(
                                aspectRatio: 0.8,
                                child: PrintFrame(child: Image.asset(pg.image, fit: BoxFit.cover)),
                              ),
                            ),
                          ),
                        ),
                        const SizedBox(height: 28),
                        Opacity(
                          opacity: (1 - d.abs() * 1.6).clamp(0.0, 1.0),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(pg.kicker, style: label(context)),
                              const SizedBox(height: 10),
                              Text(pg.title, style: display(context, 40)),
                              const SizedBox(height: 12),
                              Text(pg.text, style: body(context, 15, color: p.muted)),
                            ],
                          ),
                        ),
                        const SizedBox(height: 12),
                      ],
                    ),
                  );
                },
              ),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(28, 12, 20, 18),
              child: Row(
                children: [
                  for (var i = 0; i < _pages.length; i++)
                    AnimatedContainer(
                      duration: const Duration(milliseconds: 260),
                      margin: const EdgeInsets.only(right: 6),
                      width: (_page.round() == i) ? 22 : 6,
                      height: 6,
                      decoration: BoxDecoration(
                        color: _page.round() == i ? p.ink : p.faint,
                        borderRadius: BorderRadius.circular(3),
                      ),
                    ),
                  const Spacer(),
                  PillButton(
                    last ? 'Begin' : 'Next',
                    icon: last ? Icons.arrow_forward_rounded : null,
                    onTap: () {
                      if (last) {
                        widget.onDone(context);
                      } else {
                        _pc.nextPage(duration: const Duration(milliseconds: 520), curve: Curves.easeOutCubic);
                      }
                    },
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
