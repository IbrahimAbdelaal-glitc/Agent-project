
import 'package:flutter/material.dart';

class AppSidebar extends StatelessWidget {
  final int selectedIndex;
  final ValueChanged<int> onDestinationSelected;

  const AppSidebar({
    super.key,
    required this.selectedIndex,
    required this.onDestinationSelected,
  });

  static const List<String> labels = [
    'Home',
    'Campaigns',
    'AI Content',
    'Schedule',
    'Analytics',
    'Audience',
    'Settings',
  ];

  static const List<IconData> icons = [
    Icons.dashboard_rounded,
    Icons.campaign_rounded,
    Icons.auto_awesome_rounded,
    Icons.calendar_month_rounded,
    Icons.bar_chart_rounded,
    Icons.groups_rounded,
    Icons.settings_rounded,
  ];

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;

    // Material (not a coloured Container) so the ListTiles' selected colour and ink splashes
    // paint on it; newer Flutter versions assert on a ColoredBox between them.
    return Material(
      color: colors.surface,
      child: SizedBox(
      width: 220,
      child: Column(
        children: [
          const SizedBox(height: 28),
          Padding(
            padding: const EdgeInsets.symmetric(horizontal: 18),
            child: Row(
              children: [
                Icon(Icons.auto_awesome, color: colors.primary, size: 30),
                const SizedBox(width: 10),
                const Expanded(
                  child: Text(
                    'AURENZA',
                    style: TextStyle(
                      fontSize: 17,
                      fontWeight: FontWeight.bold,
                    ),
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 32),
          Expanded(
            child: ListView.builder(
              itemCount: labels.length,
              itemBuilder: (context, index) {
                final selected = selectedIndex == index;

                return Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 10,
                    vertical: 3,
                  ),
                  child: ListTile(
                    selected: selected,
                    selectedTileColor:
                    colors.primary.withValues(alpha: 0.12),
                    shape: RoundedRectangleBorder(
                      borderRadius: BorderRadius.circular(12),
                    ),
                    leading: Icon(
                      icons[index],
                      color: selected ? colors.primary : null,
                    ),
                    title: Text(
                      labels[index],
                      style: TextStyle(
                        fontWeight:
                        selected ? FontWeight.bold : FontWeight.normal,
                        color: selected ? colors.primary : null,
                      ),
                    ),
                    onTap: () => onDestinationSelected(index),
                  ),
                );
              },
            ),
          ),
          const Padding(
            padding: EdgeInsets.all(16),
            child: Text(
              'Plan smarter. Grow faster.',
              textAlign: TextAlign.center,
            ),
          ),
        ],
      ),
      ),
    );
  }
}
