import 'package:flutter/foundation.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// Central backend configuration. No screen builds URLs on its own.
///
/// Base URL priority:
///   1. Value saved from the Settings screen (e.g. a phone using your laptop's LAN IP).
///   2. --dart-define=API_BASE_URL=https://api.example.com (production builds).
///   3. Platform default for local development:
///        Web / iOS simulator / desktop -> http://127.0.0.1:8000
///          (127.0.0.1, not "localhost": on Windows "localhost" tries IPv6 ::1 first and the
///           backend listens on IPv4 only, which cost ~2 s per new connection)
///        Android emulator              -> http://10.0.2.2:8000
class AppConfig {
  AppConfig._();

  static const String _prefsBaseUrl = 'api_base_url';
  static const String _prefsUserId = 'api_user_id';
  static const String _prefsToken = 'api_auth_token';
  static const String _prefsUsername = 'api_auth_username';
  static const String _defineBaseUrl = String.fromEnvironment('API_BASE_URL');

  static const Duration connectTimeout = Duration(seconds: 10);
  static const Duration requestTimeout = Duration(seconds: 30);
  /// Campaign creation runs Agent 1 (and an LLM if configured), so it may take longer.
  static const Duration longRequestTimeout = Duration(seconds: 120);
  /// The first analysis after the backend starts may wait for the sentiment model to load
  /// (measured ~5-60 s depending on the machine), so analysis gets extra time.
  static const Duration analysisTimeout = Duration(seconds: 300);

  static String? _savedBaseUrl;
  static String _userId = 'default';
  static String? _token;
  static String? _username;

  static Future<void> load() async {
    final prefs = await SharedPreferences.getInstance();
    _savedBaseUrl = prefs.getString(_prefsBaseUrl);
    _userId = prefs.getString(_prefsUserId) ?? 'default';
    _token = prefs.getString(_prefsToken);
    _username = prefs.getString(_prefsUsername);
  }

  /// Bearer token when the server runs AUTH_MODE=token (stored on this device only).
  static String? get token => _token;
  static String? get username => _username;

  static Future<void> saveSession(String? token, String? username) async {
    final prefs = await SharedPreferences.getInstance();
    if (token == null) {
      await prefs.remove(_prefsToken);
      await prefs.remove(_prefsUsername);
    } else {
      await prefs.setString(_prefsToken, token);
      await prefs.setString(_prefsUsername, username ?? '');
    }
    _token = token;
    _username = username;
  }

  static String get platformDefaultBaseUrl {
    if (kIsWeb) return 'http://127.0.0.1:8000';
    if (defaultTargetPlatform == TargetPlatform.android) return 'http://10.0.2.2:8000';
    return 'http://127.0.0.1:8000';
  }

  static String get baseUrl {
    final saved = _savedBaseUrl;
    if (saved != null && saved.isNotEmpty) return saved;
    if (_defineBaseUrl.isNotEmpty) return _defineBaseUrl;
    return platformDefaultBaseUrl;
  }

  static bool get isUsingCustomBaseUrl => (_savedBaseUrl ?? '').isNotEmpty;

  /// Development identity sent as X-User-Id when the server runs AUTH_MODE=dev. NOT authentication.
  static String get userId => _userId;

  static String? validateBaseUrl(String value) {
    final uri = Uri.tryParse(value.trim());
    if (uri == null || !(uri.scheme == 'http' || uri.scheme == 'https') || uri.host.isEmpty) {
      return 'Enter a full URL such as http://192.168.1.20:8000';
    }
    return null;
  }

  static Future<void> saveBaseUrl(String? value) async {
    final prefs = await SharedPreferences.getInstance();
    final trimmed = value?.trim().replaceAll(RegExp(r'/+$'), '');
    if (trimmed == null || trimmed.isEmpty) {
      await prefs.remove(_prefsBaseUrl);
      _savedBaseUrl = null;
    } else {
      await prefs.setString(_prefsBaseUrl, trimmed);
      _savedBaseUrl = trimmed;
    }
  }
}
