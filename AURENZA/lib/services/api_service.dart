import '../config/app_config.dart';
import '../models/campaign.dart';
import '../models/insights.dart';
import '../models/json_utils.dart';
import '../models/post.dart';
import 'api_client.dart';

export 'api_client.dart' show ApiException;

/// Typed access to the MarketMind FastAPI backend.
/// Same singleton name as the previous in-memory mock, so screens keep one entry point.
class ApiService {
  ApiService._();

  static final ApiService instance = ApiService._();

  final ApiClient _client = ApiClient.instance;

  List<T> _list<T>(dynamic data, T Function(Map<String, dynamic>) parse) =>
      asList(data).map((e) => parse(asMap(e))).toList();

  // ---------------- auth ----------------

  /// {"mode": "dev"|"token", "registration_open": bool, "note": ...}
  Future<Map<String, dynamic>> authConfig() async => asMap(await _client.get('/api/auth/config'));

  Future<void> login(String username, String password) async {
    final data = asMap(await _client.post('/api/auth/login', body: {'username': username, 'password': password}));
    await AppConfig.saveSession(asString(data['token']), asString(data['username']));
  }

  Future<void> register(String username, String password) async =>
      _client.post('/api/auth/register', body: {'username': username, 'password': password});

  Future<void> logout() => AppConfig.saveSession(null, null);

  // ---------------- system ----------------

  Future<Map<String, dynamic>> health() async => asMap(await _client.get('/api/health'));

  Future<Map<String, dynamic>> systemStatus() async => asMap(await _client.get('/api/system/status'));

  Future<DashboardSummary> getDashboard() async =>
      DashboardSummary.fromJson(asMap(await _client.get('/api/dashboard/summary')));

  // ---------------- campaigns ----------------

  Future<List<CampaignModel>> getCampaigns() async =>
      _list(await _client.get('/api/campaigns/'), CampaignModel.fromJson);

  Future<CampaignDetail> getCampaign(int id) async =>
      CampaignDetail.fromJson(asMap(await _client.get('/api/campaigns/$id')));

  /// Runs Agent 1 and stops at the approval checkpoint.
  Future<CampaignDetail> createCampaign(CampaignBrief brief) async => CampaignDetail.fromJson(asMap(
      await _client.post('/api/campaigns/create', body: brief.toJson(), timeout: AppConfig.longRequestTimeout)));

  Future<CampaignModel> updateCampaignStatus(int id, String status) async =>
      CampaignModel.fromJson(asMap(await _client.patch('/api/campaigns/$id', body: {'status': status})));

  Future<void> deleteCampaign(int id) async {
    await _client.delete('/api/campaigns/$id');
  }

  Future<CampaignDetail> regenerate(int id) async => CampaignDetail.fromJson(
      asMap(await _client.post('/api/campaigns/$id/regenerate', timeout: AppConfig.longRequestTimeout)));

  // ---------------- review / approval ----------------

  /// publishMode: 'schedule' (default) or 'publish_now' (simulation).
  Future<CampaignDetail> submitReview(int campaignId, List<ReviewDecision> decisions,
          {String publishMode = 'schedule'}) async =>
      CampaignDetail.fromJson(asMap(await _client.post('/api/campaigns/$campaignId/approve',
          body: {'decisions': decisions.map((d) => d.toJson()).toList(), 'publish_mode': publishMode},
          timeout: AppConfig.longRequestTimeout)));

  Future<PostModel> editPost(int postId, {String? caption, String? cta}) async => PostModel.fromJson(asMap(
      await _client.patch('/api/posts/$postId', body: {
        if (caption != null) 'caption': caption,
        if (cta != null) 'cta': cta,
      })));

  // ---------------- posts / execution ----------------

  Future<List<PostModel>> getPosts({String? status, int? campaignId}) async => _list(
      await _client.get('/api/posts/', query: {
        if (status != null) 'status': status,
        if (campaignId != null) 'campaign_id': '$campaignId',
      }),
      PostModel.fromJson);

  Future<List<Map<String, dynamic>>> schedulePosts(List<int> postIds, {DateTime? at}) async =>
      asList(await _client.post('/api/posts/schedule', body: {
        'post_ids': postIds,
        if (at != null) 'scheduled_at': at.toUtc().toIso8601String(),
      })).map(asMap).toList();

  /// Simulation by default. Live publishing is refused by the backend unless it is configured for it.
  Future<Map<String, dynamic>> publish(int postId, {bool live = false, bool confirmLive = false}) async =>
      asMap(await _client.post('/api/social/publish', body: {
        'post_id': postId,
        'mode': live ? 'live' : 'simulation',
        'confirm_live': confirmLive,
      }));

  Future<List<Map<String, dynamic>>> dispatchDue() async =>
      asList(await _client.post('/api/social/dispatch-due')).map(asMap).toList();

  // ---------------- content studio ----------------

  Future<Map<String, dynamic>> generateContent({
    required String productName,
    required String description,
    required String platform,
    required String goal,
    required String contentType,
    required String tone,
  }) async =>
      asMap(await _client.post('/api/content/generate',
          body: {
            'product_name': productName,
            'product_description': description,
            'platform': platform,
            'goal': goal,
            'content_type': contentType,
            'tone': tone,
          },
          timeout: AppConfig.longRequestTimeout));

  // ---------------- analytics / audience / decisions ----------------

  Future<AnalyticsReport> getAnalytics(int campaignId) async =>
      AnalyticsReport.fromJson(asMap(await _client.get('/api/analytics/$campaignId')));

  Future<Map<String, dynamic>> runAnalysis(int campaignId) async =>
      asMap(await _client.post('/api/campaigns/$campaignId/analyze', timeout: AppConfig.analysisTimeout));

  Future<Map<String, dynamic>> importMetrics(int campaignId, String dataSource, List<PostMetricsInput> rows) async =>
      asMap(await _client.post('/api/campaigns/$campaignId/metrics',
          body: {'data_source': dataSource, 'metrics': rows.map((r) => r.toJson()).toList()}));

  Future<Map<String, dynamic>> importComments(int campaignId, String dataSource, List<String> comments,
          {int? postId}) async =>
      asMap(await _client.post('/api/campaigns/$campaignId/comments', body: {
        'data_source': dataSource,
        'comments': comments.map((t) => {'text': t, if (postId != null) 'post_id': postId}).toList(),
      }));

  Future<List<Recommendation>> getRecommendations(int campaignId) async {
    final data = asMap(await _client.get('/api/campaigns/$campaignId/recommendations'));
    return _list(data['recommendations'], Recommendation.fromJson);
  }

  Future<Recommendation> decideRecommendation(int id, String status) async =>
      Recommendation.fromJson(asMap(await _client.patch('/api/recommendations/$id', body: {'status': status})));

  Future<Map<String, dynamic>> sentimentStatus() async => asMap(await _client.get('/api/sentiment/status'));

  // ---------------- real platform connections ----------------
  // Tokens never reach the app: these calls return status, account names and links only.

  Future<Map<String, dynamic>> connections() async => asMap(await _client.get('/api/connections/'));

  /// provider: 'meta' (Facebook + Instagram) or 'tiktok'. Returns {authorization_url, redirect_uri}.
  Future<Map<String, dynamic>> startConnection(String provider) async =>
      asMap(await _client.post('/api/connections/$provider/start'));

  Future<Map<String, dynamic>> selectFacebookPage(String pageId) async =>
      asMap(await _client.post('/api/connections/facebook/select-page', body: {'page_id': pageId}));

  Future<Map<String, dynamic>> validateConnection(String platform) async =>
      asMap(await _client.post('/api/connections/$platform/validate', timeout: AppConfig.longRequestTimeout));

  Future<Map<String, dynamic>> disconnect(String platform) async =>
      asMap(await _client.delete('/api/connections/$platform'));

  /// Fetches real comments and metrics for the campaign's live posts (REAL_PLATFORM_API).
  Future<Map<String, dynamic>> syncCampaign(int campaignId) async =>
      asMap(await _client.post('/api/campaigns/$campaignId/sync', timeout: AppConfig.longRequestTimeout));

  /// Resolves an unknown live-publishing outcome before any retry.
  Future<Map<String, dynamic>> verifyLive(int postId, {bool userConfirmsNotPublished = false}) async =>
      asMap(await _client.post('/api/posts/$postId/verify-live',
          body: {'user_confirms_not_published': userConfirmsNotPublished}, timeout: AppConfig.longRequestTimeout));

  /// Public https image URL used for Instagram (JPEG) and TikTok (JPG/WEBP on the verified site).
  /// Empty string removes it. Sends the post back to review.
  Future<PostModel> setMediaUrl(int postId, String url) async =>
      PostModel.fromJson(asMap(await _client.patch('/api/posts/$postId', body: {'media_url': url})));

  /// Real publishing. The backend refuses unless live mode, login, a connected account and confirmLive are all set.
  Future<Map<String, dynamic>> publishLive(int postId) async =>
      asMap(await _client.post('/api/social/publish',
          // TikTok processes photo posts asynchronously (the backend waits up to 90 s), so allow 3 minutes.
          body: {'post_id': postId, 'mode': 'live', 'confirm_live': true}, timeout: const Duration(minutes: 3)));
}
