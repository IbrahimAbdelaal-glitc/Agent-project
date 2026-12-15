import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

import '../config/app_config.dart';

/// Error shown to the user. [code] comes from the backend envelope when available.
class ApiException implements Exception {
  final String message;
  final String code;
  final int? statusCode;

  const ApiException(this.message, {this.code = 'error', this.statusCode});

  bool get isNetwork => code == 'network_error' || code == 'timeout';
  bool get needsLogin => statusCode == 401;

  @override
  String toString() => message;
}

/// Low-level HTTP client: base URL, headers, timeouts, envelope parsing,
/// error mapping and de-duplication of identical in-flight GET requests.
/// Backend responses look like {"success": bool, "data": ..., "error": {...}}.
class ApiClient {
  ApiClient._() : _http = http.Client();

  /// For tests: an ApiClient that sends through [client] (e.g. package:http/testing MockClient).
  @visibleForTesting
  ApiClient.withClient(http.Client client) : _http = client;

  static final ApiClient instance = ApiClient._();

  final http.Client _http;
  final Map<String, Future<dynamic>> _inFlightGets = {};

  Uri _uri(String path, [Map<String, String>? query]) {
    final base = Uri.parse(AppConfig.baseUrl);
    return base.replace(
      path: '${base.path.replaceAll(RegExp(r'/+$'), '')}$path',
      queryParameters: (query == null || query.isEmpty) ? null : query,
    );
  }

  Map<String, String> get _headers => {
        'Content-Type': 'application/json',
        'Accept': 'application/json',
        'X-User-Id': AppConfig.userId,
        if (AppConfig.token != null) 'Authorization': 'Bearer ${AppConfig.token}',
      };

  Future<dynamic> get(String path, {Map<String, String>? query}) {
    final key = _uri(path, query).toString();
    final existing = _inFlightGets[key];
    if (existing != null) return existing;
    final future = _send(() => _http.get(Uri.parse(key), headers: _headers), AppConfig.requestTimeout)
        // Block body on purpose: `() => _inFlightGets.remove(key)` would return the removed
        // future (this very request), and whenComplete waits for a returned future, so the
        // request would wait for itself forever.
        .whenComplete(() {
          _inFlightGets.remove(key);
        });
    _inFlightGets[key] = future;
    return future;
  }

  Future<dynamic> post(String path, {Object? body, Duration? timeout}) => _send(
        () => _http.post(_uri(path), headers: _headers, body: jsonEncode(body ?? {})),
        timeout ?? AppConfig.requestTimeout,
      );

  Future<dynamic> patch(String path, {Object? body}) => _send(
        () => _http.patch(_uri(path), headers: _headers, body: jsonEncode(body ?? {})),
        AppConfig.requestTimeout,
      );

  Future<dynamic> delete(String path) =>
      _send(() => _http.delete(_uri(path), headers: _headers), AppConfig.requestTimeout);

  // Debug-only request log (sending / reply / done) in the flutter run console; silent in release.
  static int _seq = 0;
  static void _diag(String m) {
    if (kDebugMode) debugPrint('[api ${DateTime.now().toIso8601String().substring(11, 23)}] $m');
  }

  Future<dynamic> _send(Future<http.Response> Function() request, Duration timeout) async {
    final id = ++_seq;
    _diag('#$id sending');
    http.Response response;
    try {
      response = await request().timeout(timeout);
      _diag('#$id reply ${response.statusCode} ${response.bodyBytes.length} bytes ${response.request?.url.path}');
    } on TimeoutException {
      _diag('#$id TIMEOUT');
      throw const ApiException(
        'The server did not respond in time. Check that the backend is running.',
        code: 'timeout',
      );
    } on http.ClientException catch (e) {
      throw ApiException(
        'Cannot reach the backend at ${AppConfig.baseUrl} (${e.message}). '
        'Check the server address in Settings.',
        code: 'network_error',
      );
    } catch (e) {
      _diag('#$id ERROR $e');
      // dart:io SocketException etc. are not importable on web, so catch broadly.
      throw ApiException('Network error: $e', code: 'network_error');
    }

    dynamic decoded;
    try {
      decoded = response.body.isEmpty ? null : jsonDecode(utf8.decode(response.bodyBytes));
    } on FormatException {
      throw ApiException(
        'The server sent an unreadable response (HTTP ${response.statusCode}).',
        code: 'invalid_response',
        statusCode: response.statusCode,
      );
    }

    if (decoded is! Map<String, dynamic> || !decoded.containsKey('success')) {
      throw ApiException(
        'Unexpected response format (HTTP ${response.statusCode}).',
        code: 'invalid_response',
        statusCode: response.statusCode,
      );
    }

    if (decoded['success'] == true && response.statusCode < 400) {
      _diag('#$id done');
      return decoded['data'];
    }
    final error = decoded['error'];
    final message = error is Map ? (error['message']?.toString() ?? 'Request failed') : 'Request failed';
    final code = error is Map ? (error['code']?.toString() ?? 'error') : 'error';
    throw ApiException(message, code: code, statusCode: response.statusCode);
  }
}
