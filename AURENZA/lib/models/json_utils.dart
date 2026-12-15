/// Tolerant JSON readers: they never crash on null or a number sent as int/double,
/// and throw FormatException on a genuinely wrong type (shown as an error state).
int asInt(dynamic v, [int fallback = 0]) {
  if (v == null) return fallback;
  if (v is int) return v;
  if (v is num) return v.toInt();
  if (v is String) return int.tryParse(v) ?? fallback;
  throw FormatException('Expected an integer, got ${v.runtimeType}');
}

int? asIntOrNull(dynamic v) => v == null ? null : asInt(v);

double asDouble(dynamic v, [double fallback = 0]) {
  if (v == null) return fallback;
  if (v is num) return v.toDouble();
  if (v is String) return double.tryParse(v) ?? fallback;
  throw FormatException('Expected a number, got ${v.runtimeType}');
}

double? asDoubleOrNull(dynamic v) => v == null ? null : asDouble(v);

String asString(dynamic v, [String fallback = '']) => v == null ? fallback : v.toString();

String? asStringOrNull(dynamic v) => v?.toString();

bool asBool(dynamic v, [bool fallback = false]) => v is bool ? v : fallback;

DateTime? asDate(dynamic v) => v == null ? null : DateTime.tryParse(v.toString())?.toLocal();

Map<String, dynamic> asMap(dynamic v) => v is Map ? Map<String, dynamic>.from(v) : <String, dynamic>{};

List<dynamic> asList(dynamic v) => v is List ? v : const [];

List<String> asStringList(dynamic v) => asList(v).map((e) => e.toString()).toList();

String formatCompact(num value) {
  if (value >= 1000000) return '${(value / 1000000).toStringAsFixed(1)}M';
  if (value >= 1000) return '${(value / 1000).toStringAsFixed(1)}K';
  return value.toStringAsFixed(value is int || value == value.roundToDouble() ? 0 : 1);
}

String formatDateTime(DateTime d) {
  String two(int n) => n.toString().padLeft(2, '0');
  return '${two(d.day)}/${two(d.month)}/${d.year} • ${two(d.hour)}:${two(d.minute)}';
}
