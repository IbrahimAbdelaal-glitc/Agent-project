import 'package:flutter/material.dart';

import '../models/campaign.dart';
import '../models/insights.dart';
import '../models/json_utils.dart';
import '../services/api_service.dart';
import '../services/data_events.dart';
import '../widgets/app_menu.dart';
import '../widgets/state_views.dart';

class AudienceInsightsScreen extends StatefulWidget {
  const AudienceInsightsScreen({super.key});

  @override
  State<AudienceInsightsScreen> createState() => _AudienceInsightsScreenState();
}

class _AudienceInsightsScreenState extends State<AudienceInsightsScreen> {
  List<CampaignModel> campaigns = [];
  int? campaignId;
  AnalyticsReport? report;
  List<Recommendation> recommendations = [];
  bool loading = true;
  Object? error;
  final Set<int> deciding = {};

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
      final list = await ApiService.instance.getCampaigns();
      int? id = campaignId;
      if (!list.any((c) => c.id == id)) id = list.isEmpty ? null : list.first.id;
      AnalyticsReport? r;
      List<Recommendation> recs = [];
      if (id != null) {
        final results = await Future.wait([ApiService.instance.getAnalytics(id), ApiService.instance.getRecommendations(id)]);
        r = results[0] as AnalyticsReport;
        recs = results[1] as List<Recommendation>;
      }
      if (!mounted) return;
      setState(() { campaigns = list; campaignId = id; report = r; recommendations = recs; });
    } catch (e) {
      if (mounted) setState(() => error = e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  Future<void> _addComments() async {
    final id = campaignId;
    if (id == null) return;
    final controller = TextEditingController();
    String source = 'manual';
    final ok = await showDialog<bool>(context: context, builder: (ctx) => StatefulBuilder(builder: (ctx, setD) => AlertDialog(
      title: const Text('Add audience comments'),
      content: SingleChildScrollView(child: Column(mainAxisSize: MainAxisSize.min, children: [
        TextField(controller: controller, maxLines: 8, decoration: const InputDecoration(
            labelText: 'One comment per line', alignLabelWithHint: true)),
        const SizedBox(height: 10),
        DropdownButtonFormField<String>(initialValue: source, decoration: const InputDecoration(labelText: 'Data source'),
          items: const [DropdownMenuItem(value: 'manual', child: Text('Manual (copied from the platform)')),
                        DropdownMenuItem(value: 'simulated', child: Text('Simulated (demo)'))],
          onChanged: (v) { if (v != null) setD(() => source = v); }),
      ])),
      actions: [TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save'))])));
    final lines = controller.text.split('\n').map((l) => l.trim()).where((l) => l.isNotEmpty).toList();
    disposeAfterDialog([controller]);
    if (ok != true || lines.isEmpty) return;
    try {
      await ApiService.instance.importComments(id, source, lines);
      if (mounted) showMessage(context, '${lines.length} comment(s) saved. Run analysis in Analytics to update recommendations.');
      DataEvents.changed();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
    }
  }

  Future<void> _decide(Recommendation rec, String status) async {
    if (deciding.contains(rec.id)) return;
    setState(() => deciding.add(rec.id));
    try {
      await ApiService.instance.decideRecommendation(rec.id, status);
      await _load();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
    } finally {
      if (mounted) setState(() => deciding.remove(rec.id));
    }
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final r = report;
    final aud = r?.audience ?? const <String, dynamic>{};
    final s = r?.sentiment ?? const <String, dynamic>{};
    final pct = asMap(s['percentages']);
    final titleStyle = Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.bold);

    return Scaffold(
      appBar: AppBar(leading: AppMenu.button(), title: const Text('Audience Insights'), actions: [
        IconButton(tooltip: 'Add comments', onPressed: campaignId == null ? null : _addComments, icon: const Icon(Icons.add_comment_outlined)),
      ]),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            Text(
              'Know your audience',
              style: Theme.of(
                context,
              ).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 8),
            const Text(
              'Sentiment from the team\'s model, recurring topics from comments, and Agent 4\'s recommendations.',
            ),
            const SizedBox(height: 20),
            if (loading && campaigns.isEmpty) const LoadingCard(),
            if (error != null) ErrorCard(error: error!, onRetry: _load),
            if (!loading && error == null && campaigns.isEmpty)
              const EmptyCard(message: 'No campaigns yet.', icon: Icons.groups_outlined),
            if (campaigns.isNotEmpty)
              CampaignPicker(campaigns: campaigns, selectedId: campaignId,
                  onChanged: (v) { setState(() => campaignId = v); _load(); }),
            const SizedBox(height: 20),
            if (r != null && !r.hasSentiment)
              EmptyCard(message: asString(aud['reason'], 'No audience comments yet. Use the + button to add comments.'),
                  icon: Icons.chat_bubble_outline),
            if (r != null && r.hasSentiment) ...[
              Row(
                children: [
                  Expanded(
                    child: _statCard(
                      context,
                      'Comments analyzed',
                      '${asInt(s['analyzed'])} / ${asInt(s['total'])}',
                      Icons.forum_outlined,
                    ),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: _statCard(
                      context,
                      'Positive share',
                      pct['positive'] == null ? '—' : '${asDouble(pct['positive'])}%',
                      Icons.mood_outlined,
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 18),
              Card(
                child: ListTile(
                  leading: Icon(Icons.mood_outlined, color: colors.primary),
                  title: const Text('Audience Sentiment'),
                  subtitle: Text('${asString(s['summary'])}'
                      '\nModel-generated by ${asString(aud['engine'], 'sentiment model')}'
                      '${asMap(s['language_distribution']).isEmpty ? '' : ' • languages: ${asMap(s['language_distribution']).entries.map((e) => '${e.key} ${e.value}').join(', ')}'}'
                      '${asInt(s['uncertain']) > 0 ? '\n${asInt(s['uncertain'])} uncertain prediction(s) not counted.' : ''}'
                      '${asInt(s['unsupported']) > 0 ? '\n${asInt(s['unsupported'])} comment(s) unsupported.' : ''}'
                      '${aud['valid_for_decisions'] == true ? '' : '\nNot used for recommendations: ${asString(aud['validity_reason'])}'}'),
                  trailing: DataLabelChip(asString(aud['data_label'])),
                  isThreeLine: true,
                ),
              ),
              const SizedBox(height: 12),
              ...[('Positive', pct['positive'], Icons.sentiment_satisfied_alt),
                  ('Neutral', pct['neutral'], Icons.sentiment_neutral),
                  ('Negative', pct['negative'], Icons.sentiment_dissatisfied)].map((item) => Card(
                margin: const EdgeInsets.only(bottom: 12),
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    children: [
                      Row(
                        children: [
                          Icon(item.$3, color: colors.primary),
                          const SizedBox(width: 12),
                          Expanded(child: Text(item.$1)),
                          Text(item.$1 == 'Neutral' && s['neutral_supported'] != true
                              ? 'Not supported by model'
                              : (item.$2 == null ? '—' : '${asDouble(item.$2)}%')),
                        ],
                      ),
                      const SizedBox(height: 12),
                      LinearProgressIndicator(
                        value: item.$2 == null ? 0.0 : asDouble(item.$2) / 100,
                        minHeight: 7,
                        borderRadius: BorderRadius.circular(10),
                        backgroundColor: colors.primary.withValues(alpha: 0.10),
                      ),
                    ],
                  ),
                ),
              )),
              const SizedBox(height: 12),
              Text('Recurring topics', style: titleStyle),
              const SizedBox(height: 12),
              _termsCard(context, 'Mentioned most', asList(aud['recurring_topics'])),
              _termsCard(context, 'In negative comments', asList(aud['complaint_terms'])),
              _termsCard(context, 'In positive comments', asList(aud['praise_terms'])),
              if (asList(aud['questions']).isNotEmpty)
                Card(child: ListTile(leading: const Icon(Icons.help_outline), title: const Text('Audience questions'),
                    subtitle: Text(asStringList(aud['questions']).take(5).join('\n')))),
            ],
            const SizedBox(height: 12),
            Text(
              'Posting times',
              style: titleStyle,
            ),
            const SizedBox(height: 12),
            if (r == null || r.byHour.length < 2)
              const EmptyCard(message: 'Not enough posts at different hours to compare yet.', icon: Icons.schedule)
            else
              Card(
                child: Column(
                  children: r.byHour.map((h) => ListTile(
                    leading: const Icon(Icons.schedule),
                    title: Text('${asInt(h['group']).toString().padLeft(2, '0')}:00 UTC'),
                    subtitle: Text('${asInt(h['posts'])} post(s)'),
                    trailing: Text('${asDouble(h['avg_engagement_rate'])}% avg engagement'),
                  )).toList(),
                ),
              ),
            const SizedBox(height: 24),
            Text('Recommendations (Agent 4)', style: titleStyle),
            const SizedBox(height: 12),
            if (recommendations.isEmpty)
              const EmptyCard(message: 'No recommendations yet. Run analysis from the Analytics screen.', icon: Icons.tips_and_updates_outlined),
            ...recommendations.map((rec) => Card(
              margin: const EdgeInsets.only(bottom: 12),
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Row(children: [
                    Expanded(child: Text(rec.action, style: const TextStyle(fontWeight: FontWeight.bold))),
                    Chip(label: Text(rec.priority), visualDensity: VisualDensity.compact),
                  ]),
                  const SizedBox(height: 6),
                  Text(rec.explanation ?? rec.reasoning),
                  const SizedBox(height: 6),
                  ...rec.evidence.take(4).map((e) => Text(
                      '• ${asString(e['metric'])}: ${asString(e['value'])}${e['target'] != null ? ' (target ${asString(e['target'])})' : ''}',
                      style: Theme.of(context).textTheme.bodySmall)),
                  const SizedBox(height: 6),
                  Text('${rec.expectedImpact} • confidence: ${rec.confidence}', style: Theme.of(context).textTheme.bodySmall),
                  if (rec.limitations.isNotEmpty)
                    Text(rec.limitations.join(' '), style: Theme.of(context).textTheme.bodySmall?.copyWith(fontStyle: FontStyle.italic)),
                  const SizedBox(height: 8),
                  if (rec.status == 'proposed')
                    Wrap(spacing: 8, children: [
                      FilledButton.tonal(onPressed: deciding.contains(rec.id) ? null : () => _decide(rec, 'accepted'), child: const Text('Accept')),
                      TextButton(onPressed: deciding.contains(rec.id) ? null : () => _decide(rec, 'dismissed'), child: const Text('Dismiss')),
                    ])
                  else
                    Chip(label: Text(rec.status)),
                ]),
              ),
            )),
            const SizedBox(height: 16),
            Text(
              asStringList(aud['limitations']).join(' '),
              style: Theme.of(context).textTheme.bodySmall,
            ),
          ],
        ),
      ),
    );
  }

  Widget _termsCard(BuildContext context, String title, List<dynamic> terms) {
    if (terms.isEmpty) return const SizedBox.shrink();
    return Card(
      margin: const EdgeInsets.only(bottom: 12),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title, style: const TextStyle(fontWeight: FontWeight.w600)),
          const SizedBox(height: 8),
          Wrap(spacing: 8, runSpacing: 8, children: terms.map((t) {
            final m = asMap(t);
            return Chip(label: Text('${asString(m['term'])} (${asInt(m['comments'])})'));
          }).toList()),
        ]),
      ),
    );
  }

  Widget _statCard(
    BuildContext context,
    String title,
    String value,
    IconData icon,
  ) {
    final colors = Theme.of(context).colorScheme;

    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, color: colors.primary),
            const SizedBox(height: 12),
            Text(
              value,
              style: const TextStyle(fontSize: 22, fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 4),
            Text(title),
          ],
        ),
      ),
    );
  }
}
