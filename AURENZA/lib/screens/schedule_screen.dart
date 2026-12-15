import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher.dart';

import '../models/json_utils.dart';
import '../models/post.dart';
import '../services/api_service.dart';
import '../services/data_events.dart';
import '../widgets/app_menu.dart';
import '../widgets/state_views.dart';

class ScheduleScreen extends StatefulWidget { const ScheduleScreen({super.key}); @override State<ScheduleScreen> createState()=>_ScheduleScreenState(); }
class _ScheduleScreenState extends State<ScheduleScreen> {
  static const shownStatuses = {'Approved', 'Scheduled', 'Simulated', 'Published', 'Failed'};
  List<PostModel> posts = [];
  bool loading = true;
  bool simulationMode = true;
  /// platform display name ('Facebook', 'Instagram', 'TikTok') -> connected account name
  Map<String, String> connected = {};
  final Set<int> busy = {};
  static const _platformKey = {'Facebook': 'facebook', 'Instagram': 'instagram', 'TikTok': 'tiktok'};
  Object? error;

  @override
  void initState() { super.initState(); DataEvents.version.addListener(_load); _load(); }
  @override
  void dispose() { DataEvents.version.removeListener(_load); super.dispose(); }

  Future<void> _load() async {
    setState(() { loading = true; error = null; });
    try {
      final results = await Future.wait([ApiService.instance.getPosts(), ApiService.instance.health()]);
      if (!mounted) return;
      setState(() {
        posts = (results[0] as List<PostModel>).where((p) => shownStatuses.contains(p.status)).toList();
        simulationMode = asBool((results[1] as Map<String, dynamic>)['simulation_mode'], true);
      });
      try {
        final conn = await ApiService.instance.connections();
        final map = <String, String>{};
        for (final p in asList(conn['platforms']).map(asMap)) {
          if (!asBool(p['connected'])) continue;
          final key = asString(p['platform']);
          final display = _platformKey.entries.firstWhere((e) => e.value == key, orElse: () => const MapEntry('', '')).key;
          if (display.isNotEmpty) map[display] = asString(asMap(p['account'])['name']);
        }
        if (mounted) setState(() => connected = map);
      } catch (_) {
        if (mounted) setState(() => connected = {});   // not signed in or older backend: live actions stay hidden
      }
    } catch (e) {
      if (mounted) setState(() => error = e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> _run(int postId, Future<String> Function() action) async {
    if (busy.contains(postId)) return; // prevents double taps / duplicate requests
    setState(() => busy.add(postId));
    try {
      final message = await action();
      if (mounted) showMessage(context, message);
      DataEvents.changed();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
    } finally {
      if (mounted) setState(() => busy.remove(postId));
    }
  }

  Future<DateTime?> _pickDateTime(DateTime initial) async {
    final now = DateTime.now();
    final start = initial.isBefore(now) ? now.add(const Duration(hours: 1)) : initial;
    final d = await showDatePicker(context: context, initialDate: start, firstDate: now, lastDate: now.add(const Duration(days: 365)));
    if (d == null || !mounted) return null;
    final t = await showTimePicker(context: context, initialTime: TimeOfDay.fromDateTime(start));
    if (t == null) return null;
    final picked = DateTime(d.year, d.month, d.day, t.hour, t.minute);
    if (picked.isBefore(now)) { if (mounted) showMessage(context, 'Choose a time in the future.'); return null; }
    return picked;
  }

  Future<void> _schedule(PostModel p) async {
    final at = await _pickDateTime(p.scheduledAt ?? p.suggestedPublishTime ?? DateTime.now().add(const Duration(days: 1)));
    if (at == null) return;
    await _run(p.id, () async {
      final r = await ApiService.instance.schedulePosts([p.id], at: at);
      return r.isEmpty ? 'No response' : asString(r.first['message']);
    });
  }

  Future<void> _simulate(PostModel p) => _run(p.id, () async {
    final r = await ApiService.instance.publish(p.id);
    return asString(r['message']);
  });

  Future<void> _publishLive(PostModel p) async {
    final account = connected[p.platform] ?? '';
    final ok = await showDialog<bool>(context: context, builder: (ctx) => AlertDialog(
      title: Text('Publish for real on ${p.platform}?'),
      content: SingleChildScrollView(child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('Account: $account', style: const TextStyle(fontWeight: FontWeight.bold)),
        const SizedBox(height: 8),
        Text(p.platform == 'TikTok'
            ? 'This exact text and photo will be posted to TikTok (private until TikTok audits the app):'
            : 'This exact text will be posted publicly:'),
        const SizedBox(height: 6),
        Container(padding: const EdgeInsets.all(10), decoration: BoxDecoration(border: Border.all(color: Colors.grey), borderRadius: BorderRadius.circular(8)),
            child: SelectableText(p.content)),
        if (p.mediaUrl != null) Padding(padding: const EdgeInsets.only(top: 8), child: Text('Image: ${p.mediaUrl}')),
        const SizedBox(height: 10),
        const Text('It cannot be undone from MarketMind. Delete it on the platform if needed.'),
      ])),
      actions: [TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Publish now'))]));
    if (ok != true) return;
    await _run(p.id, () async {
      final r = await ApiService.instance.publishLive(p.id);
      final link = asStringOrNull(r['permalink']);
      return link == null ? asString(r['message']) : '${asString(r['message'])} $link';
    });
  }

  Future<void> _verifyLive(PostModel p) async {
    await _run(p.id, () async {
      final r = await ApiService.instance.verifyLive(p.id);
      if (asString(r['status']) != 'manual_check_needed') return asString(r['message']);
      if (!mounted) return asString(r['message']);
      final sure = await showDialog<bool>(context: context, builder: (ctx) => AlertDialog(
        title: const Text('Check the account yourself'),
        content: Text('${asString(r['message'])}\n\nOpen your ${p.platform} profile. Confirm ONLY if the post is not there; '
            'otherwise a second copy may be published.'),
        actions: [TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Not now')),
                  FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('It is not there'))]));
      if (sure != true) return 'Nothing changed.';
      final r2 = await ApiService.instance.verifyLive(p.id, userConfirmsNotPublished: true);
      return asString(r2['message']);
    });
  }

  Future<void> addPost() async {
    final approved = posts.where((p) => p.status == 'Approved').toList();
    if (approved.isEmpty) {
      showMessage(context, 'No approved posts to schedule. Approve drafts in AI Content first.');
      return;
    }
    final chosen = await showDialog<PostModel>(context: context, builder: (ctx) => SimpleDialog(
      title: const Text('Schedule an approved post'),
      children: approved.map((p) => SimpleDialogOption(onPressed: () => Navigator.pop(ctx, p),
        child: ListTile(title: Text(p.title), subtitle: Text(p.platform)))).toList()));
    if (chosen != null) await _schedule(chosen);
  }

  Future<void> _dispatchDue() async {
    try {
      final r = await ApiService.instance.dispatchDue();
      if (mounted) showMessage(context, r.isEmpty ? 'No scheduled posts are due yet.' : '${r.length} due post(s) simulated.');
      DataEvents.changed();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
    }
  }

  String _dateTime(DateTime? d) => d == null ? 'No time set' : formatDateTime(d);

  Widget _statusChip(String status) {
    final icon = {'Scheduled': Icons.schedule, 'Simulated': Icons.science_outlined, 'Published': Icons.check_circle,
      'Failed': Icons.error_outline, 'Approved': Icons.thumb_up_alt_outlined}[status] ?? Icons.circle_outlined;
    return Chip(avatar: Icon(icon, size: 16), label: Text(status), visualDensity: VisualDensity.compact);
  }

  @override Widget build(BuildContext context)=>Scaffold(appBar:AppBar(leading: AppMenu.button(), title:const Text('Content Schedule'), actions: [
      IconButton(tooltip: 'Simulate posts that are due', onPressed: _dispatchDue, icon: const Icon(Icons.play_circle_outline))]),
    floatingActionButton:FloatingActionButton.extended(onPressed:addPost,icon:const Icon(Icons.add),label:const Text('Schedule Post')),
    body:RefreshIndicator(onRefresh: _load, child: ListView(padding:const EdgeInsets.all(20),children:[
    Text('Upcoming posts',style:Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight:FontWeight.bold)),const SizedBox(height:8),
    Text(simulationMode
        ? 'Simulation mode: scheduling and "Simulate" never send anything to social platforms. "Published" appears only after a real platform confirms a post.'
        : 'Live publishing is enabled on the server. Posts are still only published after approval.'),
    const SizedBox(height:18),
    if (loading && posts.isEmpty) const LoadingCard(),
    if (error != null) ErrorCard(error: error!, onRetry: _load),
    if (!loading && error == null && posts.isEmpty) const EmptyCard(message: 'No approved posts yet. Approve drafts in AI Content to schedule them.', icon: Icons.calendar_month),
    ...posts.map((p)=>Card(margin:const EdgeInsets.only(bottom:12),child:ListTile(isThreeLine:true,leading:const CircleAvatar(child:Icon(Icons.calendar_month)),
      title:Text(p.title,style:const TextStyle(fontWeight:FontWeight.bold)),
      subtitle:Padding(padding: const EdgeInsets.only(top: 4), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('${p.platform} • ${_dateTime(p.displayTime)}'),
        const SizedBox(height: 4),
        Wrap(spacing: 6, children: [
          _statusChip(p.status),
          if (p.isLive) const Chip(avatar: Icon(Icons.public, size: 16), label: Text('Live on platform'), visualDensity: VisualDensity.compact),
          if (p.liveOutcomeUnknown) const Chip(avatar: Icon(Icons.help_outline, size: 16, color: Colors.orange), label: Text('Outcome unknown: verify'), visualDensity: VisualDensity.compact),
        ]),
        if (p.permalink != null) TextButton.icon(onPressed: () => launchUrl(Uri.parse(p.permalink!), mode: LaunchMode.externalApplication),
            icon: const Icon(Icons.open_in_new, size: 16), label: const Text('Open post')),
      ])),
      trailing: busy.contains(p.id)
        ? const SizedBox(width: 24, height: 24, child: CircularProgressIndicator(strokeWidth: 2))
        : PopupMenuButton<String>(enabled: p.canSchedule || p.canSimulate || p.liveOutcomeUnknown,
            onSelected:(v){
              if (v == 'schedule') { _schedule(p); }
              else if (v == 'simulate') { _simulate(p); }
              else if (v == 'live') { _publishLive(p); }
              else if (v == 'verify') { _verifyLive(p); }
            },
            itemBuilder:(_)=>[
              if (p.canSchedule) const PopupMenuItem(value:'schedule',child:Text('Schedule / reschedule')),
              if (p.canSimulate) const PopupMenuItem(value:'simulate',child:Text('Simulate publish now')),
              if (!simulationMode && p.canPublishLive && connected.containsKey(p.platform))
                PopupMenuItem(value:'live',child:Text('Publish live on ${p.platform}…')),
              if (p.liveOutcomeUnknown) const PopupMenuItem(value:'verify',child:Text('Verify on platform')),
            ])))),
    const SizedBox(height:80),
  ])));
}
