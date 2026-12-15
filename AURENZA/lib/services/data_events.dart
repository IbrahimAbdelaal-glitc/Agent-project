import 'package:flutter/foundation.dart';

/// Tiny change signal so screens kept alive by the IndexedStack reload after
/// another screen changes data (e.g. approving posts updates Schedule and Dashboard).
/// Uses plain Flutter (ValueNotifier); no extra state-management package.
class DataEvents {
  DataEvents._();

  static final ValueNotifier<int> version = ValueNotifier<int>(0);

  static void changed() => version.value++;
}
