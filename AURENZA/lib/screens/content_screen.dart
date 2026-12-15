import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../models/campaign.dart';
import '../models/json_utils.dart';
import '../models/post.dart';
import '../services/api_service.dart';
import '../services/data_events.dart';
import '../widgets/app_menu.dart';
import '../widgets/state_views.dart';

class ContentScreen extends StatefulWidget {
  const ContentScreen({super.key});

  @override
  State<ContentScreen> createState() => _ContentScreenState();
}

class _ContentScreenState extends State<ContentScreen> {
  final topicController = TextEditingController();
  final descriptionController = TextEditingController();
  final resultController = TextEditingController();

  String platform = 'Instagram';
  String goal = 'Engagement';
  String contentType = 'Product Benefits';
  String tone = 'Friendly';

  bool generated = false;
  bool generating = false;
  String? generatedBy;
  List<String> variations = [];

  // ---- review state ----
  List<CampaignModel> reviewCampaigns = [];
  int? reviewCampaignId;
  List<PostModel> reviewPosts = [];
  final Map<int, bool> decisions = {}; // postId -> approve?
  String publishMode = 'schedule';
  bool loadingReview = true;
  bool submitting = false;
  Object? reviewError;

  @override
  void initState() {
    super.initState();
    DataEvents.version.addListener(_loadReview);
    _loadReview();
  }

  Future<void> _loadReview() async {
    setState(() { loadingReview = true; reviewError = null; });
    try {
      final all = await ApiService.instance.getCampaigns();
      final waiting = all.where((c) => c.awaitingApproval).toList();
      int? selected = reviewCampaignId;
      if (!waiting.any((c) => c.id == selected)) selected = waiting.isEmpty ? null : waiting.first.id;
      List<PostModel> posts = [];
      if (selected != null) {
        posts = (await ApiService.instance.getPosts(campaignId: selected)).where((p) => p.isPendingApproval).toList();
      }
      if (!mounted) return;
      setState(() {
        reviewCampaigns = waiting;
        reviewCampaignId = selected;
        reviewPosts = posts;
        decisions.removeWhere((id, _) => !posts.any((p) => p.id == id));
        for (final p in posts) { decisions.putIfAbsent(p.id, () => true); }
      });
    } catch (e) {
      if (mounted) setState(() => reviewError = e);
    } finally {
      if (mounted) setState(() => loadingReview = false);
    }
  }

  Future<void> generateContent() async {
    final topic = topicController.text.trim();

    if (topic.isEmpty) {
      showMessage(context, 'Please enter a topic first.');
      return;
    }
    if (generating) return;
    setState(() => generating = true);
    try {
      final r = await ApiService.instance.generateContent(
        productName: topic,
        description: descriptionController.text.trim(),
        platform: platform,
        goal: goal,
        contentType: contentType,
        tone: tone,
      );
      if (!mounted) return;
      final hashtags = asStringList(r['hashtags']).join(' ');
      setState(() {
        resultController.text = '${asString(r['caption'])}\n\n$hashtags';
        generatedBy = asString(r['generated_by']);
        variations = asStringList(r['variations']);
        generated = true;
      });
    } catch (e) {
      if (mounted) showMessage(context, 'Could not generate content: $e');
    } finally {
      if (mounted) setState(() => generating = false);
    }
  }

  Future<void> _editPost(PostModel p) async {
    final controller = TextEditingController(text: p.caption);
    final caption = await showDialog<String>(context: context, builder: (ctx) => AlertDialog(
      title: const Text('Edit caption'),
      content: TextField(controller: controller, maxLines: 8, decoration: const InputDecoration(labelText: 'Caption')),
      actions: [TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
                FilledButton(onPressed: () => Navigator.pop(ctx, controller.text.trim()), child: const Text('Save'))]));
    disposeAfterDialog([controller]);
    if (caption == null || caption.isEmpty || caption == p.caption) return;
    try {
      await ApiService.instance.editPost(p.id, caption: caption);
      if (mounted) showMessage(context, 'Caption updated. The post stays pending until you approve it.');
      _loadReview();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
    }
  }

  /// Instagram and TikTok only accept image posts: the image must be at a public https:// address
  /// (Instagram: JPEG; TikTok: JPG/WEBP under the photo site verified in the TikTok developer portal).
  Future<void> _editImage(PostModel p) async {
    final controller = TextEditingController(text: p.mediaUrl ?? '');
    final url = await showDialog<String>(context: context, builder: (ctx) => AlertDialog(
      title: const Text('Post image (public link)'),
      content: SizedBox(width: 480, child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.start, children: [
        TextField(controller: controller, keyboardType: TextInputType.url,
            decoration: const InputDecoration(labelText: 'Image URL', hintText: 'https://…/photo.jpg')),
        const SizedBox(height: 8),
        Text(p.platform == 'TikTok'
            ? 'TikTok downloads the photo from this address when publishing. It must be a JPG or WEBP (not PNG) on '
              'your verified photo site (see Settings → TikTok). Leave empty to remove the image.'
            : 'Instagram downloads the image from this address when publishing, so it must be a JPEG on a public '
              'https:// link (not a file on this computer). Leave empty to remove the image.'),
      ])),
      actions: [TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
                FilledButton(onPressed: () => Navigator.pop(ctx, controller.text.trim()), child: const Text('Save'))]));
    disposeAfterDialog([controller]);
    if (url == null || url == (p.mediaUrl ?? '')) return;
    if (url.isNotEmpty && !url.toLowerCase().startsWith('https://')) {
      if (mounted) showMessage(context, 'The image link must start with https://');
      return;
    }
    try {
      await ApiService.instance.setMediaUrl(p.id, url);
      if (mounted) showMessage(context, 'Image saved. The post stays pending until you approve it.');
      _loadReview();
    } catch (e) {
      if (mounted) showMessage(context, '$e');
    }
  }

  Future<void> _submitReview() async {
    final id = reviewCampaignId;
    if (id == null || submitting || reviewPosts.isEmpty) return;
    final approved = decisions.values.where((v) => v).length;
    setState(() => submitting = true);
    try {
      final detail = await ApiService.instance.submitReview(
        id,
        reviewPosts.map((p) => ReviewDecision(p.id, decisions[p.id] ?? false)).toList(),
        publishMode: publishMode,
      );
      if (!mounted) return;
      showMessage(context, approved == 0
          ? 'All posts rejected. You can regenerate content from the campaign.'
          : '$approved post(s) approved. Status: ${detail.campaign.workflowLabel}.');
      DataEvents.changed();
    } catch (e) {
      if (mounted) showMessage(context, 'Review not saved: $e');
    } finally {
      if (mounted) setState(() => submitting = false);
    }
  }

  @override
  void dispose() {
    DataEvents.version.removeListener(_loadReview);
    topicController.dispose();
    descriptionController.dispose();
    resultController.dispose();
    super.dispose();
  }

  Widget _dropdown(String label, String value, List<String> items, ValueChanged<String> onChanged, {String? helper}) {
    return DropdownButtonFormField<String>(
      initialValue: value,
      decoration: InputDecoration(labelText: label, helperText: helper),
      items: items.map((v) => DropdownMenuItem<String>(value: v, child: Text(v))).toList(),
      onChanged: (v) {
        if (v != null) setState(() => onChanged(v));
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final colors = Theme.of(context).colorScheme;
    return Scaffold(
      appBar: AppBar(
        leading: AppMenu.button(),
        title: const Text('AI Content Studio'),
      ),
      body: RefreshIndicator(
        onRefresh: _loadReview,
        child: ListView(
          padding: const EdgeInsets.all(20),
          children: [
            // ------------------------------------------------ review & approval
            Text(
              'Review campaign content',
              style: Theme.of(context).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 8),
            const Text('Nothing is scheduled or published until you approve it.'),
            const SizedBox(height: 16),
            if (loadingReview && reviewCampaigns.isEmpty) const LoadingCard(message: 'Loading drafts…'),
            if (reviewError != null) ErrorCard(error: reviewError!, onRetry: _loadReview),
            if (!loadingReview && reviewError == null && reviewCampaigns.isEmpty)
              const EmptyCard(message: 'No drafts waiting for review. Create a campaign to generate content.', icon: Icons.fact_check_outlined),
            if (reviewCampaigns.isNotEmpty) ...[
              CampaignPicker(
                campaigns: reviewCampaigns,
                selectedId: reviewCampaignId,
                label: 'Campaign waiting for review',
                onChanged: (v) { setState(() => reviewCampaignId = v); _loadReview(); },
              ),
              const SizedBox(height: 12),
              ...reviewPosts.map((p) => Card(
                margin: const EdgeInsets.only(bottom: 12),
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Row(children: [
                      Expanded(child: Text(p.contentType ?? p.platform, style: const TextStyle(fontWeight: FontWeight.bold))),
                      if (p.suggestedPublishTime != null) Text(formatDateTime(p.suggestedPublishTime!), style: const TextStyle(fontSize: 12)),
                    ]),
                    if (p.contentTopic != null) Text(p.contentTopic!, style: TextStyle(color: colors.primary, fontSize: 12)),
                    const SizedBox(height: 10),
                    Text(p.caption),
                    if (p.hashtags.isNotEmpty) ...[const SizedBox(height: 6), Text(p.hashtags.join(' '), style: TextStyle(color: colors.secondary))],
                    if (p.cta != null) ...[const SizedBox(height: 6), Text('CTA: ${p.cta}', style: const TextStyle(fontWeight: FontWeight.w600))],
                    const SizedBox(height: 6),
                    Text('Generated by: ${p.generatedBy ?? 'unknown'}', style: Theme.of(context).textTheme.bodySmall),
                    if (p.mediaUrl != null) Text('Image: ${p.mediaUrl}', style: Theme.of(context).textTheme.bodySmall),
                    if ((p.platform == 'Instagram' || p.platform == 'TikTok') && p.mediaUrl == null)
                      Text('${p.platform} needs an image before it can be published live.',
                          style: TextStyle(color: colors.error, fontSize: 12)),
                    const SizedBox(height: 10),
                    Wrap(spacing: 8, runSpacing: 8, crossAxisAlignment: WrapCrossAlignment.center, children: [
                      ChoiceChip(label: const Text('Approve'), avatar: const Icon(Icons.check, size: 16), selected: decisions[p.id] == true,
                          onSelected: (_) => setState(() => decisions[p.id] = true)),
                      ChoiceChip(label: const Text('Reject'), avatar: const Icon(Icons.close, size: 16), selected: decisions[p.id] == false,
                          onSelected: (_) => setState(() => decisions[p.id] = false)),
                      OutlinedButton.icon(onPressed: () => _editPost(p), icon: const Icon(Icons.edit), label: const Text('Edit')),
                      OutlinedButton.icon(onPressed: () => _editImage(p), icon: const Icon(Icons.image_outlined),
                          label: Text(p.mediaUrl == null ? 'Add image' : 'Change image')),
                    ]),
                  ]),
                ),
              )),
              if (reviewPosts.isNotEmpty)
                Card(
                  child: Padding(
                    padding: const EdgeInsets.all(16),
                    child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                      const Text('After approval', style: TextStyle(fontWeight: FontWeight.bold)),
                      RadioGroup<String>(
                        groupValue: publishMode,
                        onChanged: (v) => setState(() => publishMode = v ?? 'schedule'),
                        child: Column(children: [
                          RadioListTile<String>(value: 'schedule', title: const Text('Schedule at the suggested times')),
                          RadioListTile<String>(value: 'publish_now', title: const Text('Simulate publishing now'),
                              subtitle: const Text('Simulation only: nothing is sent to social platforms.')),
                        ]),
                      ),
                      const SizedBox(height: 8),
                      SizedBox(
                        width: double.infinity,
                        child: FilledButton.icon(
                          onPressed: submitting ? null : _submitReview,
                          icon: submitting
                              ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                              : const Icon(Icons.fact_check),
                          label: Text('Submit review (${decisions.values.where((v) => v).length} approve, '
                              '${decisions.values.where((v) => !v).length} reject)'),
                        ),
                      ),
                    ]),
                  ),
                ),
            ],
            const SizedBox(height: 28),
            // ------------------------------------------------ studio (existing UI)
            Text(
              'Create something amazing',
              style: Theme.of(context)
                  .textTheme
                  .headlineSmall
                  ?.copyWith(fontWeight: FontWeight.bold),
            ),
            const SizedBox(height: 8),
            const Text(
              'Generate a standalone draft with Agent 1. Drafts here are not saved to a campaign.',
            ),
            const SizedBox(height: 20),
            Card(
              child: Padding(
                padding: const EdgeInsets.all(18),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    TextField(
                      controller: topicController,
                      decoration: const InputDecoration(
                        labelText: 'Topic / product',
                        hintText:
                        'Example: Hydrating face serum',
                      ),
                    ),
                    const SizedBox(height: 12),
                    TextField(
                      controller: descriptionController,
                      maxLines: 2,
                      decoration: const InputDecoration(
                        labelText: 'Short description (optional)',
                        hintText: 'What it is and who it is for',
                      ),
                    ),
                    const SizedBox(height: 12),
                    _dropdown('Campaign Objective', goal, const ['Sales', 'Brand Awareness', 'Engagement'], (v) => goal = v),
                    const SizedBox(height: 12),
                    _dropdown('Social platform', platform, const ['Instagram', 'Facebook', 'TikTok'],
                        (v) => platform = v, helper: 'Supported: Instagram, Facebook and TikTok'),
                    const SizedBox(height: 12),
                    _dropdown('Content type', contentType, const [
                      'Product Benefits', 'Product Introduction', 'Educational Posts', 'Customer Reviews',
                      'Special Offers', 'Questions', 'Polls', 'Interactive Posts',
                    ], (v) => contentType = v),
                    const SizedBox(height: 12),
                    _dropdown('Tone of Voice', tone, const [
                      'Friendly', 'Professional', 'Playful', 'Inspirational', 'Luxurious', 'Informative',
                    ], (v) => tone = v),
                    const SizedBox(height: 18),
                    SizedBox(
                      width: double.infinity,
                      child: FilledButton.icon(
                        onPressed: generating ? null : generateContent,
                        icon: generating
                            ? const SizedBox(width: 18, height: 18, child: CircularProgressIndicator(strokeWidth: 2))
                            : const Icon(Icons.auto_awesome),
                        label: Text(generating ? 'Generating…' : 'Generate draft'),
                      ),
                    ),
                  ],
                ),
              ),
            ),
            if (generated) ...[
              const SizedBox(height: 20),
              Text(
                'Generated Draft',
                style: Theme.of(context)
                    .textTheme
                    .titleLarge
                    ?.copyWith(fontWeight: FontWeight.bold),
              ),
              const SizedBox(height: 10),
              Card(
                child: Padding(
                  padding: const EdgeInsets.all(16),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      TextField(
                        controller: resultController,
                        maxLines: 10,
                        decoration: const InputDecoration(
                          labelText: 'Edit your draft',
                          alignLabelWithHint: true,
                        ),
                      ),
                      const SizedBox(height: 8),
                      Text('Generated by: ${generatedBy ?? ''}', style: Theme.of(context).textTheme.bodySmall),
                      if (variations.isNotEmpty) ...[
                        const SizedBox(height: 8),
                        const Text('Variations', style: TextStyle(fontWeight: FontWeight.bold)),
                        ...variations.map((v) => Padding(padding: const EdgeInsets.only(top: 4), child: Text('• $v'))),
                      ],
                      const SizedBox(height: 12),
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          OutlinedButton.icon(
                            onPressed: () async {
                              await Clipboard.setData(
                                ClipboardData(text: resultController.text),
                              );

                              if (!context.mounted) return;
                              showMessage(context, 'Draft copied.');
                            },
                            icon: const Icon(Icons.copy),
                            label: const Text('Copy'),
                          ),
                        ],
                      ),
                    ],
                  ),
                ),
              ),
              const Padding(
                padding: EdgeInsets.only(top: 8),
                child: Text(
                  'To schedule content, create a campaign: its posts go through review and approval first.',
                ),
              ),
            ],
            const SizedBox(height: 24),
          ],
        ),
      ),
    );
  }
}
