import 'dart:io';

import 'package:http/http.dart' as http;
import 'package:http/io_client.dart';

/// Desktop/mobile: fail fast when the backend is not running instead of waiting for the
/// whole request timeout.
http.Client createHttpClient(Duration connectTimeout) =>
    IOClient(HttpClient()..connectionTimeout = connectTimeout);
