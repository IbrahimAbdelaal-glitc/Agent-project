import 'package:flutter/material.dart';

import '../config/app_config.dart';
import '../models/json_utils.dart';
import '../services/api_service.dart';
import '../services/data_events.dart';
import '../widgets/app_menu.dart';
import '../widgets/platform_connections_card.dart';
import '../widgets/state_views.dart';

class SettingsScreen extends StatefulWidget {
  final bool isDarkMode;
  final ValueChanged<bool> onThemeChanged;
  const SettingsScreen({super.key, required this.isDarkMode, required this.onThemeChanged});

  @override
  State<SettingsScreen> createState() => _SettingsScreenState();
}

class _SettingsScreenState extends State<SettingsScreen> {
  late final TextEditingController urlController = TextEditingController(text: AppConfig.isUsingCustomBaseUrl ? AppConfig.baseUrl : '');
  Map<String, dynamic>? status;
  Map<String, dynamic>? authConfig;
  Object? statusError;
  bool checking = false;
  bool signingIn = false;
  final userController = TextEditingController();
  final passController = TextEditingController();

  @override
  void initState() {
    super.initState();
    _check();
  }

  @override
  void dispose() {
    urlController.dispose();
    userController.dispose();
    passController.dispose();
    super.dispose();
  }

  Future<void> _check() async {
    setState(() { checking = true; statusError = null; });
    try {
      final auth = await ApiService.instance.authConfig();
      if (mounted) setState(() => authConfig = auth);
      final s = await ApiService.instance.systemStatus();
      if (mounted) setState(() => status = s);
    } catch (e) {
      if (mounted) setState(() { status = null; statusError = e; });
    } finally {
      if (mounted) setState(() => checking = false);
    }
  }

  Future<void> _saveUrl() async {
    final value = urlController.text.trim();
    if (value.isNotEmpty) {
      final problem = AppConfig.validateBaseUrl(value);
      if (problem != null) { showMessage(context, problem); return; }
    }
    await AppConfig.saveBaseUrl(value.isEmpty ? null : value);
    if (!mounted) return;
    showMessage(context, 'Backend address set to ${AppConfig.baseUrl}');
    await _check();
    DataEvents.changed();
  }

  Future<void> _signIn({bool register = false}) async {
    final user = userController.text.trim();
    final pass = passController.text;
    if (user.isEmpty || pass.length < 8) {
      showMessage(context, 'Enter a username and a password of at least 8 characters.');
      return;
    }
    setState(() => signingIn = true);
    try {
      if (register) await ApiService.instance.register(user, pass);
      await ApiService.instance.login(user, pass);
      passController.clear();
      if (!mounted) return;
      showMessage(context, 'Signed in as $user');
      DataEvents.changed();
      await _check();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
    } finally {
      if (mounted) setState(() => signingIn = false);
    }
  }

  Future<void> _signOut() async {
    await ApiService.instance.logout();
    if (!mounted) return;
    setState(() => status = null);
    DataEvents.changed();
    showMessage(context, 'Signed out');
  }

  Widget _accountCard() {
    final mode = asString(authConfig?['mode'], 'unknown');
    if (authConfig == null) return const SizedBox.shrink();
    if (mode != 'token') {
      return Card(child: ListTile(
        leading: const Icon(Icons.warning_amber_outlined, color: Colors.orange),
        title: const Text('Development identity (not secure)'),
        subtitle: Text('The server runs AUTH_MODE=dev: requests are tagged with the id "${AppConfig.userId}". '
            'This is for local demos only, not authentication.'),
      ));
    }
    if (AppConfig.token != null) {
      return Card(child: ListTile(
        leading: const Icon(Icons.verified_user_outlined, color: Colors.green),
        title: Text('Signed in as ${AppConfig.username ?? ''}'),
        trailing: TextButton(onPressed: _signOut, child: const Text('Sign out')),
      ));
    }
    return Card(child: Padding(padding: const EdgeInsets.all(16), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const Text('Sign in', style: TextStyle(fontWeight: FontWeight.bold)),
      const SizedBox(height: 8),
      TextField(controller: userController, decoration: const InputDecoration(labelText: 'Username'), autofillHints: const [AutofillHints.username]),
      const SizedBox(height: 8),
      TextField(controller: passController, obscureText: true, decoration: const InputDecoration(labelText: 'Password'), autofillHints: const [AutofillHints.password]),
      const SizedBox(height: 12),
      Wrap(spacing: 8, children: [
        FilledButton(onPressed: signingIn ? null : () => _signIn(), child: const Text('Sign in')),
        if (asBool(authConfig?['registration_open']))
          OutlinedButton(onPressed: signingIn ? null : () => _signIn(register: true), child: const Text('Create account')),
      ]),
    ])));
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final social = asMap(status?['social']);
    final llm = asMap(status?['llm']);
    final sentiment = asMap(status?['sentiment']);
    final acc = asMap(sentiment['test_metrics'])['accuracy'];
    final macroF1 = asMap(sentiment['test_metrics'])['macro_f1'];
    final simulation = asBool(social['simulation_mode'], true);
    return Scaffold(appBar: AppBar(leading: AppMenu.button(), title: const Text('Settings')), body: ListView(padding: const EdgeInsets.all(20), children: [
      Text('Preferences', style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.bold)),
      const SizedBox(height: 8), const Text('Personalize your AURENZA workspace.'), const SizedBox(height: 24),
      Card(child: SwitchListTile(secondary: Icon(widget.isDarkMode ? Icons.dark_mode : Icons.light_mode, color: colors.primary), title: const Text('Dark mode'), subtitle: Text(widget.isDarkMode ? 'Dark appearance is enabled across the app' : 'Light appearance is enabled across the app'), value: widget.isDarkMode, onChanged: widget.onThemeChanged)),
      const SizedBox(height: 18), Text('Backend connection', style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.bold)), const SizedBox(height: 8),
      Card(child: Padding(padding: const EdgeInsets.all(16), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('Current server: ${AppConfig.baseUrl}'),
        const SizedBox(height: 10),
        TextField(controller: urlController, keyboardType: TextInputType.url, decoration: InputDecoration(
          labelText: 'Custom server address (optional)',
          hintText: 'e.g. http://192.168.1.20:8000',
          helperText: 'Leave empty for the default (${AppConfig.platformDefaultBaseUrl}). Physical phones need your computer\'s LAN IP.')),
        const SizedBox(height: 12),
        Wrap(spacing: 8, children: [
          FilledButton(onPressed: _saveUrl, child: const Text('Save')),
          OutlinedButton.icon(onPressed: checking ? null : _check, icon: const Icon(Icons.wifi_tethering), label: const Text('Test connection')),
        ]),
        const SizedBox(height: 12),
        if (checking) const LinearProgressIndicator(),
        if (statusError != null) ErrorCard(error: statusError!),
        if (status != null) ...[
          ListTile(dense: true, contentPadding: EdgeInsets.zero, leading: const Icon(Icons.check_circle_outline, color: Colors.green), title: const Text('Connected')),
          ListTile(dense: true, contentPadding: EdgeInsets.zero, leading: const Icon(Icons.publish_outlined),
            title: Text(simulation ? 'Publishing: simulation mode' : 'Publishing: live enabled on server'),
            subtitle: const Text('Posts are only executed after you approve them.')),
          ListTile(dense: true, contentPadding: EdgeInsets.zero, leading: const Icon(Icons.auto_awesome_outlined),
            title: Text('Content AI: ${asBool(llm['mock_mode']) ? 'templates (mock mode)' : asString(llm['active_provider'])}')),
          ListTile(dense: true, contentPadding: EdgeInsets.zero, leading: const Icon(Icons.mood_outlined),
            title: Text('Sentiment model: ${asString(sentiment['model_version'], asString(sentiment['engine'], 'unknown'))} • '
                '${switch (asString(sentiment['state'])) { 'loaded' => 'loaded', 'loading' => 'loading…', 'failed' => 'failed to load', _ => asBool(sentiment['weights_present']) ? 'available' : 'missing weights' }}'),
            subtitle: Text(asBool(sentiment['neutral_supported'])
                ? 'Arabic + English, positive / neutral / negative${macroF1 == null ? '' : ' • held-out macro-F1 ${(asDouble(macroF1) * 100).toStringAsFixed(1)}%'}'
                : 'Baseline: binary, English only${acc == null ? '' : ' • test accuracy ${(asDouble(acc) * 100).toStringAsFixed(1)}%'}')),
        ],
      ]))),
      const SizedBox(height: 18), Text('Account', style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.bold)), const SizedBox(height: 8),
      _accountCard(),
      const SizedBox(height: 18), Text('Connected Social Accounts', style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.bold)), const SizedBox(height: 8),
      const PlatformConnectionsCard(),
      const Padding(padding: EdgeInsets.only(top: 8), child: Text('Accounts are connected with each platform\'s official sign-in. Tokens are stored encrypted on the backend and never in this app. Supported: Facebook, Instagram and TikTok.')),
      const SizedBox(height: 18), const Card(child: Column(children: [ListTile(leading: Icon(Icons.notifications_outlined), title: Text('Notifications'), subtitle: Text('Notification preferences'), trailing: Text('Coming soon')), Divider(height: 1), ListTile(leading: Icon(Icons.language_outlined), title: Text('Language'), subtitle: Text('English')), Divider(height: 1), ListTile(leading: Icon(Icons.security_outlined), title: Text('Privacy & Security'), subtitle: Text('Account and data preferences'), trailing: Icon(Icons.chevron_right))])),
      const SizedBox(height: 24), Card(child: Padding(padding: const EdgeInsets.all(20), child: Column(children: [Icon(Icons.auto_awesome, size: 42, color: colors.primary), const SizedBox(height: 12), const Text('AURENZA', style: TextStyle(fontSize: 20, fontWeight: FontWeight.bold)), const SizedBox(height: 6), const Text('AI-powered social media marketing'), const SizedBox(height: 8), const Text('Version 1.0.0')]))),
    ]));
  }
}
