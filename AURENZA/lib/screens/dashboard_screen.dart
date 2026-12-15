import 'package:flutter/material.dart';

import '../models/campaign.dart';
import '../models/insights.dart';
import '../models/json_utils.dart';
import '../models/post.dart';
import '../services/api_service.dart';
import '../services/data_events.dart';
import '../widgets/app_menu.dart';
import '../widgets/state_views.dart';

class DashboardScreen extends StatefulWidget {
  final ValueChanged<int> onNavigate;

  const DashboardScreen({
    super.key,
    required this.onNavigate,
  });

  @override
  State<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends State<DashboardScreen> {
  DashboardSummary? summary;
  Object? error;
  bool loading = true;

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
    setState(() {
      loading = true;
      error = null;
    });
    try {
      final data = await ApiService.instance.getDashboard();
      if (!mounted) return;
      setState(() => summary = data);
    } catch (e) {
      if (!mounted) return;
      setState(() => error = e);
    } finally {
      if (mounted) setState(() => loading = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final s = summary;

    return Scaffold(
      appBar: AppBar(
        leading: AppMenu.button(),
        title: const Text(
          'AURENZA',
          style: TextStyle(fontWeight: FontWeight.bold),
        ),
        actions: [
          IconButton(
            tooltip: 'Notifications',
            onPressed: () {
              final pending = s?.pendingApproval ?? 0;
              if (pending > 0) widget.onNavigate(2); // AI Content: where drafts are approved
              showMessage(context, pending > 0 ? '$pending post(s) are waiting for your review in AI Content.' : 'You are all caught up!');
            },
            icon: Badge(
              isLabelVisible: (s?.pendingApproval ?? 0) > 0,
              label: Text('${s?.pendingApproval ?? 0}'),
              child: const Icon(Icons.notifications_none_rounded),
            ),
          ),
          const Padding(
            padding: EdgeInsets.only(right: 16),
            child: CircleAvatar(
              child: Icon(Icons.person_outline_rounded),
            ),
          ),
        ],
      ),
      body: RefreshIndicator(
        onRefresh: _load,
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            Text(
              'Welcome back!',
              style: Theme.of(context)
                  .textTheme
                  .headlineMedium
                  ?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 8),
            Text(
              s == null
                  ? 'Here is your marketing workspace.'
                  : 'Here is your marketing workspace. Performance: ${s.dataLabelText}. '
                      'Execution mode: ${s.executionMode}.',
            ),
            const SizedBox(height: 24),
            if (loading && s == null) const LoadingCard(message: 'Loading your workspace…'),
            if (error != null) ErrorCard(error: error!, onRetry: _load),
            if (s != null)
              LayoutBuilder(
                builder: (context, constraints) {
                  final columns = constraints.maxWidth > 700 ? 4 : 2;
                  final width =
                      (constraints.maxWidth - (columns - 1) * 12) /
                          columns;
                  final perfLabel = s.dataLabelText;

                  final stats = [
                    (
                      'Total Reach',
                      !s.hasPerformanceData ? '—' : (s.reach == null ? 'Unavailable' : formatCompact(s.reach!)),
                      perfLabel,
                      Icons.visibility_outlined,
                    ),
                    (
                      'Engagement Rate',
                      s.engagementRate == null ? '—' : '${s.engagementRate}%',
                      perfLabel,
                      Icons.favorite_outline,
                    ),
                    (
                      'Pending Approval',
                      '${s.pendingApproval}',
                      'Posts to review',
                      Icons.fact_check_outlined,
                    ),
                    (
                      'Active Campaigns',
                      '${s.campaignsByStatus['Active'] ?? 0}',
                      '${s.campaignsTotal} total',
                      Icons.campaign_outlined,
                    ),
                  ];

                  return Wrap(
                    spacing: 12,
                    runSpacing: 12,
                    children: stats.map((stat) {
                      return SizedBox(
                        width: width,
                        child: Card(
                          child: Padding(
                            padding: const EdgeInsets.all(16),
                            child: Column(
                              crossAxisAlignment:
                                  CrossAxisAlignment.start,
                              children: [
                                Icon(
                                  stat.$4,
                                  color: colors.primary,
                                  size: 25,
                                ),
                                const SizedBox(height: 14),
                                Text(
                                  stat.$2,
                                  style: const TextStyle(
                                    fontSize: 23,
                                    fontWeight: FontWeight.bold,
                                  ),
                                ),
                                const SizedBox(height: 5),
                                Text(stat.$1),
                                const SizedBox(height: 8),
                                Text(
                                  stat.$3,
                                  style: TextStyle(
                                    color: stat.$3.contains('imulated') ? Colors.orange.shade400 : Colors.green.shade400,
                                    fontSize: 12,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                      );
                    }).toList(),
                  );
                },
              ),
            const SizedBox(height: 28),
            Text(
              'Quick Actions',
              style: Theme.of(context)
                  .textTheme
                  .titleLarge
                  ?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 14),
            Wrap(
              spacing: 12,
              runSpacing: 12,
              children: [
                _actionCard(
                  context,
                  'Review Content',
                  Icons.auto_awesome,
                  2,
                ),
                _actionCard(
                  context,
                  'New Campaign',
                  Icons.campaign_outlined,
                  1,
                ),
                _actionCard(
                  context,
                  'Schedule Post',
                  Icons.calendar_month_outlined,
                  3,
                ),
                _actionCard(
                  context,
                  'View Analytics',
                  Icons.bar_chart_rounded,
                  4,
                ),
              ],
            ),
            const SizedBox(height: 28),
            Text(
              'Recent Activity',
              style: Theme.of(context)
                  .textTheme
                  .titleLarge
                  ?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 12),
            if (s != null && s.recentCampaigns.isEmpty && s.upcomingPosts.isEmpty)
              const EmptyCard(message: 'No activity yet. Create your first campaign to get started.', icon: Icons.campaign_outlined),
            if (s != null && (s.recentCampaigns.isNotEmpty || s.upcomingPosts.isNotEmpty))
              Card(
                child: Column(
                  children: [
                    ...s.recentCampaigns.take(3).map((json) {
                      final c = CampaignModel.fromJson(asMap(json));
                      return ListTile(
                        leading: const CircleAvatar(child: Icon(Icons.campaign_outlined)),
                        title: Text(c.name),
                        subtitle: Text('${c.platform} • ${c.workflowLabel}'),
                        trailing: c.pendingApproval > 0 ? Chip(label: Text('${c.pendingApproval} to review')) : null,
                        onTap: () => widget.onNavigate(c.awaitingApproval ? 2 : 1),
                      );
                    }),
                    ...s.upcomingPosts.take(3).map((json) {
                      final p = PostModel.fromJson(asMap(json));
                      return ListTile(
                        leading: const CircleAvatar(child: Icon(Icons.calendar_month)),
                        title: Text(p.title),
                        subtitle: Text('${p.platform} • ${p.scheduledAt == null ? '' : formatDateTime(p.scheduledAt!)} • Scheduled'),
                        onTap: () => widget.onNavigate(3),
                      );
                    }),
                  ],
                ),
              ),
            const SizedBox(height: 24),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(20),
                child: Row(
                  children: [
                    Icon(
                      Icons.auto_awesome,
                      color: colors.primary,
                      size: 32,
                    ),
                    const SizedBox(width: 14),
                    const Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            'Your AURENZA workspace',
                            style: TextStyle(
                              fontWeight: FontWeight.bold,
                            ),
                          ),
                          SizedBox(height: 5),
                          Text(
                            'Plan smarter. Create faster. Grow your brand.',
                          ),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _actionCard(
    BuildContext context,
    String title,
    IconData icon,
    int pageIndex,
  ) {
    final colors = Theme.of(context).colorScheme;

    return SizedBox(
      width: 165,
      child: Card(
        child: InkWell(
          borderRadius: BorderRadius.circular(18),
          onTap: () => widget.onNavigate(pageIndex),
          child: Padding(
            padding: const EdgeInsets.all(16),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(
                  icon,
                  color: colors.primary,
                  size: 28,
                ),
                const SizedBox(height: 12),
                Text(
                  title,
                  style: const TextStyle(
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
