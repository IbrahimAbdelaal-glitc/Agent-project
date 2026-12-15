import 'package:flutter/material.dart';

import '../models/campaign.dart';
import '../models/json_utils.dart';
import '../services/api_service.dart';
import '../services/data_events.dart';
import '../widgets/app_menu.dart';
import '../widgets/state_views.dart';

class CampaignsScreen extends StatefulWidget {
  const CampaignsScreen({super.key});
  @override
  State<CampaignsScreen> createState() => _CampaignsScreenState();
}

class _CampaignsScreenState extends State<CampaignsScreen> {
  static const platforms = ['Instagram', 'Facebook', 'TikTok'];
  static const goals = ['Sales', 'Brand Awareness', 'Engagement'];

  List<CampaignModel> campaigns = [];
  bool loading = true;
  bool creating = false;
  Object? error;

  @override
  void initState() {
    super.initState();
    DataEvents.version.addListener(_load);
    _load();
  }

  @override
  void dispose() {
    DataEvents.version.removeListener(_load);
    super.dispose();
  }

  Future<void> _load() async {
    setState(() { loading = true; error = null; });
    try {
      final data = await ApiService.instance.getCampaigns();
      if (mounted) setState(() => campaigns = data);
    } catch (e) {
      if (mounted) setState(() => error = e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> addCampaign() async {
    if (creating) return;
    final name = TextEditingController(); final productName = TextEditingController();
    final productType = TextEditingController(); final description = TextEditingController();
    final country = TextEditingController(); final budget = TextEditingController();
    final objective = TextEditingController(); final duration = TextEditingController(text: '28');
    final formKey = GlobalKey<FormState>();
    String platform = 'Instagram'; String goal = 'Sales';
    String? req(String? v) => (v == null || v.trim().isEmpty) ? 'Required' : null;
    final brief = await showDialog<CampaignBrief>(context: context, builder: (dialogContext) => StatefulBuilder(builder: (context, setDialogState) => AlertDialog(
      title: const Text('New Campaign'), content: SingleChildScrollView(child: Form(key: formKey, child: Column(mainAxisSize: MainAxisSize.min, children: [
        TextFormField(controller: name, validator: req, decoration: const InputDecoration(labelText: 'Campaign name')),
        const SizedBox(height: 10), TextFormField(controller: productName, validator: req, decoration: const InputDecoration(labelText: 'Product / service name')),
        const SizedBox(height: 10), TextFormField(controller: productType, validator: req, decoration: const InputDecoration(labelText: 'Product type', hintText: 'e.g. Clothing, Skincare, Course')),
        const SizedBox(height: 10), TextFormField(controller: description, validator: req, maxLines: 2, decoration: const InputDecoration(labelText: 'Product description')),
        const SizedBox(height: 10), TextFormField(controller: country, validator: req, decoration: const InputDecoration(labelText: 'Target country')),
        const SizedBox(height: 10), DropdownButtonFormField<String>(initialValue: platform, decoration: const InputDecoration(labelText: 'Platform', helperText: 'Supported: Instagram, Facebook and TikTok'), items: platforms.map((v)=>DropdownMenuItem(value:v,child:Text(v))).toList(), onChanged:(v){if(v!=null)setDialogState(()=>platform=v);}),
        const SizedBox(height: 10), DropdownButtonFormField<String>(initialValue: goal, decoration: const InputDecoration(labelText: 'Campaign goal'), items: goals.map((v)=>DropdownMenuItem(value:v,child:Text(v))).toList(), onChanged:(v){if(v!=null)setDialogState(()=>goal=v);}),
        const SizedBox(height: 10), TextFormField(controller: objective, decoration: const InputDecoration(labelText: 'Campaign objective (optional)')),
        const SizedBox(height: 10), TextFormField(controller: budget, validator: (v) => (double.tryParse(v ?? '') ?? 0) > 0 ? null : 'Enter a budget above 0', keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Budget (USD)')),
        const SizedBox(height: 10), TextFormField(controller: duration, validator: (v) { final d = int.tryParse(v ?? ''); return (d != null && d >= 7 && d <= 365) ? null : '7 to 365 days'; }, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Duration (days)')),
      ]))), actions: [TextButton(onPressed:()=>Navigator.pop(dialogContext), child: const Text('Cancel')), FilledButton(onPressed:(){
        if (!(formKey.currentState?.validate() ?? false)) return;
        Navigator.pop(dialogContext, CampaignBrief(name: name.text.trim(), productName: productName.text.trim(), productType: productType.text.trim(),
          productDescription: description.text.trim(), country: country.text.trim(), platform: platform, goal: goal,
          budget: double.parse(budget.text), durationDays: int.parse(duration.text), objective: objective.text.trim()));
      }, child: const Text('Create'))],
    )));
    disposeAfterDialog([name, productName, productType, description, country, budget, objective, duration]);
    if (brief == null || !mounted) return;

    setState(() => creating = true);
    try {
      final detail = await ApiService.instance.createCampaign(brief);
      if (!mounted) return;
      DataEvents.changed();
      showMessage(context, 'Strategy and ${detail.postsJson.length} drafts are ready. Next step: open AI Content '
          'and approve or reject the drafts. The workflow waits for your approval before anything runs.');
      _showDetails(detail.campaign.id);
    } catch (e) {
      if (mounted) showMessage(context, 'Could not create the campaign: $e');
    } finally {
      if (mounted) setState(() => creating = false);
    }
  }

  Future<void> _changeStatus(CampaignModel c, String status) async {
    try {
      await ApiService.instance.updateCampaignStatus(c.id, status);
      DataEvents.changed();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
    }
  }

  Future<void> _delete(CampaignModel c) async {
    final ok = await showDialog<bool>(context: context, builder: (ctx) => AlertDialog(
      title: const Text('Delete campaign?'),
      content: Text('"${c.name}" and all its posts, analytics and recommendations will be permanently deleted.'),
      actions: [TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Delete'))]));
    if (ok != true) return;
    try {
      await ApiService.instance.deleteCampaign(c.id);
      DataEvents.changed();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
    }
  }

  void _showDetails(int id) {
    // Created once per sheet: a future created inside the builder would re-request the campaign
    // (and show the spinner again) every time the sheet is dragged or rebuilt.
    final detailFuture = ApiService.instance.getCampaign(id);
    showModalBottomSheet<void>(context: context, isScrollControlled: true, showDragHandle: true,
      builder: (ctx) => DraggableScrollableSheet(expand: false, initialChildSize: 0.85, builder: (ctx, scroll) =>
        FutureBuilder<CampaignDetail>(future: detailFuture, builder: (ctx, snap) {
          if (snap.hasError) return Padding(padding: const EdgeInsets.all(20), child: ErrorCard(error: snap.error!));
          if (!snap.hasData) return const Padding(padding: EdgeInsets.all(20), child: LoadingCard(message: 'Loading campaign…'));
          return _detailsView(snap.data!, scroll);
        })));
  }

  Widget _detailsView(CampaignDetail d, ScrollController scroll) {
    final s = d.strategy ?? {};
    final title = Theme.of(context).textTheme.titleMedium?.copyWith(fontWeight: FontWeight.bold);
    return ListView(controller: scroll, padding: const EdgeInsets.fromLTRB(20, 0, 20, 30), children: [
      Text(d.campaign.name, style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.bold)),
      const SizedBox(height: 6), Text('${d.campaign.platform} • ${d.campaign.goal ?? ''} • ${d.campaign.workflowLabel}'),
      const SizedBox(height: 16),
      if (d.campaign.awaitingApproval) ...[
        Card(color: Theme.of(context).colorScheme.secondaryContainer, child: const ListTile(
          leading: Icon(Icons.rate_review_outlined),
          title: Text('Waiting for your approval'),
          subtitle: Text('Agent 1 has finished. Open AI Content to approve or reject the drafts; '
              'execution (simulation), metrics and analysis continue after that.'))),
        const SizedBox(height: 12),
      ],
      if (s.isEmpty) const EmptyCard(message: 'No strategy generated yet.'),
      if (s.isNotEmpty) ...[
        Text('Strategy (Agent 1)', style: title), const SizedBox(height: 8),
        Card(child: Padding(padding: const EdgeInsets.all(16), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          _detail('Target audience', asString(s['target_audience'])),
          _detail('Positioning', asString(s['positioning'])),
          _detail('Key messages', asStringList(s['key_messages']).join('\n')),
          _detail('Formats', asStringList(s['platform_formats']).join(', ')),
          _detail('KPIs', asStringList(s['kpis']).join(', ')),
          _detail('Duration', '${asInt(s['campaign_duration_days'])} days'),
        ]))),
        const SizedBox(height: 12), Text('KPI targets', style: title), const SizedBox(height: 8),
        Card(child: Column(children: asList(s['kpi_targets']).map((t) { final m = asMap(t); return ListTile(dense: true,
          title: Text('${asString(m['metric']).replaceAll('_', ' ')}: ${asDouble(m['target'])}${asString(m['unit'])}'),
          subtitle: Text(asString(m['basis']))); }).toList())),
        const SizedBox(height: 12), Text('Budget allocation', style: title), const SizedBox(height: 8),
        Card(child: Column(children: asMap(s['budget_allocation']).entries.map((e) => ListTile(dense: true,
          title: Text(e.key), trailing: Text('\$${asDouble(e.value).toStringAsFixed(2)}'))).toList())),
        const SizedBox(height: 12), Text('Content calendar', style: title), const SizedBox(height: 8),
        Card(child: Column(children: asList(s['content_calendar']).map((c) { final m = asMap(c); final at = asDate(m['suggested_publish_time']);
          return ListTile(dense: true, leading: CircleAvatar(child: Text('${asInt(m['week'])}')),
            title: Text(asString(m['content_topic'])), subtitle: Text('${asString(m['content_format'])}${at == null ? '' : ' • ${formatDateTime(at)}'}')); }).toList())),
      ],
      const SizedBox(height: 12), Text('Posts', style: title), const SizedBox(height: 8),
      Card(child: Column(children: d.postsJson.map((p) { final m = asMap(p);
        return ListTile(dense: true, title: Text(asString(m['caption']), maxLines: 2, overflow: TextOverflow.ellipsis),
          trailing: Chip(label: Text(asString(m['status'])))); }).toList())),
      if ((d.workflow?['errors'] as List?)?.isNotEmpty ?? false) ...[
        const SizedBox(height: 12),
        ErrorCard(error: asMap(asList(d.workflow!['errors']).last)['message'] ?? 'Workflow error'),
      ],
    ]);
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    appBar: AppBar(leading: AppMenu.button(), title: const Text('Campaigns')),
    floatingActionButton: FloatingActionButton.extended(onPressed: creating ? null : addCampaign,
      icon: creating ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.add),
      label: Text(creating ? 'Generating…' : 'New Campaign')),
    body: RefreshIndicator(onRefresh: _load, child: ListView(padding: const EdgeInsets.all(20), children: [
      Text('Manage your campaigns', style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.bold)),
      const SizedBox(height: 8), const Text('Each campaign includes an objective, duration, and lifecycle status. Creating one generates a strategy and draft posts for your review.'), const SizedBox(height: 20),
      if (creating) const Padding(padding: EdgeInsets.only(bottom: 14), child: LoadingCard(message: 'Agent 1 is building the strategy and drafting posts…')),
      if (loading && campaigns.isEmpty) const LoadingCard(),
      if (error != null) ErrorCard(error: error!, onRetry: _load),
      if (!loading && error == null && campaigns.isEmpty) const EmptyCard(message: 'No campaigns yet. Tap "New Campaign" to create one.', icon: Icons.campaign_outlined),
      ...campaigns.map((c) => Card(margin: const EdgeInsets.only(bottom:14), child: InkWell(borderRadius: BorderRadius.circular(18), onTap: () => _showDetails(c.id), child: Padding(padding: const EdgeInsets.all(16), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [const CircleAvatar(child: Icon(Icons.campaign)), const SizedBox(width:12), Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(c.name,style: const TextStyle(fontWeight:FontWeight.bold)), Text(c.platform)])),
          PopupMenuButton<String>(initialValue:c.status, onSelected:(v)=>_changeStatus(c, v), itemBuilder:(_)=>['Active','Paused','Completed'].map((v)=>PopupMenuItem(value:v,child:Text(v))).toList(), child: Chip(label:Text(c.status)))]),
        const Divider(height:24), _detail('Campaign objective', c.objective ?? c.goal ?? 'Not specified'), _detail('Duration', c.durationDays == null ? '—' : '${c.durationDays} days'), _detail('Budget', '\$${c.budget.toStringAsFixed(2)}'),
        _detail('Workflow', c.workflowLabel),
        if (c.postCounts.isNotEmpty) _detail('Posts', c.postCounts.entries.map((e) => '${e.value} ${e.key}').join(', ')),
        Align(alignment:Alignment.centerRight, child: IconButton(tooltip:'Delete campaign', onPressed:()=>_delete(c), icon:const Icon(Icons.delete_outline))),
      ]))))), const SizedBox(height:80),
    ])),
  );
  Widget _detail(String label, String value) => Padding(padding: const EdgeInsets.only(bottom:8), child: Row(crossAxisAlignment:CrossAxisAlignment.start, children:[SizedBox(width:150,child:Text(label)), Expanded(child:Text(value,style:const TextStyle(fontWeight:FontWeight.w600)))]));
}
