
import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

import 'config/app_config.dart';

import 'screens/dashboard_screen.dart';
import 'screens/campaigns_screen.dart';
import 'screens/content_screen.dart';
import 'screens/schedule_screen.dart';
import 'screens/analytics_screen.dart';
import 'screens/audience_insights_screen.dart';
import 'screens/settings_screen.dart';
import 'widgets/sidebar.dart';
import 'widgets/app_menu.dart';

Future<void> main() async {
  WidgetsFlutterBinding.ensureInitialized();

  final prefs = await SharedPreferences.getInstance();
  await AppConfig.load(); // backend URL + user id (Settings screen)

  runApp(
    MarketMindApp(
      initialDarkMode: prefs.getBool('dark_mode') ?? true,
    ),
  );
}

class MarketMindApp extends StatefulWidget {
  final bool initialDarkMode;

  const MarketMindApp({
    super.key,
    required this.initialDarkMode,
  });

  @override
  State<MarketMindApp> createState() => _MarketMindAppState();
}

class _MarketMindAppState extends State<MarketMindApp> {
  late bool isDarkMode = widget.initialDarkMode;

  Future<void> changeTheme(bool value) async {
    setState(() => isDarkMode = value);

    final prefs = await SharedPreferences.getInstance();
    await prefs.setBool('dark_mode', value);
  }

  ThemeData _theme(bool dark) {
    const violet = Color(0xFF8B5CF6);

    return ThemeData(
      useMaterial3: true,
      brightness: dark ? Brightness.dark : Brightness.light,
      scaffoldBackgroundColor: dark
          ? const Color(0xFF0B0D18)
          : const Color(0xFFF7F5FF),
      colorScheme: ColorScheme.fromSeed(
        seedColor: violet,
        brightness: dark ? Brightness.dark : Brightness.light,
        primary: violet,
        secondary: const Color(0xFF5B8CFF),
      ),
      appBarTheme: AppBarTheme(
        backgroundColor: dark
            ? const Color(0xFF0B0D18)
            : const Color(0xFFF7F5FF),
        elevation: 0,
      ),
      cardTheme: CardThemeData(
        color: dark ? const Color(0xFF15182A) : Colors.white,
        elevation: 0,
        margin: EdgeInsets.zero,
        shape: RoundedRectangleBorder(
          borderRadius: BorderRadius.circular(18),
          side: BorderSide(
            color: dark
                ? const Color(0xFF272B40)
                : const Color(0xFFE9E3FA),
          ),
        ),
      ),
      inputDecorationTheme: const InputDecorationTheme(
        border: OutlineInputBorder(),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'AURENZA',
      debugShowCheckedModeBanner: false,
      theme: _theme(false),
      darkTheme: _theme(true),
      themeMode: isDarkMode ? ThemeMode.dark : ThemeMode.light,
      home: AppNavigation(
        isDarkMode: isDarkMode,
        onThemeChanged: changeTheme,
      ),
    );
  }
}

class AppNavigation extends StatefulWidget {
  final bool isDarkMode;
  final ValueChanged<bool> onThemeChanged;

  const AppNavigation({
    super.key,
    required this.isDarkMode,
    required this.onThemeChanged,
  });

  @override
  State<AppNavigation> createState() => _AppNavigationState();
}

class _AppNavigationState extends State<AppNavigation> {
  final scaffoldKey = AppMenu.scaffoldKey;
  int selectedIndex = 0;

  void navigate(int index) {
    if (index < 0 || index >= AppSidebar.labels.length) return;
    setState(() => selectedIndex = index);
  }

  @override
  Widget build(BuildContext context) {
    final pages = [
      DashboardScreen(onNavigate: navigate),
      const CampaignsScreen(),
      const ContentScreen(),
      ScheduleScreen(),
      const AnalyticsScreen(),
      const AudienceInsightsScreen(),
      SettingsScreen(
        isDarkMode: widget.isDarkMode,
        onThemeChanged: widget.onThemeChanged,
      ),
    ];

    return Scaffold(
      key: scaffoldKey,
      drawer: Drawer(
        width: 290,
        child: SafeArea(
          child: AppSidebar(
            selectedIndex: selectedIndex,
            onDestinationSelected: (index) {
              scaffoldKey.currentState?.closeDrawer();
              navigate(index);
            },
          ),
        ),
      ),
      body: SafeArea(
        child: IndexedStack(
          index: selectedIndex,
          children: pages,
        ),
      ),
    );
  }
}
