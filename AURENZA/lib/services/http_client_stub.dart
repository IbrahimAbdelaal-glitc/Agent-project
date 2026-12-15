import 'package:http/http.dart' as http;

/// Web: the browser manages connections and connect timeouts.
http.Client createHttpClient(Duration connectTimeout) => http.Client();
