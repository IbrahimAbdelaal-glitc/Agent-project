import 'json_utils.dart';

/// GET /api/dashboard/summary
class DashboardSummary {
  final int campaignsTotal;
  final Map<String, int> campaignsByStatus;
  final int pendingApproval;
  /// null = not provided by the platform (shown as Unavailable, never 0)
  final int? reach;
  final int? impressions;
  final double? engagementRate;
  final double? ctr;
  final List<String> dataLabels;
  final List<dynamic> recentCampaigns;
  final List<dynamic> upcomingPosts;
  final String executionMode;

  const DashboardSummary({
    required this.campaignsTotal,
    required this.campaignsByStatus,
    required this.pendingApproval,
    required this.reach,
    required this.impressions,
    required this.engagementRate,
    required this.ctr,
    required this.dataLabels,
    required this.recentCampaigns,
    required this.upcomingPosts,
    required this.executionMode,
  });

  bool get hasPerformanceData => !dataLabels.contains('unavailable');

  String get dataLabelText => hasPerformanceData ? '${dataLabels.join(' + ')} data' : 'No data yet';

  factory DashboardSummary.fromJson(Map<String, dynamic> json) {
    final perf = asMap(json['performance']);
    return DashboardSummary(
      campaignsTotal: asInt(json['campaigns_total']),
      campaignsByStatus: asMap(json['campaigns_by_status']).map((k, v) => MapEntry(k, asInt(v))),
      pendingApproval: asInt(json['pending_approval']),
      reach: asIntOrNull(perf['reach']),
      impressions: asIntOrNull(perf['impressions']),
      engagementRate: asDoubleOrNull(perf['engagement_rate']),
      ctr: asDoubleOrNull(perf['ctr']),
      dataLabels: asStringList(perf['data_labels']),
      recentCampaigns: asList(json['recent_campaigns']),
      upcomingPosts: asList(json['upcoming_posts']),
      executionMode: asString(json['execution_mode'], 'simulation'),
    );
  }
}

/// GET /api/analytics/{campaign_id}. Kept as maps around typed accessors
/// because the report has optional sections that depend on available data.
class AnalyticsReport {
  final Map<String, dynamic> performance;
  final Map<String, dynamic> audience;
  final int postsPublished;
  final int postsSimulated;

  const AnalyticsReport({
    required this.performance,
    required this.audience,
    required this.postsPublished,
    required this.postsSimulated,
  });

  bool get hasPerformance => performance['status'] == 'available';
  Map<String, dynamic> get kpis => asMap(performance['kpis']);
  String get dataLabel => asString(performance['data_label'], 'unavailable');
  List<Map<String, dynamic>> get perPost => asList(performance['per_post']).map(asMap).toList();
  List<Map<String, dynamic>> get kpiComparison => asList(performance['kpi_comparison']).map(asMap).toList();
  List<String> get insights => asStringList(performance['insights']);
  List<Map<String, dynamic>> get byHour => asList(performance['by_hour']).map(asMap).toList();
  Map<String, String> get formulas => asMap(performance['formulas']).map((k, v) => MapEntry(k, v.toString()));

  bool get hasSentiment => audience['status'] == 'available';
  Map<String, dynamic> get sentiment => asMap(audience['sentiment']);

  factory AnalyticsReport.fromJson(Map<String, dynamic> json) => AnalyticsReport(
        performance: asMap(json['performance']),
        audience: asMap(json['audience']),
        postsPublished: asInt(json['posts_published']),
        postsSimulated: asInt(json['posts_simulated']),
      );
}

/// Agent 4 output (GET /api/campaigns/{id}/recommendations).
class Recommendation {
  final int id;
  final String ruleId;
  final String category;
  final String action;
  final String reasoning;
  final String expectedImpact;
  final String priority;
  final String confidence;
  final String status;
  final List<Map<String, dynamic>> evidence;
  final List<String> limitations;
  final String? explanation;

  const Recommendation({
    required this.id,
    required this.ruleId,
    required this.category,
    required this.action,
    required this.reasoning,
    required this.expectedImpact,
    required this.priority,
    required this.confidence,
    required this.status,
    required this.evidence,
    required this.limitations,
    this.explanation,
  });

  factory Recommendation.fromJson(Map<String, dynamic> json) => Recommendation(
        id: asInt(json['id']),
        ruleId: asString(json['rule_id']),
        category: asString(json['category']),
        action: asString(json['action']),
        reasoning: asString(json['reasoning']),
        expectedImpact: asString(json['expected_impact']),
        priority: asString(json['priority'], 'low'),
        confidence: asString(json['confidence'], 'low'),
        status: asString(json['status'], 'proposed'),
        evidence: asList(json['evidence']).map(asMap).toList(),
        limitations: asStringList(json['limitations']),
        explanation: asStringOrNull(json['explanation']),
      );
}

/// One row of metrics typed or imported by the user (POST /api/campaigns/{id}/metrics).
class PostMetricsInput {
  final int postId;
  final int likes, comments, shares, reach, impressions, clicks, conversions;

  const PostMetricsInput({
    required this.postId,
    required this.likes,
    required this.comments,
    required this.shares,
    required this.reach,
    required this.impressions,
    required this.clicks,
    required this.conversions,
  });

  Map<String, dynamic> toJson() => {
        'post_id': postId,
        'likes': likes,
        'comments': comments,
        'shares': shares,
        'reach': reach,
        'impressions': impressions,
        'clicks': clicks,
        'conversions': conversions,
      };
}
