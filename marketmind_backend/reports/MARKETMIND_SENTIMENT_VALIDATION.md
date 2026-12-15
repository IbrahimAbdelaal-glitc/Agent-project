# MarketMind AI: sentiment model validation (`sentiment_v2_xlmr_20261203`)

**Date:** 2026-12-15.

**Model:**
- XLM-RoBERTa-base (`FacebookAI/xlm-roberta-base`, pinned revision, MIT), fine-tuned on Colab on 2026-12-03.
- 3 classes (negative / neutral / positive), Arabic and English.
- Calibrated: temperature 1.2055; predictions with confidence < 0.5 are `uncertain`.
- Weights: `model.safetensors`, 556,116,054 bytes, sha256 `4c257972…5b2b`.

## 1. Held-out evaluation (independent labelled test set)

**Source:** `reports/sentiment_v2_xlmr_20261203/metrics.json`, written by `ml/sentiment/train.py` on 2026-12-03.
- These numbers were **not re-computed today**: the test parquet and the model live outside the folders connected to this session.
- Leakage checks in the same file are all 0 (training rows in validation/test; selection rows in training/val/test).
- Test set: 151,019 rows. **3-class rows: 141,724.** HARD (Arabic hotel reviews, 9,295 rows) is binary and evaluated separately.

### Overall 3-class (n = 141,724)

| | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| negative | 0.786 | 0.665 | 0.721 | 54,575 |
| neutral | **0.493** | 0.644 | **0.559** | 38,367 |
| positive | 0.768 | 0.716 | 0.741 | 48,782 |
| **macro** | 0.683 | 0.675 | **0.674** | accuracy 0.677 |

**Confusion matrix** (rows = true, columns = predicted):

| true \ pred | negative | neutral | positive |
|---|---|---|---|
| negative | 36,306 | 15,015 | 3,254 |
| neutral | 6,364 | 24,705 | 7,298 |
| positive | 3,507 | 10,353 | 34,922 |

### By language

| Language | n | Macro-F1 | Accuracy | Neutral P / R / F1 |
|---|---|---|---|---|
| Arabic | 21,381 | **0.678** | 0.675 | 0.686 / 0.599 / 0.640 |
| English | 120,343 | **0.671** | 0.677 | **0.459** / 0.657 / 0.540 |

### By dataset (test macro-F1)

| Dataset | Macro-F1 |
|---|---|
| MLS en | 0.673 (n 108,093) |
| MLS ar | 0.683 (n 20,526) |
| SemEval-2017 en (tweets) | 0.628 (n 12,250) |
| SemEval-2017 ar (tweets) | **0.553** (n 855) |
| HARD ar (binary) | 0.937. Neutral predicted for only 0.02% of these binary reviews |

### Calibration and uncertainty

| Measure | Value |
|---|---|
| ECE before calibration (selection holdout) | 0.053 |
| ECE after calibration (selection holdout) | 0.016 |
| ECE on the test set, calibrated | 0.046 |
| Coverage at threshold 0.5 | **81.6%**, so **18.4% of predictions are `uncertain`** |
| Accuracy on the covered predictions | 74.2% |

The 85%-accuracy target for choosing the threshold could not be met, so the default threshold of 0.5 was kept.

## 2. Neutral-class limitations

- **English neutral precision is 0.46:** more than half of English "neutral" predictions are really negative or positive. Of 48,495 true negatives, 13,814 (28%) were called neutral.
- **Arabic:** true neutral is often predicted negative (2,022 of 8,741).
- **Neutral exists only in some training domains** (MLS GPT, airline, app, banking and company reviews have none), so the class is confounded with domain.
- **Questions and price enquiries** are not reliably neutral (see §3).

## 3. Behaviour on REAL platform comments (2026-12-15) [PC-REAL]

These are 16 real comments fetched from the Facebook Page and the Instagram account through the official API. All were written by the app admin, so this is **not an accuracy measurement**: it shows how the model behaves on real platform text.

| Platform | Comment | Model label (confidence) | Plausible label | OK? |
|---|---|---|---|---|
| FB | loved it | positive (0.92) | positive | ✅ |
| FB | nice | positive (0.93) | positive | ✅ |
| FB | good | positive (0.93) | positive | ✅ |
| FB | bad | negative (0.69) | negative | ✅ |
| FB | hate it | negative (0.74) | negative | ✅ |
| FB | فكرة ممتازة، بالتوفيق | positive (0.86) | positive | ✅ |
| FB | الخدمة بطيئة جداً ومش واضحة | negative (0.93) | negative | ✅ |
| FB | متاح امتى؟ | uncertain (0.46) | neutral (question) | ✅ abstained |
| FB | How much does it cost? | **negative (0.90)** | neutral (question) | ❌ |
| IG | nice | positive (0.93) | positive | ✅ |
| IG | جامد | positive (0.56) | positive (slang) | ✅ low confidence |
| IG | وحش | negative (0.52) | negative | ✅ low confidence |
| IG | امتي؟ | neutral (0.50) | neutral | ✅ borderline |
| IG | ؟؟ | neutral (0.51) | neutral | ✅ borderline |
| IG | بكام | **negative (0.56)** | neutral (price question) | ❌ |
| IG | ودي | **negative (0.78)** | unclear (very short, ambiguous) | ❌ / ? |

**Summary:** 12 of 16 match the plausible label, 1 abstained correctly, and 2–3 are wrong.
- Both clear errors are **questions predicted as negative**, one of them with high confidence (0.90). This affected Agent 4: the negative share on Facebook rose from 37.5% to 50%.
- Egyptian-dialect one-word comments sit right at the 0.5 threshold.

Recommendations:
- Treat questions (`?` / `؟` or price words) as neutral **before** sentiment, or exclude them from the sentiment share. The question rule R7 already detects them.
- Retrain with dialect and question data (needs approval).

## 4. Runtime on the user's PC (measured 2026-12-15)

Source: `scripts/bench_sentiment.py` → `reports/sentiment_bench_20261215.json`. Windows 11, Intel CPU, Python 3.13.7.

| Measure | Value |
|---|---|
| Load time | **8.1 s**, with SHA-256 checksums verified, `fallback_reason = null` |
| Warm latency per comment | median **20.6 ms**, p95 26.3 ms |
| Batch of 32 | 256 ms |
| Memory | about **1.76 GB** after load (200 MB before) |

**Re-run on the 16 real comments (same PC, same model):** 15 confident and 1 uncertain. The confident comments are negative 7, neutral 2, positive 6; the languages are en 7, ar 9. "متاح امتى؟" leans negative at 0.46, below the 0.5 threshold, so it is reported as uncertain. All 16 results match the labels stored by the live pipeline: the database stores comment 7 as `uncertain` (checked read-only against `data/marketmind.db`).

The **PC test suite with the real model passed: 153 passed, 2 skipped** (`reports/pytest_windows_20261215.txt`).

## 5. Integration checks

| Check | Result |
|---|---|
| Model and tokenizer loading; safetensors only | ✅ PC backend log 2026-12-15: `sentiment_engine=transformer_v2 model=sentiment_v2_xlmr_20261203 fallback=None`. The app showed "Sentiment model … loaded" |
| Checksum verification | ✅ `SENTIMENT_V2_VERIFY_CHECKSUMS=true`; a mismatch is refused (container tests `test_sentiment_integration.py`) |
| Model loaded once and reused | ✅ Singleton service; preload at startup |
| Agent 3 uses it on real comments | ✅ [PC-REAL]: labels and confidences stored per comment in the DB |
| No silent GloVe/mock fallback | ✅ `fallback=None` on the PC. A fallback would be reported in status and in the logs |
| Shown in Flutter | ✅ Audience screen: distribution, uncertain count, languages, model macro-F1, limitations text |


## Note 2026-12-16 (TikTok)
TikTok comments are not available through TikTok's API for this app (Sandbox, private posts), so the sentiment model has **no TikTok input**. All real-comment results above are from Facebook and Instagram.


## Final audit check (2026-12-16)
- **Metrics re-checked:** the numbers in §1 match `reports/sentiment_v2_xlmr_20261203/metrics.json` and `model_card.json` (test macro-F1 0.6735; ar 0.6776; en 0.6709; temperature 1.2055).
- **PC tests:** with the real model, **173 passed, 2 skipped**. The 15 real-model tests ran; the 2 skips are the GloVe baseline. No mock or fallback replaced the model.
- **Real comments:** the DB now holds 18 (FB 11, IG 7). Meta returned no author for the 2 Facebook comments fetched last, so their origin is unverified. They are not part of the 16-comment table above.
