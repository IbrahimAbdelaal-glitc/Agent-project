import 'package:flutter/material.dart';

import '../models/campaign.dart';
import '../models/insights.dart';
import '../models/json_utils.dart';
import '../models/post.dart';
import '../services/api_service.dart';
import '../services/data_events.dart';
import '../widgets/analytics_chart.dart';
import '../widgets/app_menu.dart';
import '../widgets/state_views.dart';

class AnalyticsScreen extends StatefulWidget {
  const AnalyticsScreen({super.key});

  @override
  State<AnalyticsScreen> createState() => _AnalyticsScreenState();
}

class _AnalyticsScreenState extends State<AnalyticsScreen> {
  List<CampaignModel> campaigns = [];
  int? campaignId;
  AnalyticsReport? report;
  bool loading = true;
  bool analyzing = false;
  bool syncing = false;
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
      final list = await ApiService.instance.getCampaigns();
      int? id = campaignId;
      if (!list.any((c) => c.id == id)) id = list.isEmpty ? null : list.first.id;
      final r = id == null ? null : await ApiService.instance.getAnalytics(id);
      if (!mounted) return;
      setState(() { campaigns = list; campaignId = id; report = r; });
    } catch (e) {
      if (mounted) setState(() => error = e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  /// Fetches real comments and metrics from the connected platforms (only for posts published live).
  Future<void> _sync() async {
    final id = campaignId;
    if (id == null || syncing) return;
    setState(() => syncing = true);
    try {
      final r = await ApiService.instance.syncCampaign(id);
      final posts = asList(r['posts']).map(asMap).toList();
      if (!mounted) return;
      if (posts.isEmpty) {
        showMessage(context, asString(r['message'], 'Nothing to fetch.'));
      } else {
        final comments = posts.fold<int>(0, (a, p) => a + asInt(p['comments_new']));
        final errors = posts.where((p) => p['error'] != null).length;
        showMessage(context, 'Fetched real data for ${posts.length} live post(s): $comments new comment(s)'
            '${errors > 0 ? ', $errors post(s) failed (see Settings → connections)' : ''}.');
      }
      DataEvents.changed();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
    } finally {
      if (mounted) setState(() => syncing = false);
    }
  }

  Future<void> _runAnalysis() async {
    final id = campaignId;
    if (id == null || analyzing) return;
    setState(() => analyzing = true);
    try {
      // Tell the user when the first analysis has to wait for the sentiment model to load.
      try {
        final st = await ApiService.instance.sentimentStatus();
        final state = asString(st['state']);
        if (mounted && (state == 'loading' || state == 'not_loaded')) {
          showMessage(context, 'Loading the sentiment model (first analysis after the backend starts). '
              'This can take up to a minute; later analyses are fast.');
        }
      } catch (_) {/* status is informational only; the analysis call reports real errors */}
      final r = await ApiService.instance.runAnalysis(id);
      if (!mounted) return;
      showMessage(context, 'Analysis complete: ${asList(r['recommendations']).length} recommendation(s). See Audience for details.');
      DataEvents.changed();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
    } finally {
      if (mounted) setState(() => analyzing = false);
    }
  }

  Future<void> _addMetrics() async {
    final id = campaignId;
    if (id == null) return;
    List<PostModel> posts;
    try {
      posts = (await ApiService.instance.getPosts(campaignId: id))
          .where((p) => const {'Scheduled', 'Simulated', 'Published', 'Approved'}.contains(p.status))
          .toList();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
      return;
    }
    if (!mounted) return;
    if (posts.isEmpty) {
      showMessage(context, 'No approved or executed posts in this campaign yet.');
      return;
    }
    final fields = ['likes', 'comments', 'shares', 'reach', 'impressions', 'clicks', 'conversions'];
    final controllers = {for (final f in fields) f: TextEditingController(text: '0')};
    int postId = posts.first.id;
    String source = posts.first.status == 'Published' ? 'manual' : 'simulated';
    final formKey = GlobalKey<FormState>();
    final ok = await showDialog<bool>(context: context, builder: (ctx) => StatefulBuilder(builder: (ctx, setD) => AlertDialog(
      title: const Text('Add post metrics'),
      content: SingleChildScrollView(child: Form(key: formKey, child: Column(mainAxisSize: MainAxisSize.min, children: [
        DropdownButtonFormField<int>(initialValue: postId, isExpanded: true, decoration: const InputDecoration(labelText: 'Post'),
          items: posts.map((p) => DropdownMenuItem(value: p.id, child: Text('${p.title} (${p.status})', overflow: TextOverflow.ellipsis))).toList(),
          onChanged: (v) { if (v != null) setD(() => postId = v); }),
        const SizedBox(height: 10),
        DropdownButtonFormField<String>(initialValue: source, decoration: const InputDecoration(labelText: 'Data source',
            helperText: 'Manual = copied from platform insights. Simulated = demo only.'),
          items: const [DropdownMenuItem(value: 'manual', child: Text('Manual (from platform reports)')),
                        DropdownMenuItem(value: 'simulated', child: Text('Simulated (demo)'))],
          onChanged: (v) { if (v != null) setD(() => source = v); }),
        ...fields.map((f) => Padding(padding: const EdgeInsets.only(top: 8), child: TextFormField(controller: controllers[f],
          keyboardType: TextInputType.number, decoration: InputDecoration(labelText: f[0].toUpperCase() + f.substring(1)),
          validator: (v) => (int.tryParse(v ?? '') ?? -1) >= 0 ? null : 'Whole number ≥ 0'))),
      ]))),
      actions: [TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
                FilledButton(onPressed: () { if (formKey.currentState?.validate() ?? false) Navigator.pop(ctx, true); }, child: const Text('Save'))])));
    final values = {for (final f in fields) f: int.tryParse(controllers[f]!.text) ?? 0};
    disposeAfterDialog(controllers.values.toList());
    if (ok != true) return;
    try {
      await ApiService.instance.importMetrics(id, source, [PostMetricsInput(postId: postId, likes: values['likes']!,
        comments: values['comments']!, shares: values['shares']!, reach: values['reach']!, impressions: values['impressions']!,
        clicks: values['clicks']!, conversions: values['conversions']!)]);
      if (mounted) showMessage(context, 'Metrics saved ($source).');
      DataEvents.changed();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
    }
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final r = report;
    final k = r?.kpis ?? const {};
    // null = the platform does not provide the inputs: shown as Unavailable, never as 0.
    String pct(dynamic v) => v == null ? 'Unavailable' : '${asDouble(v)}%';
    final chartPosts = (r?.perPost ?? const <Map<String, dynamic>>[]).where((p) => p['engagement_rate'] != null).toList();
    final unavailable = asStringList(r?.performance['unavailable_metrics']);

    return Scaffold(
      appBar: AppBar(leading: AppMenu.button(), title: const Text('Analytics'), actions: [
        IconButton(tooltip: 'Add metrics', onPressed: campaignId == null ? null : _addMetrics, icon: const Icon(Icons.add_chart)),
      ]),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            Text('Performance overview',
                style: Theme.of(context).textTheme.headlineSmall?.copyWith(
                  fontWeight: FontWeight.bold,
                )),
            const SizedBox(height: 8),
            const Text('Understand how your content is performing.'),
            const SizedBox(height: 16),
            if (loading && campaigns.isEmpty) const LoadingCard(),
            if (error != null) ErrorCard(error: error!, onRetry: _load),
            if (!loading && error == null && campaigns.isEmpty)
              const EmptyCard(message: 'No campaigns yet.', icon: Icons.bar_chart_rounded),
            if (campaigns.isNotEmpty) ...[
              CampaignPicker(campaigns: campaigns, selectedId: campaignId,
                  onChanged: (v) { setState(() => campaignId = v); _load(); }),
              const SizedBox(height: 12),
              Row(children: [
                DataLabelChip(r?.dataLabel ?? 'unavailable'),
                const Spacer(),
                OutlinedButton.icon(
                  onPressed: syncing ? null : _sync,
                  icon: syncing ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.cloud_download_outlined),
                  label: const Text('Fetch real data'),
                ),
                const SizedBox(width: 8),
                FilledButton.tonalIcon(
                  onPressed: analyzing ? null : _runAnalysis,
                  icon: analyzing ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)) : const Icon(Icons.insights),
                  label: const Text('Run analysis'),
                ),
              ]),
              const SizedBox(height: 12),
            ],
            if (r != null && !r.hasPerformance)
              EmptyCard(message: '${asString(r.performance['reason'], 'No performance data yet.')} '
                  'Use "Add metrics" after posts run.', icon: Icons.hourglass_empty),
            if (r != null && r.hasPerformance) ...[
              LayoutBuilder(
                builder: (context, constraints) {
                  final count = constraints.maxWidth > 600 ? 4 : 2;
                  final width = (constraints.maxWidth - (count - 1) * 12) / count;
                  final metrics = [
                    ('Reach', k['total_reach'] == null ? 'Unavailable' : formatCompact(asInt(k['total_reach'])), Icons.visibility_outlined),
                    ('Engagement rate', pct(k['campaign_engagement_rate']), Icons.favorite_outline),
                    ('Click-through rate', pct(k['campaign_ctr']), Icons.ads_click),
                    ('Conversion rate', pct(k['campaign_conversion_rate']), Icons.shopping_cart_checkout),
                  ];

                  return Wrap(
                    spacing: 12,
                    runSpacing: 12,
                    children: metrics.map((metric) {
                      return SizedBox(
                        width: width,
                        child: Card(
                          child: Padding(
                            padding: const EdgeInsets.all(14),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Icon(metric.$3, color: colors.primary),
                                const SizedBox(height: 12),
                                Text(metric.$2,
                                    style: const TextStyle(
                                        fontSize: 21,
                                        fontWeight: FontWeight.bold)),
                                const SizedBox(height: 4),
                                Text(metric.$1),
                              ],
                            ),
                          ),
                        ),
                      );
                    }).toList(),
                  );
                },
              ),
              if (unavailable.isNotEmpty) Padding(padding: const EdgeInsets.only(top: 12), child: Text(
                  'Not provided by the platform API: ${unavailable.join(', ')}. KPIs that need them are shown as Unavailable.',
                  style: Theme.of(context).textTheme.bodySmall)),
              const SizedBox(height: 24),
              if (chartPosts.isNotEmpty) AnalyticsChart(
                title: 'Engagement rate by post (%)',
                values: chartPosts.map((p) => asDouble(p['engagement_rate'])).toList(),
                labels: chartPosts.map((p) => 'P${asInt(p['post_id'])}').toList(),
              ),
              const SizedBox(height: 20),
              Text('KPIs vs targets', style: Theme.of(context).textTheme.titleLarge?.copyWith(fontWeight: FontWeight.bold)),
              const SizedBox(height: 10),
              Card(child: Column(children: r.kpiComparison.map((c) => ListTile(
                leading: Icon(asBool(c['met']) ? Icons.check_circle_outline : Icons.trending_down,
                    color: asBool(c['met']) ? Colors.green : colors.error),
                title: Text('${asString(c['metric']).replaceAll('_', ' ')}: ${asDouble(c['actual'])}% (target ${asDouble(c['target'])}%)'),
                subtitle: Text(asString(c['target_basis'])),
              )).toList())),
              const SizedBox(height: 20),
              Card(
                child: ListTile(
                  leading: Icon(Icons.lightbulb_outline, color: colors.primary),
                  title: Text('Performance insight • ${asString(k['performance_status'])}'),
                  subtitle: Text(r.insights.join('\n')),
                ),
              ),
              if (r.hasSentiment) ...[
                const SizedBox(height: 12),
                Card(
                  child: ListTile(
                    leading: Icon(Icons.mood_outlined, color: colors.primary),
                    title: Text('Audience sentiment: '
                        '${asDouble(asMap(r.sentiment['percentages'])['positive'])}% positive • '
                        '${asDouble(asMap(r.sentiment['percentages'])['neutral'])}% neutral • '
                        '${asDouble(asMap(r.sentiment['percentages'])['negative'])}% negative'),
                    subtitle: Text('${asInt(r.sentiment['analyzed'])} confident predictions, '
                        '${asInt(r.sentiment['uncertain'])} uncertain • model-generated '
                        '(${asString(r.audience['engine'])}) on ${asString(r.audience['data_label'])} comments. Details in Audience.'),
                  ),
                ),
              ],
              const SizedBox(height: 12),
              Text(
                'Engagement rate = ${r.formulas['engagement_rate'] ?? ''}. CTR = ${r.formulas['ctr'] ?? ''}. '
                'Conversion rate = ${r.formulas['conversion_rate'] ?? ''}.'
                '${asInt(r.performance['simulated_posts_excluded']) > 0 ? ' Simulated rows are excluded because real/manual data exists.' : ''}',
                style: Theme.of(context).textTheme.bodySmall,
              ),
            ],
            const SizedBox(height: 24),
          ],
        ),
      ),
    );
  }
}
