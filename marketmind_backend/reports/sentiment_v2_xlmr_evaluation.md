# Sentiment v2 (XLM-RoBERTa base): evaluation report

Run `sentiment_v2_xlmr_20261203`. Every number below is copied programmatically from the run's `metrics.json`, `calibration.json` and `baseline_comparison.json` (in this folder). **Nothing is estimated.**

**Status: research prototype.** It was evaluated only on held-out data and has not been validated for production use.

## 1. Model and training
**Base model**
- Repository: `FacebookAI/xlm-roberta-base` at revision `e73636d4f797dec63c3081bb6ed5c7b0bb3f2089`. License: MIT.
- Weights: safetensors only. Every base file was SHA-256 verified before training.

**Training data**
- The approved 24,000-row balanced subset of the cleaned train split: 4,000 per language × class. Subset SHA-256: `d38d54571f5c433cdb2811bfe0e4c57ef0840085f629eae5053c991d5a0838c7`.
- A selection holdout of 3,000 rows was drawn from the train split. It does not overlap the training rows, contains no HARD rows, and has 500 per language × class.
- The selection holdout was used **only** for:
  - checkpoint selection;
  - early stopping;
  - temperature calibration;
  - the low-confidence threshold.
- Validation and test were evaluated once, in full, after training.

**Configuration**
- Full fine-tuning; up to 3 epochs; batch 32; learning rate 2e-05; warmup 0.06; max length 128 tokens.
- fp16 on Tesla T4; seed 42.
- Evaluated every 150 steps; early-stopping patience 4.

**Run**
- 1,200 steps were run, out of 2,250 planned. Early stopping triggered.
- **Best checkpoint: step 600** (selection-holdout macro-F1 0.6873).
- Training time: 428 s.
- Versions: torch 2.14.1+cu130, transformers 5.24.0, pandas 3.0.5.

**Data checks**
- Validation and test rows in training: **0**.
- Selection rows in training, validation or test: **0**.
- HARD neutral rows: **0**.

| Step | Selection macro-F1 |
|---|---|
| 150 | 0.5934 |
| 300 | 0.6131 |
| 450 | 0.668 |
| 600 | 0.6873 |
| 750 | 0.6631 |
| 900 | 0.6719 |
| 1050 | 0.6462 |
| 1200 | 0.6855 |

## 2. Headline results (3-class; HARD excluded because it is binary)
| Split | Rows (3-class) | Macro-F1 | Accuracy | Macro-P | Macro-R | Arabic macro-F1 | English macro-F1 |
|---|---|---|---|---|---|---|---|
| validation | 130,440 | **0.6766** | 0.6816 | 0.6894 | 0.6814 | 0.6761 (n=20,574) | 0.6741 (n=109,866) |
| test | 141,724 | **0.6735** | 0.6769 | 0.6825 | 0.675 | 0.6776 (n=21,381) | 0.6709 (n=120,343) |

**What these numbers mean**
- Test is the reported score. Validation is a second, equally untouched check, and it agrees with test to within 0.004.
- Arabic and English perform similarly overall, but they fail in different ways (see §3).

## 3a. Test: per-class metrics and confusion matrices
**All 3-class rows (141,724)**

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| negative | 0.7862 | 0.6652 | 0.7207 | 54,575 |
| neutral | 0.4934 | 0.6439 | 0.5587 | 38,367 |
| positive | 0.7680 | 0.7159 | 0.7410 | 48,782 |

| true \ predicted | negative | neutral | positive |
|---|---|---|---|
| **negative** | 36,306 | 15,015 | 3,254 |
| **neutral** | 6,364 | 24,705 | 7,298 |
| **positive** | 3,507 | 10,353 | 34,922 |

**Arabic (21,381 rows): macro-F1 0.6776, accuracy 0.6747**

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| negative | 0.6246 | 0.7438 | 0.6790 | 6,080 |
| neutral | 0.6858 | 0.5992 | 0.6396 | 8,741 |
| positive | 0.7174 | 0.7111 | 0.7142 | 6,560 |

| true \ predicted | negative | neutral | positive |
|---|---|---|---|
| **negative** | 4,522 | 1,201 | 357 |
| **neutral** | 2,022 | 5,238 | 1,481 |
| **positive** | 696 | 1,199 | 4,665 |

**English (120,343 rows): macro-F1 0.6709, accuracy 0.6773**

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| negative | 0.8163 | 0.6554 | 0.7271 | 48,495 |
| neutral | 0.4587 | 0.6571 | 0.5403 | 29,626 |
| positive | 0.7764 | 0.7166 | 0.7453 | 42,222 |

| true \ predicted | negative | neutral | positive |
|---|---|---|---|
| **negative** | 31,784 | 13,814 | 2,897 |
| **neutral** | 4,342 | 19,467 | 5,817 |
| **positive** | 2,811 | 9,154 | 30,257 |

## 3b. Validation: per-class metrics and confusion matrices
**All 3-class rows (130,440)**

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| negative | 0.8027 | 0.6574 | 0.7228 | 50,546 |
| neutral | 0.4752 | 0.6732 | 0.5571 | 32,906 |
| positive | 0.7903 | 0.7136 | 0.7500 | 46,988 |

| true \ predicted | negative | neutral | positive |
|---|---|---|---|
| **negative** | 33,229 | 14,358 | 2,959 |
| **neutral** | 4,819 | 22,151 | 5,936 |
| **positive** | 3,351 | 10,106 | 33,531 |

**Arabic (20,574 rows): macro-F1 0.6761, accuracy 0.6733**

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| negative | 0.6173 | 0.7418 | 0.6739 | 5,766 |
| neutral | 0.6882 | 0.6046 | 0.6437 | 8,511 |
| positive | 0.7179 | 0.7034 | 0.7106 | 6,297 |

| true \ predicted | negative | neutral | positive |
|---|---|---|---|
| **negative** | 4,277 | 1,136 | 353 |
| **neutral** | 1,978 | 5,146 | 1,387 |
| **positive** | 673 | 1,195 | 4,429 |

**English (109,866 rows): macro-F1 0.6741, accuracy 0.6832**

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| negative | 0.8399 | 0.6465 | 0.7306 | 44,780 |
| neutral | 0.4345 | 0.6971 | 0.5353 | 24,395 |
| positive | 0.8027 | 0.7152 | 0.7564 | 40,691 |

| true \ predicted | negative | neutral | positive |
|---|---|---|---|
| **negative** | 28,952 | 13,222 | 2,606 |
| **neutral** | 2,841 | 17,005 | 4,549 |
| **positive** | 2,678 | 8,911 | 29,102 |

## 4. Dataset-level results (test)
| Dataset / language | Rows | Macro-F1 | Accuracy | Neg F1 | Neu F1 | Pos F1 |
|---|---|---|---|---|---|---|
| hard/ar | 9,295 | 0.9374 | 0.9374 | 0.9356 | n/a (binary) | 0.9392 |
| mls/ar | 20,526 | 0.6828 | 0.6798 | 0.6843 | 0.6446 | 0.7195 |
| mls/en | 108,093 | 0.6732 | 0.6827 | 0.7307 | 0.5332 | 0.7557 |
| semeval2017/ar | 855 | 0.5528 | 0.5509 | 0.5469 | 0.5177 | 0.5938 |
| semeval2017/en | 12,250 | 0.6281 | 0.6292 | 0.6947 | 0.5841 | 0.6056 |

## 5. HARD: separate binary evaluation (Arabic hotel reviews)
HARD has only negative and positive labels: ratings 1–2 are negative and 4–5 positive. No neutral labels were invented.

**How it is scored**
- The model can still answer neutral. Each neutral answer counts as an error.
- The neutral answers are reported as a separate share, not hidden.

**Results**
- Test: binary macro-F1 **0.9374**, accuracy 0.9374, neutral predicted for 0.02% of rows.
- Validation: binary macro-F1 0.931.

| Class | Precision | Recall | F1 | Support |
|---|---|---|---|---|
| negative | 0.9714 | 0.9024 | 0.9356 | 4,671 |
| positive | 0.9080 | 0.9728 | 0.9392 | 4,624 |

| true \ predicted | negative | neutral | positive |
|---|---|---|---|
| **negative** | 4,215 | 0 | 456 |
| **positive** | 124 | 2 | 4,498 |

## 6. Domain-level results (test, 3-class rows)
Macro-F1 is reported only when **all three classes have ≥ 100 test rows**. Other domains get per-class metrics only, with the limitation stated.

| Language / domain | Rows | Support (neg/neu/pos) | Macro-F1 | Accuracy | Neg F1 | Neu F1 | Pos F1 | Note |
|---|---|---|---|---|---|---|---|---|
| ar/company reviews | 3,212 | 1,256/167/1,789 | 0.6003 | 0.7593 | 0.7934 | 0.1876 | 0.8199 |  |
| ar/reviews (hotels, books, movies, products and a few airlines) | 9,955 | 3,313/3,321/3,321 | 0.6617 | 0.66 | 0.7116 | 0.5731 | 0.7003 |  |
| ar/tweets | 8,214 | 1,511/5,253/1,450 | 0.6348 | 0.6594 | 0.5455 | 0.7160 | 0.6430 |  |
| en/GPT reviews | 2,622 | 1,702/0/920 | not reported | 0.8539 | 0.8840 | — | 0.8229 | no neutral in test; per-class only |
| en/airlines reviews | 2,893 | 1,683/0/1,210 | not reported | 0.8721 | 0.8866 | — | 0.8602 | no neutral in test; per-class only |
| en/amazon reviews | 12,538 | 4,246/4,170/4,122 | 0.6509 | 0.6421 | 0.6499 | 0.5964 | 0.7063 |  |
| en/app reviews | 14,200 | 7,089/0/7,111 | not reported | 0.8586 | 0.8742 | — | 0.8528 | no neutral in test; per-class only |
| en/banking reviews | 500 | 484/0/16 | not reported | 0.96 | 0.9795 | — | 0.2609 | 97% negative; **no domain-level claim** |
| en/company reviews | 5,829 | 2,029/0/3,800 | not reported | 0.9506 | 0.9513 | — | 0.9636 | no neutral in test; per-class only |
| en/hotel reviews | 19,604 | 9,180/1,790/8,634 | 0.6089 | 0.6868 | 0.7361 | 0.2932 | 0.7975 |  |
| en/places reviews | 38,977 | 14,994/13,989/9,994 | 0.5625 | 0.5584 | 0.5626 | 0.5424 | 0.5824 |  |
| en/restaurant reviews | 10,717 | 3,047/3,691/3,979 | 0.6989 | 0.6918 | 0.7382 | 0.6243 | 0.7342 |  |
| en/tweets | 12,463 | 4,041/5,986/2,436 | 0.628 | 0.629 | 0.6952 | 0.5829 | 0.6058 |  |

**Reading the domain table**
- Accuracy in domains without neutral (app, airlines, company, GPT reviews) is **not comparable** to 3-class domains. Those reviews only need to be split into positive and negative, although the model can still answer neutral.
- Banking reviews have only 16 positive test rows. Their per-class numbers are shown for completeness, and no claim is made about banking performance.

## 7. Calibration and confidence threshold
- Temperature: **1.2055**. Fitted on the selection holdout only.
- Expected calibration error (ECE) on the selection holdout: 0.0532 before calibration, **0.0164** after.
- ECE after calibration on 3-class rows: test **0.0461**, validation 0.0463.
- Low-confidence threshold: **0.5**. The rule was to pick the lowest threshold at which predictions above it reach ≥ 85% accuracy while keeping ≥ 50% of rows. **That target could not be met**, so the default of 0.5 was kept.
  - At 0.5, the selection holdout keeps 81.6% of rows, and those rows are 74.2% accurate.
  - Predictions below the threshold are returned as `uncertain`. The service never turns them into a confident label, and they are left out of the sentiment distribution.

## 8. Comparison with the old baseline (same test rows)
The old model is the GloVe + MLP model trained on IMDB. It is English-only and binary (no neutral class).

**How the baseline is scored**
- Its 3-class scores count every neutral row as an error.
- Text it cannot handle, mainly Arabic, counts as an error.
- A second view uses only rows whose true label is positive or negative.

| Dataset / language | Rows | New macro-F1 | Baseline macro-F1 | New acc. (pos/neg rows) | Baseline acc. (pos/neg rows) | Baseline unsupported |
|---|---|---|---|---|---|---|
| hard/ar | 9,295 | 0.9374 | 0.0232 | binary | binary | 98.0% |
| mls/ar | 20,526 | 0.6828 | 0.0274 | 0.7359 | 0.0307 | 83.3% |
| mls/en | 108,093 | 0.6732 | 0.3465 | 0.6784 | 0.6124 | 0.3% |
| semeval2017/ar | 855 | 0.5528 | 0.1722 | 0.5344 | 0.4056 | 24.9% |
| semeval2017/en | 12,250 | 0.6281 | 0.2949 | 0.757 | 0.6349 | 0.1% |

## 9. Known weaknesses and limitations
1. **Neutral is the weakest class.**
   - Test neutral F1: 0.5587 overall (precision 0.4934, recall 0.6439).
   - English neutral precision is only 0.4587: the model over-predicts neutral for English.
     - 13,814 true-negative English rows were predicted neutral.
     - 9,154 true-positive English rows were predicted neutral.
   - So in English a neutral prediction is the least reliable output. The agents' neutral rule (R8) uses neutral only as a share signal.
2. **Arabic behaves differently.**
   - Arabic neutral precision is 0.6858 and recall 0.5992.
   - Arabic's main error is **true neutral predicted as negative**: 2,022 rows on test.
   - Arabic tweets (SemEval) are the hardest slice: test macro-F1 0.5528 on only 855 rows, so that estimate is uncertain.
3. **Domain and class are confounded.**
   - Several English domains have no neutral examples at all.
   - Hotel reviews have few neutrals, and neutral F1 there is only about 0.29 (precision about 0.20).
   - Mixed-sentiment reviews ("good room, bad service") are frequently labelled neutral.
4. **Places reviews (Yelp) are the weakest large English domain**, with test macro-F1 0.5625. Their labels come from star ratings, so 3-star reviews count as neutral even when their text is clearly positive or negative. Part of the error is label noise rather than model error.
5. **Long texts are truncated.** 14.5% of training texts exceed 128 tokens and are cut. The service uses the same 128-token limit, so long reviews are judged on their opening part only.
6. **The confidence threshold does not guarantee accuracy.** Even above the threshold, accuracy is about 74%, not the 85% target. Downstream decisions therefore need the `valid_for_decisions` gate and should not trust a single comment.
7. **The model was trained on 24,000 rows on a free T4.** It stopped at the best of 8 checkpoints after less than one epoch. More data or tuning would likely help, but that has not been measured.
8. **The model is a 556 MB fp16 checkpoint** and runs on CPU in float32. Expect around 50–60 ms per comment on a 2-core CPU. That figure comes from the earlier CPU benchmark of the same architecture, not from this checkpoint.

## 10. Files and integrity
**Locations**
- Drive: `MyDrive/MarketMind/sentiment_v2_xlmr_20261203`.
- PC: `%USERPROFILE%\Downloads\marketmind_data\models\sentiment_v2_xlmr_20261203`.
- Both copies were verified against `FILES_SHA256.json`.

| File | Bytes | SHA-256 |
|---|---|---|
| calibration.json | 262 | `1c2e5b4664c5a5544e7a23f4cc1e63a94fe52cccce4a793757542e4f9e9afc33` |
| config.json | 920 | `caba8b88db846188ba917387bc56b70a3419430eea527261de0db78b70423f2f` |
| metrics.json | 61,694 | `1ccc969ac056402efce45c8cffc78d77e38b326541e6211c824da6e8d9292490` |
| model.safetensors | 556,116,054 | `4c2579724909a3cd60b80072986b21c703e52ec20a22c89b89e98e1c22415b2b` |
| model_card.json | 1,709 | `1dec1c8dce691c0f228a3d947ec5aaeed5ed6fd3e8336e16377e7f2beb0feaca` |
| test_predictions.parquet | 10,577,193 | `9ea735468dd5094bbd85058f353dfc35c3797af8c94696aeedc67a66b0446f5a` |
| tokenizer.json | 17,098,339 | `b7c3dd928f1e48cb67c2af5f9f7754e20704ed2ea20e7cb0b30ada3a4140532b` |
| tokenizer_config.json | 342 | `0f078f36a89267073a1e44353823c663117b1e6dfbbda07680cdca9bbe94ba61` |
| train_log.json | 984 | `247337e88617e8ca152c57047cffbdce9ed93a6bf72011545842dbd01be9c92e` |
| train_stdout.log | 4,550 | `9f2736b2772737c8e3089b0e32e79123917a4ea101ca47aa3545c2d7a8783acd` |
| training_config.json | 3,065 | `9947115acaf5887127e984f28cbc14e188847ea82ca4eef41ae873a6a5e55ee2` |
| training_subset_manifest.parquet | 1,718,700 | `e1c11059a0d5b58ded1cb1b3abfc7fc348dbcd2496bbd90152c8a1b7158f1c4d` |
| validation_predictions.parquet | 9,848,676 | `c92edebeed8116f75a29bd13921691a1535113195b835dc7d02bc10ae590b593` |
