import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:url_launcher/url_launcher.dart';

import '../models/json_utils.dart';
import '../services/api_service.dart';
import '../services/data_events.dart';
import 'state_views.dart';

/// Real social accounts connected through each platform's official OAuth.
/// Shows status only: tokens stay on the backend and are never sent to the app.
class PlatformConnectionsCard extends StatefulWidget {
  const PlatformConnectionsCard({super.key});

  @override
  State<PlatformConnectionsCard> createState() => _PlatformConnectionsCardState();
}

class _PlatformConnectionsCardState extends State<PlatformConnectionsCard> {
  static const _labels = {'facebook': 'Facebook Page', 'instagram': 'Instagram (Business/Creator)', 'tiktok': 'TikTok'};
  static const _icons = {'facebook': Icons.facebook, 'instagram': Icons.camera_alt_outlined, 'tiktok': Icons.music_note};

  List<Map<String, dynamic>> platforms = [];
  bool simulationMode = true;
  bool loading = true;
  String? busy;
  Object? error;

  @override
  void initState() {
    super.initState();
    _load();
  }

  Future<void> _load() async {
    setState(() { loading = true; error = null; });
    try {
      final data = await ApiService.instance.connections();
      if (!mounted) return;
      setState(() {
        // Supported: Facebook, Instagram and TikTok (X and LinkedIn were removed from scope on 2026-12-15).
        platforms = asList(data['platforms']).map(asMap).where((p) => _labels.containsKey(asString(p['platform']))).toList();
        simulationMode = asBool(data['simulation_mode'], true);
      });
    } catch (e) {
      if (mounted) setState(() => error = e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> _busy(String key, Future<void> Function() action) async {
    if (busy != null) return;
    setState(() => busy = key);
    try {
      await action();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
    } finally {
      if (mounted) setState(() => busy = null);
    }
  }

  Future<void> _connect(String provider) => _busy(provider, () async {
        final r = await ApiService.instance.startConnection(provider);
        final url = asString(r['authorization_url']);
        final opened = await launchUrl(Uri.parse(url), mode: LaunchMode.externalApplication);
        if (!opened) {
          await Clipboard.setData(ClipboardData(text: url));
          if (mounted) showMessage(context, 'Could not open the browser. The sign-in link was copied: paste it into your browser.');
        } else if (mounted) {
          showMessage(context, 'Finish the sign-in in your browser, then press Refresh here.');
        }
      });

  Future<void> _validate(String platform) => _busy(platform, () async {
        final r = await ApiService.instance.validateConnection(platform);
        if (!mounted) return;
        showMessage(context, asBool(r['valid'])
            ? 'Verified with the platform: ${asString(asMap(r['account'])['name'])}'
            : 'Not valid: ${asString(asMap(r['error'])['message'])}');
        await _load();
      });

  Future<void> _disconnect(String platform) async {
    final ok = await showDialog<bool>(context: context, builder: (ctx) => AlertDialog(
      title: Text('Disconnect ${_labels[platform]}?'),
      content: Text(platform == 'facebook'
          ? 'This deletes the stored Facebook and Instagram tokens from the backend.'
          : 'This deletes the stored token from the backend.'),
      actions: [TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Disconnect'))]));
    if (ok != true) return;
    await _busy(platform, () async {
      final r = await ApiService.instance.disconnect(platform);
      if (mounted) showMessage(context, asString(r['note']));
      await _load();
      DataEvents.changed();
    });
  }

  Future<void> _choosePage(List<Map<String, dynamic>> pages) async {
    final chosen = await showDialog<String>(context: context, builder: (ctx) => SimpleDialog(
      title: const Text('Choose the Facebook Page'),
      children: pages.map((p) => SimpleDialogOption(
        onPressed: () => Navigator.pop(ctx, asString(p['id'])),
        child: ListTile(title: Text(asString(p['name'])),
            subtitle: Text(asBool(p['has_instagram']) ? 'Has a linked Instagram account' : 'No linked Instagram account')),
      )).toList()));
    if (chosen == null) return;
    await _busy('facebook', () async {
      await ApiService.instance.selectFacebookPage(chosen);
      await _load();
      DataEvents.changed();
    });
  }

  Widget _tile(Map<String, dynamic> p) {
    final platform = asString(p['platform']);
    final provider = asString(p['provider']);
    final status = asString(p['status']);
    final connected = asBool(p['connected']);
    final account = asMap(p['account']);
    final missing = asStringList(p['missing_settings']);
    final color = connected ? Colors.green : (status == 'not_connected' ? Colors.grey : Colors.orange);
    final lines = <String>[
      if (connected) 'Account: ${asString(account['name'])} (${asString(account['id'])})',
      if (!connected) 'Status: ${status.replaceAll('_', ' ')}',
      if (asStringOrNull(p['last_error']) != null) 'Last error: ${asString(p['last_error'])}',
      if (missing.isNotEmpty) 'Server not configured: set ${missing.join(', ')} in marketmind_backend/.env',
      if (asStringOrNull(p['token_expires_at']) != null)
        '${platform == 'tiktok' ? 'Reconnect needed by' : 'Token expires'}: ${asString(p['token_expires_at'])}',
      if (platform == 'tiktok')
        asStringOrNull(p['media_url_prefix']) != null
            ? 'Photo links must start with: ${asString(p['media_url_prefix'])} (JPG or WEBP). Privacy: ${asString(p['privacy_level'])}'
            : 'Server not configured: set TIKTOK_MEDIA_URL_PREFIX (your verified photo site) in marketmind_backend/.env',
      asString(p['notes']),
    ];
    final isBusy = busy == platform || busy == provider;
    return ExpansionTile(
      leading: Icon(_icons[platform] ?? Icons.link, color: color),
      title: Text(_labels[platform] ?? platform),
      subtitle: Text(connected ? 'Connected • ${asString(account['name'])}' : status.replaceAll('_', ' ')),
      children: [
        Padding(padding: const EdgeInsets.fromLTRB(16, 0, 16, 12), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          ...lines.map((l) => Padding(padding: const EdgeInsets.only(bottom: 4), child: Text(l))),
          SelectableText('Redirect URI to register in the developer portal: ${asString(p['redirect_uri'])}',
              style: Theme.of(context).textTheme.bodySmall),
          const SizedBox(height: 8),
          if (isBusy) const LinearProgressIndicator(),
          Wrap(spacing: 8, runSpacing: 8, children: [
            if (platform != 'instagram')
              FilledButton.tonal(onPressed: isBusy || missing.isNotEmpty ? null : () => _connect(provider),
                  child: Text(connected ? 'Reconnect' : (platform == 'facebook' ? 'Connect Facebook + Instagram'
                      : platform == 'tiktok' ? 'Connect TikTok' : 'Connect'))),
            if (status == 'pending_selection')
              FilledButton(onPressed: isBusy ? null : () => _choosePage(asList(p['pages']).map(asMap).toList()),
                  child: const Text('Choose Page')),
            if (connected)
              OutlinedButton(onPressed: isBusy ? null : () => _validate(platform), child: const Text('Verify with platform')),
            if (status != 'not_connected' && platform != 'instagram')
              TextButton(onPressed: isBusy ? null : () => _disconnect(platform), child: const Text('Disconnect')),
          ]),
        ])),
      ],
    );
  }

  @override
  Widget build(BuildContext context) => Card(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        ListTile(
          title: const Text('Platform connections'),
          subtitle: Text(simulationMode
              ? 'Server is in SIMULATION mode: nothing is sent to platforms even when an account is connected.'
              : 'Live publishing is enabled on the server. Each post still needs your approval and confirmation.'),
          trailing: IconButton(tooltip: 'Refresh', onPressed: loading ? null : _load, icon: const Icon(Icons.refresh)),
        ),
        if (loading && platforms.isEmpty) const Padding(padding: EdgeInsets.all(16), child: LinearProgressIndicator()),
        if (error != null) Padding(padding: const EdgeInsets.all(12), child: ErrorCard(error: error!, onRetry: _load)),
        ...platforms.map(_tile),
      ]));
}
