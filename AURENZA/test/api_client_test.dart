import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:aurenza/services/api_client.dart';

void main() {
  http.Response ok(Object data) => http.Response(
        jsonEncode({'success': true, 'data': data, 'error': null}),
        200,
        headers: {'content-type': 'application/json'},
      );

  // Regression test: GET requests used to wait for themselves forever (whenComplete
  // returned the in-flight future), so every screen stayed on "Loading…".
  test('GET completes and returns the envelope data', () async {
    final client = ApiClient.withClient(MockClient((req) async => ok({'status': 'ok'})));
    final data = await client.get('/api/health').timeout(const Duration(seconds: 2));
    expect(data, {'status': 'ok'});
  });

  test('identical concurrent GETs share one request and both complete', () async {
    var calls = 0;
    final client = ApiClient.withClient(MockClient((req) async {
      calls++;
      await Future<void>.delayed(const Duration(milliseconds: 20));
      return ok([1, 2, 3]);
    }));
    final results = await Future.wait([
      client.get('/api/campaigns/'),
      client.get('/api/campaigns/'),
    ]).timeout(const Duration(seconds: 2));
    expect(results, [[1, 2, 3], [1, 2, 3]]);
    expect(calls, 1);

    // after completion the same GET is sent again (not stuck in the in-flight map)
    await client.get('/api/campaigns/').timeout(const Duration(seconds: 2));
    expect(calls, 2);
  });

  test('backend error envelope becomes an ApiException', () async {
    final client = ApiClient.withClient(MockClient((req) async => http.Response(
        jsonEncode({'success': false, 'data': null, 'error': {'code': 'not_found', 'message': 'Campaign not found'}}),
        404)));
    await expectLater(client.get('/api/campaigns/99'),
        throwsA(isA<ApiException>().having((e) => e.code, 'code', 'not_found')));
  });
}
