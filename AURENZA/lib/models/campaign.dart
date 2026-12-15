import 'json_utils.dart';

/// Mirrors the backend CampaignOut schema. IDs are integers (database keys).
class CampaignModel {
  final int id;
  final String name;
  final String platform;
  final double budget;
  final String status; // Draft | Active | Paused | Completed
  final String? workflowStatus; // created | awaiting_approval | awaiting_data | completed | rejected | failed ...
  final String? productName;
  final String? productDescription;
  final String? targetAudience;
  final String? goal;
  final String? objective;
  final int? durationDays;
  final String? country;
  final DateTime? createdAt;
  final Map<String, int> postCounts;

  const CampaignModel({
    required this.id,
    required this.name,
    required this.platform,
    required this.budget,
    this.status = 'Draft',
    this.workflowStatus,
    this.productName,
    this.productDescription,
    this.targetAudience,
    this.goal,
    this.objective,
    this.durationDays,
    this.country,
    this.createdAt,
    this.postCounts = const {},
  });

  /// Kept for the existing CampaignCard widget.
  bool get isActive => status == 'Active';

  bool get awaitingApproval => workflowStatus == 'awaiting_approval';

  int get pendingApproval => postCounts['Pending Approval'] ?? 0;

  String get workflowLabel {
    switch (workflowStatus) {
      case 'awaiting_approval':
        return 'Waiting for your review';
      case 'awaiting_data':
        return 'Executed • waiting for performance data';
      case 'completed':
        return 'Analysis completed';
      case 'rejected':
        return 'All content rejected';
      case 'failed':
        return 'Workflow failed';
      case 'generating':
      case 'created':
        return 'Generating strategy…';
      default:
        return workflowStatus ?? '—';
    }
  }

  factory CampaignModel.fromJson(Map<String, dynamic> json) {
    final counts = asMap(json['post_counts']).map((k, v) => MapEntry(k, asInt(v)));
    return CampaignModel(
      id: asInt(json['id']),
      name: asString(json['name']),
      platform: asString(json['platform'], '—'),
      budget: asDouble(json['budget']),
      status: asString(json['status'], 'Draft'),
      workflowStatus: asStringOrNull(json['workflow_status']),
      productName: asStringOrNull(json['product_name']),
      productDescription: asStringOrNull(json['product_description']),
      targetAudience: asStringOrNull(json['target_audience']),
      goal: asStringOrNull(json['goal']),
      objective: asStringOrNull(json['objective']),
      durationDays: asIntOrNull(json['duration_days']),
      country: asStringOrNull(json['country']),
      createdAt: asDate(json['created_at']),
      postCounts: counts,
    );
  }
}

/// Request body for POST /api/campaigns/create (backend CampaignBrief).
class CampaignBrief {
  final String name;
  final String productName;
  final String productType;
  final String productDescription;
  final String country;
  final String platform;
  final String goal; // Sales | Brand Awareness | Engagement
  final double budget;
  final int? durationDays;
  final String? objective;

  const CampaignBrief({
    required this.name,
    required this.productName,
    required this.productType,
    required this.productDescription,
    required this.country,
    required this.platform,
    required this.goal,
    required this.budget,
    this.durationDays,
    this.objective,
  });

  Map<String, dynamic> toJson() => {
        'name': name,
        'product_name': productName,
        'product_type': productType,
        'product_description': productDescription,
        'country': country,
        'platform': platform,
        'goal': goal,
        'budget': budget,
        if (durationDays != null) 'duration_days': durationDays,
        if (objective != null && objective!.isNotEmpty) 'objective': objective,
      };
}

/// GET /api/campaigns/{id}: campaign + strategy + posts + workflow.
class CampaignDetail {
  final CampaignModel campaign;
  final Map<String, dynamic>? strategy;
  final List<dynamic> postsJson;
  final Map<String, dynamic>? workflow;

  const CampaignDetail({required this.campaign, this.strategy, this.postsJson = const [], this.workflow});

  factory CampaignDetail.fromJson(Map<String, dynamic> json) => CampaignDetail(
        campaign: CampaignModel.fromJson(asMap(json['campaign'])),
        strategy: json['strategy'] == null ? null : asMap(json['strategy']),
        postsJson: asList(json['posts']),
        workflow: json['workflow'] == null ? null : asMap(json['workflow']),
      );
}
