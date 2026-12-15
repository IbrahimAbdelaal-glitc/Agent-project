import 'package:flutter/widgets.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:aurenza/main.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  // The app requests data from the backend as soon as it opens. Widget tests have no backend
  // (HTTP is stubbed), so loading indicators can keep animating and pumpAndSettle() never
  // settles. Pump a fixed time instead, then advance past the request timeouts so no timer
  // is left pending when the test ends.
  testWidgets('AURENZA app opens', (tester) async {
    SharedPreferences.setMockInitialValues({'dark_mode': true});

    await tester.pumpWidget(const MarketMindApp(initialDarkMode: true));
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.text('AURENZA'), findsWidgets);

    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump(const Duration(minutes: 6));
  });
}
