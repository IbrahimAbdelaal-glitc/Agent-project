import 'package:flutter/material.dart';

import '../models/campaign.dart';
import '../services/api_service.dart';

/// Loading / error / empty states shared by the screens (same card style as the app).
class LoadingCard extends StatelessWidget {
  final String message;
  const LoadingCard({super.key, this.message = 'Loading…'});

  @override
  Widget build(BuildContext context) => Card(
        child: Padding(
          padding: const EdgeInsets.all(20),
          child: Row(children: [
            const SizedBox(width: 22, height: 22, child: CircularProgressIndicator(strokeWidth: 2.5)),
            const SizedBox(width: 14),
            Expanded(child: Text(message)),
          ]),
        ),
      );
}

class ErrorCard extends StatelessWidget {
  final Object error;
  final VoidCallback? onRetry;
  const ErrorCard({super.key, required this.error, this.onRetry});

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    final network = error is ApiException && (error as ApiException).isNetwork;
    final login = error is ApiException && (error as ApiException).needsLogin;
    return Card(
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Icon(network ? Icons.cloud_off_outlined : Icons.error_outline, color: colors.error),
            const SizedBox(width: 10),
            Expanded(
              child: Text(network ? 'Backend not reachable' : login ? 'Please log in (Settings → Account)' : 'Something went wrong',
                  style: const TextStyle(fontWeight: FontWeight.bold)),
            ),
          ]),
          const SizedBox(height: 8),
          Text(error.toString()),
          if (onRetry != null) ...[
            const SizedBox(height: 10),
            Align(
              alignment: Alignment.centerRight,
              child: OutlinedButton.icon(onPressed: onRetry, icon: const Icon(Icons.refresh), label: const Text('Retry')),
            ),
          ],
        ]),
      ),
    );
  }
}

class EmptyCard extends StatelessWidget {
  final String message;
  final IconData icon;
  const EmptyCard({super.key, required this.message, this.icon = Icons.inbox_outlined});

  @override
  Widget build(BuildContext context) => Card(
        child: ListTile(
          leading: Icon(icon, color: Theme.of(context).colorScheme.primary),
          title: Text(message),
        ),
      );
}

/// Shows where numbers come from: real, manual, simulated or unavailable.
class DataLabelChip extends StatelessWidget {
  final String label;
  const DataLabelChip(this.label, {super.key});

  @override
  Widget build(BuildContext context) {
    final simulated = label.contains('simulated');
    final none = label == 'unavailable' || label.isEmpty;
    final text = none
        ? 'No data'
        : simulated
            ? 'Simulated data (demo)'
            : label == 'real'
                ? 'Real platform data (API)'
                : label == 'manual'
                    ? 'Manual data (you entered it)'
                    : 'Real (API) + manual data';
    return Chip(
      avatar: Icon(simulated ? Icons.science_outlined : none ? Icons.hourglass_empty : Icons.verified_outlined, size: 16),
      label: Text(text),
      visualDensity: VisualDensity.compact,
    );
  }
}

/// A dialog keeps building its content while its closing animation runs, so text controllers
/// used inside it must stay alive after `await showDialog(...)` returns. Disposing them right
/// away throws "TextEditingController was used after being disposed" and leaves the app in a
/// broken state, so dispose them once the animation has finished.
void disposeAfterDialog(Iterable<ChangeNotifier> controllers) {
  Future<void>.delayed(const Duration(seconds: 1), () {
    for (final c in controllers) {
      c.dispose();
    }
  });
}

void showMessage(BuildContext context, String message) {
  ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(message)));
}

/// Dropdown of the user's campaigns, used by Content, Analytics and Audience screens.
class CampaignPicker extends StatelessWidget {
  final List<CampaignModel> campaigns;
  final int? selectedId;
  final ValueChanged<int?> onChanged;
  final String label;

  const CampaignPicker({
    super.key,
    required this.campaigns,
    required this.selectedId,
    required this.onChanged,
    this.label = 'Campaign',
  });

  @override
  Widget build(BuildContext context) {
    final valid = campaigns.any((c) => c.id == selectedId) ? selectedId : null;
    return DropdownButtonFormField<int>(
      key: ValueKey('picker-$valid-${campaigns.length}'),
      initialValue: valid,
      isExpanded: true,
      decoration: InputDecoration(labelText: label, border: const OutlineInputBorder()),
      items: campaigns
          .map((c) => DropdownMenuItem<int>(value: c.id, child: Text('${c.name} • ${c.platform}', overflow: TextOverflow.ellipsis)))
          .toList(),
      onChanged: onChanged,
    );
  }
}
