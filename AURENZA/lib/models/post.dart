import 'json_utils.dart';

/// Mirrors the backend PostOut schema.
///
/// status is one of: Draft, Pending Approval, Approved, Rejected, Scheduled,
/// Simulated, Published, Failed. "Simulated" means nothing was sent to the
/// platform; "Published" only appears after a real platform confirmed it.
class PostModel {
  final int id;
  final int campaignId;
  final String platform;
  final String content;
  final String caption;
  final List<String> hashtags;
  final String? cta;
  final String? contentType;
  final String? contentTopic;
  final List<String> variations;
  final String? generatedBy;
  final String status;
  final String? reviewNote;
  final DateTime? suggestedPublishTime;
  final DateTime? scheduledAt;
  final DateTime? publishedAt;
  final DateTime? simulatedAt;
  final String? platformPostId;
  final String? permalink;
  final String? mediaUrl;
  final bool liveOutcomeUnknown;
  /// REAL_LLM | REAL_LOCAL_MODEL | RULE_BASED (templates)
  final String? contentProvenance;
  /// REAL_PLATFORM_API | SIMULATED | UNAVAILABLE (not executed yet)
  final String? executionProvenance;

  const PostModel({
    required this.id,
    required this.campaignId,
    required this.platform,
    required this.content,
    required this.caption,
    this.hashtags = const [],
    this.cta,
    this.contentType,
    this.contentTopic,
    this.variations = const [],
    this.generatedBy,
    required this.status,
    this.reviewNote,
    this.suggestedPublishTime,
    this.scheduledAt,
    this.publishedAt,
    this.simulatedAt,
    this.platformPostId,
    this.permalink,
    this.mediaUrl,
    this.liveOutcomeUnknown = false,
    this.contentProvenance,
    this.executionProvenance,
  });

  /// Short title for lists (first line of the caption).
  String get title {
    final first = caption.split('\n').first.trim();
    return first.length > 60 ? '${first.substring(0, 57)}…' : first;
  }

  bool get isPendingApproval => status == 'Pending Approval';
  bool get isApproved => status == 'Approved';
  bool get canSchedule => status == 'Approved' || status == 'Scheduled' || status == 'Failed';
  bool get canSimulate => status == 'Approved' || status == 'Scheduled';
  /// A post that FAILED (the platform clearly refused it) may be retried after fixing the cause; a post whose
  /// outcome is UNKNOWN may not (it might already exist): it must be verified first.
  bool get canPublishLive =>
      (status == 'Approved' || status == 'Scheduled' || status == 'Failed') && !liveOutcomeUnknown;
  bool get isLive => executionProvenance == 'REAL_PLATFORM_API';

  DateTime? get displayTime => publishedAt ?? simulatedAt ?? scheduledAt ?? suggestedPublishTime;

  factory PostModel.fromJson(Map<String, dynamic> json) => PostModel(
        id: asInt(json['id']),
        campaignId: asInt(json['campaign_id']),
        platform: asString(json['platform']),
        content: asString(json['content']),
        caption: asString(json['caption'] ?? json['content']),
        hashtags: asStringList(json['hashtags']),
        cta: asStringOrNull(json['cta']),
        contentType: asStringOrNull(json['content_type']),
        contentTopic: asStringOrNull(json['content_topic']),
        variations: asStringList(json['variations']),
        generatedBy: asStringOrNull(json['generated_by']),
        status: asString(json['status'], 'Draft'),
        reviewNote: asStringOrNull(json['review_note']),
        suggestedPublishTime: asDate(json['suggested_publish_time']),
        scheduledAt: asDate(json['scheduled_at']),
        publishedAt: asDate(json['published_at']),
        simulatedAt: asDate(json['simulated_at']),
        platformPostId: asStringOrNull(json['platform_post_id']),
        permalink: asStringOrNull(json['permalink']),
        mediaUrl: asStringOrNull(json['media_url']),
        liveOutcomeUnknown: asBool(json['live_outcome_unknown']),
        contentProvenance: asStringOrNull(json['content_provenance']),
        executionProvenance: asStringOrNull(json['execution_provenance']),
      );
}

/// One approve/reject decision for POST /api/campaigns/{id}/approve.
class ReviewDecision {
  final int postId;
  final bool approve;
  final String? note;

  const ReviewDecision(this.postId, this.approve, {this.note});

  Map<String, dynamic> toJson() => {
        'post_id': postId,
        'decision': approve ? 'approve' : 'reject',
        if (note != null && note!.isNotEmpty) 'note': note,
      };
}
