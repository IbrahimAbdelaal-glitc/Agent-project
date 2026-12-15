
import 'package:flutter/material.dart';

class AppMenu {
  static final GlobalKey<ScaffoldState> scaffoldKey =
      GlobalKey<ScaffoldState>();

  static Widget button() {
    return IconButton(
      icon: const Icon(Icons.menu_rounded, size: 28),
      onPressed: () {
        scaffoldKey.currentState?.openDrawer();
      },
    );
  }
}
