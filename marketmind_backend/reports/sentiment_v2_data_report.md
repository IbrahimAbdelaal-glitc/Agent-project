# Sentiment v2 - data report (before training)

Generated 2026-12-03 by `ml.sentiment.data_prep` (all 3 MLS train shards). Raw reports: `sentiment_v2_prep_report.json` and `sentiment_v2_subset_report.json`.
No model was trained, and no model files were changed.

## 1. Input files (pinned, SHA-256 verified on the PC and again in the workspace)
| File | Bytes | SHA-256 | Raw labels in file (all languages) |
|---|---|---|---|
| mls_train_0 | 248,901,261 | 08b904f9…7cf8 | positive only (1,049,160) |
| mls_train_1 | 228,164,972 | 626dd6e4…c5e0 | neutral 833,209 / positive 115,878 / negative 100,072 |
| mls_train_2 | 313,540,168 | 0874cb9f…ecc9 | negative only (1,049,159) |
| mls_validation | 99,050,108 | f27cce27…515c | neg 143,654 / neu 104,151 / pos 145,630 |
| mls_test | 98,652,250 | aa84e2c8…0952 | neg 143,654 / neu 104,152 / pos 145,630 |

The MLS train shards are sorted by label, so all three shards are required.
SemEval-2017 (TweetEval en / XLM-T ar) and HARD (balanced-reviews.txt, 105,698 rows) were used as before.

## 2. Cleaning, duplicates and conflicts
- Arabic/English MLS rows loaded: 1,728,235. After the domain filter: 208,375 Arabic and 1,127,120 English.
- Rows dropped from irrelevant MLS domains: 392,740. All of them are English: books reviews 11,994, company news 3,832, courses reviews 8,128, emotion 100,000, employee reviews 997, finance 34,079, finance news 1,114, movie reviews 61,881, products reviews, films reviews, wiki 170,715.
- Empty or too short: 127. Invalid labels: 0.
- Script/language mismatch removed: hard/ar 498, mls/ar 701, mls/en 2,628, semeval2017/ar 53, semeval2017/en 6.
- Conflicting labels (same normalised text with different labels; every copy removed): 43,355 rows in 19,870 groups.
- Duplicates removed (exact + near, one row kept per group across ALL datasets and splits, test copy preferred): 28,127. Of these, 25,264 were exact.
- **Final clean rows: 1,428,630**

### Removals by dataset / split / language

|                                       |   conflicting removed |
|:--------------------------------------|----------------------:|
| ('hard', '(before HARD split)', 'ar') |                   133 |
| ('mls', 'test', 'ar')                 |                   134 |
| ('mls', 'test', 'en')                 |                  4152 |
| ('mls', 'train', 'ar')                |                  1031 |
| ('mls', 'train', 'en')                |                 33440 |
| ('mls', 'validation', 'ar')           |                   129 |
| ('mls', 'validation', 'en')           |                  4250 |
| ('semeval2017', 'test', 'en')         |                    21 |
| ('semeval2017', 'train', 'ar')        |                     2 |
| ('semeval2017', 'train', 'en')        |                    62 |
| ('semeval2017', 'validation', 'en')   |                     1 |

|                                     |   duplicates removed |
|:------------------------------------|---------------------:|
| ('hard', 'test', 'ar')              |                  206 |
| ('hard', 'train', 'ar')             |                14198 |
| ('hard', 'validation', 'ar')        |                  437 |
| ('mls', 'test', 'ar')               |                  136 |
| ('mls', 'test', 'en')               |                  143 |
| ('mls', 'train', 'ar')              |                 6535 |
| ('mls', 'train', 'en')              |                 4943 |
| ('mls', 'validation', 'ar')         |                  342 |
| ('mls', 'validation', 'en')         |                  378 |
| ('semeval2017', 'test', 'ar')       |                    1 |
| ('semeval2017', 'test', 'en')       |                    7 |
| ('semeval2017', 'train', 'ar')      |                  387 |
| ('semeval2017', 'train', 'en')      |                  228 |
| ('semeval2017', 'validation', 'ar') |                   33 |
| ('semeval2017', 'validation', 'en') |                  153 |

Test sets get no added rows. They only lose their own duplicates and rows whose text appears elsewhere with a different label.

## 3. Leakage check (all must be 0)
- Near-duplicate groups in more than one split: **0**
- Exact normalised texts in more than one split: **0**
- HARD hotels in more than one split: **0**
- Training-subset rows whose text appears in validation/test: **0**

## 4. HARD binary labels
- Labels present: ['negative', 'positive'], scheme ['binary'], neutral rows **0**.
- Ratings 1-2 map to negative and 4-5 to positive. The balanced file has no rating-3 reviews, so no neutral labels are invented.
- Evaluation scores HARD as binary (negative/positive) and leaves it out of the 3-class macro-F1.

## 5. Split x language x class

|                      |   negative |   neutral |   positive |   total |
|:---------------------|-----------:|----------:|-----------:|--------:|
| ('train', 'ar')      |      76122 |     66732 |      88261 |  231115 |
| ('train', 'en')      |     361138 |    209762 |     335431 |  906331 |
| ('validation', 'ar') |      10475 |      8511 |      11313 |   30299 |
| ('validation', 'en') |      44780 |     24395 |      40691 |  109866 |
| ('test', 'ar')       |      10751 |      8741 |      11184 |   30676 |
| ('test', 'en')       |      48495 |     29626 |      42222 |  120343 |
| ('total', '')        |     551761 |    347767 |     529102 | 1428630 |

## 6. Split x language x dataset

|                      |   hard |     mls |   semeval2017 |   total |
|:---------------------|-------:|--------:|--------------:|--------:|
| ('train', 'ar')      |  71191 |  158506 |          1418 |  231115 |
| ('train', 'en')      |      0 |  861006 |         45325 |  906331 |
| ('validation', 'ar') |   9725 |   20290 |           284 |   30299 |
| ('validation', 'en') |      0 |  108020 |          1846 |  109866 |
| ('test', 'ar')       |   9295 |   20526 |           855 |   30676 |
| ('test', 'en')       |      0 |  108093 |         12250 |  120343 |
| ('total', '')        |  90211 | 1276441 |         61978 | 1428630 |

## 7. Dataset x language x split x class

|                                     |   negative |   neutral |   positive |
|:------------------------------------|-----------:|----------:|-----------:|
| ('hard', 'ar', 'test')              |       4671 |         0 |       4624 |
| ('hard', 'ar', 'train')             |      31852 |         0 |      39339 |
| ('hard', 'ar', 'validation')        |       4709 |         0 |       5016 |
| ('mls', 'ar', 'test')               |       5791 |      8453 |       6282 |
| ('mls', 'ar', 'train')              |      43794 |     66252 |      48460 |
| ('mls', 'ar', 'validation')         |       5673 |      8414 |       6203 |
| ('mls', 'en', 'test')               |      44532 |     23706 |      39855 |
| ('mls', 'en', 'train')              |     354148 |    189199 |     317659 |
| ('mls', 'en', 'validation')         |      44495 |     23589 |      39936 |
| ('semeval2017', 'ar', 'test')       |        289 |       288 |        278 |
| ('semeval2017', 'ar', 'train')      |        476 |       480 |        462 |
| ('semeval2017', 'ar', 'validation') |         93 |        97 |         94 |
| ('semeval2017', 'en', 'test')       |       3963 |      5920 |       2367 |
| ('semeval2017', 'en', 'train')      |       6990 |     20563 |      17772 |
| ('semeval2017', 'en', 'validation') |        285 |       806 |        755 |

## 8.1 Domain x class - train

|                                                                        |   negative |   neutral |   positive |   total |
|:-----------------------------------------------------------------------|-----------:|----------:|-----------:|--------:|
| ('ar', 'company reviews')                                              |       9966 |      1330 |      13769 |   25065 |
| ('ar', 'hotel reviews')                                                |      31852 |         0 |      39339 |   71191 |
| ('ar', 'reviews (hotels, books, movies, products and a few airlines)') |      24727 |     26557 |      26111 |   77395 |
| ('ar', 'tweets')                                                       |       9577 |     38845 |       9042 |   57464 |
| ('en', 'GPT reviews')                                                  |      13401 |         0 |       7208 |   20609 |
| ('en', 'airlines reviews')                                             |      13452 |         0 |       9680 |   23132 |
| ('en', 'amazon reviews')                                               |      33398 |     33614 |      33506 |  100518 |
| ('en', 'app reviews')                                                  |      56496 |         0 |      55946 |  112442 |
| ('en', 'banking reviews')                                              |       3866 |         0 |        127 |    3993 |
| ('en', 'company reviews')                                              |      16231 |         0 |      30373 |   46604 |
| ('en', 'hotel reviews')                                                |      73096 |     14255 |      69336 |  156687 |
| ('en', 'places reviews')                                               |     119920 |    111849 |      79895 |  311664 |
| ('en', 'restaurant reviews')                                           |      24266 |     29442 |      31550 |   85258 |
| ('en', 'tweets')                                                       |       7012 |     20602 |      17810 |   45424 |
| ('total', '')                                                          |     437260 |    276494 |     423692 | 1137446 |

## 8.2 Domain x class - validation

|                                                                        |   negative |   neutral |   positive |   total |
|:-----------------------------------------------------------------------|-----------:|----------:|-----------:|--------:|
| ('ar', 'company reviews')                                              |       1263 |       170 |       1770 |    3203 |
| ('ar', 'hotel reviews')                                                |       4709 |         0 |       5016 |    9725 |
| ('ar', 'reviews (hotels, books, movies, products and a few airlines)') |       3202 |      3319 |       3294 |    9815 |
| ('ar', 'tweets')                                                       |       1301 |      5022 |       1233 |    7556 |
| ('en', 'GPT reviews')                                                  |       1671 |         0 |        909 |    2580 |
| ('en', 'airlines reviews')                                             |       1682 |         0 |       1211 |    2893 |
| ('en', 'amazon reviews')                                               |       4318 |      4181 |       4330 |   12829 |
| ('en', 'app reviews')                                                  |       7083 |         0 |       7078 |   14161 |
| ('en', 'banking reviews')                                              |        483 |         0 |         16 |     499 |
| ('en', 'company reviews')                                              |       2029 |         0 |       3797 |    5826 |
| ('en', 'hotel reviews')                                                |       9160 |      1729 |       8634 |   19523 |
| ('en', 'places reviews')                                               |      14988 |     13982 |       9995 |   38965 |
| ('en', 'restaurant reviews')                                           |       3044 |      3691 |       3965 |   10700 |
| ('en', 'tweets')                                                       |        322 |       812 |        756 |    1890 |
| ('total', '')                                                          |      55255 |     32906 |      52004 |  140165 |

## 8.3 Domain x class - test

|                                                                        |   negative |   neutral |   positive |   total |
|:-----------------------------------------------------------------------|-----------:|----------:|-----------:|--------:|
| ('ar', 'company reviews')                                              |       1256 |       167 |       1789 |    3212 |
| ('ar', 'hotel reviews')                                                |       4671 |         0 |       4624 |    9295 |
| ('ar', 'reviews (hotels, books, movies, products and a few airlines)') |       3313 |      3321 |       3321 |    9955 |
| ('ar', 'tweets')                                                       |       1511 |      5253 |       1450 |    8214 |
| ('en', 'GPT reviews')                                                  |       1702 |         0 |        920 |    2622 |
| ('en', 'airlines reviews')                                             |       1683 |         0 |       1210 |    2893 |
| ('en', 'amazon reviews')                                               |       4246 |      4170 |       4122 |   12538 |
| ('en', 'app reviews')                                                  |       7089 |         0 |       7111 |   14200 |
| ('en', 'banking reviews')                                              |        484 |         0 |         16 |     500 |
| ('en', 'company reviews')                                              |       2029 |         0 |       3800 |    5829 |
| ('en', 'hotel reviews')                                                |       9180 |      1790 |       8634 |   19604 |
| ('en', 'places reviews')                                               |      14994 |     13989 |       9994 |   38977 |
| ('en', 'restaurant reviews')                                           |       3047 |      3691 |       3979 |   10717 |
| ('en', 'tweets')                                                       |       4041 |      5986 |       2436 |   12463 |
| ('total', '')                                                          |      59246 |     38367 |      53406 |  151019 |

## 9. Source x split

|                                                                                                        |   train |   validation |   test |
|:-------------------------------------------------------------------------------------------------------|--------:|-------------:|-------:|
| ('ar', 'hard_balanced')                                                                                |   71191 |         9725 |   9295 |
| ('ar', 'https://huggingface.co/datasets/tyqiangz/multilingual-sentiments')                             |       0 |          172 |    245 |
| ('ar', 'https://www.kaggle.com/competitions/arabic-sentiment-analysis-2021-kaust/data')                |   56046 |         7100 |   7114 |
| ('ar', 'https://www.kaggle.com/datasets/abedkhooli/arabic-100k-reviews')                               |   77395 |         9815 |   9955 |
| ('ar', 'https://www.kaggle.com/datasets/fahdseddik/arabic-company-reviews')                            |   25065 |         3203 |   3212 |
| ('ar', 'semeval2017_ar_xlmt')                                                                          |    1418 |          284 |    855 |
| ('en', 'https://huggingface.co/datasets/Andyrasika/amazon-sentiment-dataset')                          |   31970 |         3996 |   3998 |
| ('en', 'https://huggingface.co/datasets/Gopalatius/google-play-review')                                |   20816 |         2607 |   2607 |
| ('en', 'https://huggingface.co/datasets/Yelp/yelp_review_full')                                        |  311664 |        38965 |  38977 |
| ('en', 'https://huggingface.co/datasets/ccerpas/sentiment-banking-1')                                  |    3993 |          499 |    500 |
| ('en', 'https://huggingface.co/datasets/jniimi/tripadvisor-review-rating')                             |   44028 |         5461 |   5506 |
| ('en', 'https://huggingface.co/datasets/mteb/amazon_reviews_multi')                                    |   68548 |         8833 |   8540 |
| ('en', 'https://huggingface.co/datasets/sabulaban/sentiment')                                          |  112659 |        14062 |  14098 |
| ('en', 'https://huggingface.co/datasets/tyqiangz/multilingual-sentiments')                             |      99 |           44 |    213 |
| ('en', 'https://www.kaggle.com/competitions/sentiment-analysis-company-reviews/data?select=train.csv') |   46604 |         5826 |   5829 |
| ('en', 'https://www.kaggle.com/datasets/ashishkumarak/chatgpt-reviews-daily-updated')                  |   20609 |         2580 |   2622 |
| ('en', 'https://www.kaggle.com/datasets/ashishkumarak/play-store-reviews-facebook')                    |   29275 |         3688 |   3733 |
| ('en', 'https://www.kaggle.com/datasets/bwandowando/grab-app-reviews-from-google-store')               |   30482 |         3870 |   3863 |
| ('en', 'https://www.kaggle.com/datasets/choonkhonng/malaysia-restaurant-review-datasets')              |   85258 |        10700 |  10717 |
| ('en', 'https://www.kaggle.com/datasets/kanchana1990/singapore-airlines-reviews')                      |    7191 |          899 |    899 |
| ('en', 'https://www.kaggle.com/datasets/khushipitroda/airline-reviews')                                |   15941 |         1994 |   1994 |
| ('en', 'https://www.kaggle.com/datasets/mfaaris/spotify-app-reviews-2022')                             |   31869 |         3996 |   3997 |
| ('en', 'semeval2017_en_tweeteval')                                                                     |   45325 |         1846 |  12250 |

## 10. Approved training subset (XLM-R, Colab) (`--per-lang-label 4000 --hard-share 0.25 --per-source-cap 3000`)

- Rows: 24,000. Every row is from the train split; validation and test are untouched.

| language   |   negative |   neutral |   positive |   total |
|:-----------|-----------:|----------:|-----------:|--------:|
| ar         |       4000 |      4000 |       4000 |   12000 |
| en         |       4000 |      4000 |       4000 |   12000 |
| total      |       8000 |      8000 |       8000 |   24000 |

|                       |   negative |   neutral |   positive |
|:----------------------|-----------:|----------:|-----------:|
| ('ar', 'hard')        |       1000 |         0 |       1000 |
| ('ar', 'mls')         |       2849 |      3757 |       2853 |
| ('ar', 'semeval2017') |        151 |       243 |        147 |
| ('en', 'mls')         |       3710 |      3295 |       3715 |
| ('en', 'semeval2017') |        290 |       705 |        285 |

|                                                                        |   negative |   neutral |   positive |   total |
|:-----------------------------------------------------------------------|-----------:|----------:|-----------:|--------:|
| ('ar', 'company reviews')                                              |        924 |       676 |        944 |    2544 |
| ('ar', 'hotel reviews')                                                |       1000 |         0 |       1000 |    2000 |
| ('ar', 'reviews (hotels, books, movies, products and a few airlines)') |        964 |      1533 |        948 |    3445 |
| ('ar', 'tweets')                                                       |       1112 |      1791 |       1108 |    4011 |
| ('en', 'GPT reviews')                                                  |        280 |         0 |        286 |     566 |
| ('en', 'airlines reviews')                                             |        384 |         0 |        600 |     984 |
| ('en', 'amazon reviews')                                               |        296 |      1134 |        298 |    1728 |
| ('en', 'app reviews')                                                  |       1123 |         0 |       1117 |    2240 |
| ('en', 'banking reviews')                                              |        297 |         0 |          8 |     305 |
| ('en', 'company reviews')                                              |        278 |         0 |        257 |     535 |
| ('en', 'hotel reviews')                                                |        515 |       736 |        607 |    1858 |
| ('en', 'places reviews')                                               |        259 |       729 |        274 |    1262 |
| ('en', 'restaurant reviews')                                           |        277 |       687 |        267 |    1231 |
| ('en', 'tweets')                                                       |        291 |       714 |        286 |    1291 |
| ('total', '')                                                          |       8000 |      8000 |       8000 |   24000 |

|                                                                                                        |   negative |   neutral |   positive |   total |
|:-------------------------------------------------------------------------------------------------------|-----------:|----------:|-----------:|--------:|
| ('ar', 'hard_balanced')                                                                                |       1000 |         0 |       1000 |    2000 |
| ('ar', 'https://www.kaggle.com/competitions/arabic-sentiment-analysis-2021-kaust/data')                |        961 |      1548 |        961 |    3470 |
| ('ar', 'https://www.kaggle.com/datasets/abedkhooli/arabic-100k-reviews')                               |        964 |      1533 |        948 |    3445 |
| ('ar', 'https://www.kaggle.com/datasets/fahdseddik/arabic-company-reviews')                            |        924 |       676 |        944 |    2544 |
| ('ar', 'semeval2017_ar_xlmt')                                                                          |        151 |       243 |        147 |     541 |
| ('en', 'https://huggingface.co/datasets/Andyrasika/amazon-sentiment-dataset')                          |          0 |       721 |          0 |     721 |
| ('en', 'https://huggingface.co/datasets/Gopalatius/google-play-review')                                |        282 |         0 |        296 |     578 |
| ('en', 'https://huggingface.co/datasets/Yelp/yelp_review_full')                                        |        259 |       729 |        274 |    1262 |
| ('en', 'https://huggingface.co/datasets/ccerpas/sentiment-banking-1')                                  |        297 |         0 |          8 |     305 |
| ('en', 'https://huggingface.co/datasets/jniimi/tripadvisor-review-rating')                             |        249 |       736 |        310 |    1295 |
| ('en', 'https://huggingface.co/datasets/mteb/amazon_reviews_multi')                                    |        296 |       413 |        298 |    1007 |
| ('en', 'https://huggingface.co/datasets/sabulaban/sentiment')                                          |        266 |         0 |        297 |     563 |
| ('en', 'https://huggingface.co/datasets/tyqiangz/multilingual-sentiments')                             |          1 |         9 |          1 |      11 |
| ('en', 'https://www.kaggle.com/competitions/sentiment-analysis-company-reviews/data?select=train.csv') |        278 |         0 |        257 |     535 |
| ('en', 'https://www.kaggle.com/datasets/ashishkumarak/chatgpt-reviews-daily-updated')                  |        280 |         0 |        286 |     566 |
| ('en', 'https://www.kaggle.com/datasets/ashishkumarak/play-store-reviews-facebook')                    |        277 |         0 |        274 |     551 |
| ('en', 'https://www.kaggle.com/datasets/bwandowando/grab-app-reviews-from-google-store')               |        293 |         0 |        266 |     559 |
| ('en', 'https://www.kaggle.com/datasets/choonkhonng/malaysia-restaurant-review-datasets')              |        277 |       687 |        267 |    1231 |
| ('en', 'https://www.kaggle.com/datasets/kanchana1990/singapore-airlines-reviews')                      |        126 |         0 |        308 |     434 |
| ('en', 'https://www.kaggle.com/datasets/khushipitroda/airline-reviews')                                |        258 |         0 |        292 |     550 |
| ('en', 'https://www.kaggle.com/datasets/mfaaris/spotify-app-reviews-2022')                             |        271 |         0 |        281 |     552 |
| ('en', 'semeval2017_en_tweeteval')                                                                     |        290 |       705 |        285 |    1280 |
| ('total', '')                                                                                          |       8000 |      8000 |       8000 |   24000 |

> Correction (2026-12-03 23:20): the first version of this table showed only HARD. pandas 3 `groupby().apply()` drops the grouping column, so the `source` value was lost for 22,000 rows. Fixed in `build_training_subset`. The selected rows are unchanged (subset SHA-256 `d38d54571f5c433cdb2811bfe0e4c57ef0840085f629eae5053c991d5a0838c7` before and after).

## 11. Imbalance check

### Class shares in the full train split (%)

| language   |   negative |   neutral |   positive |
|:-----------|-----------:|----------:|-----------:|
| ar         |       32.9 |      28.9 |       38.2 |
| en         |       39.8 |      23.1 |       37   |

- **Class imbalance:** moderate. English neutral is 23.1%; the largest class is about 1.7x the smallest. The training subset is exactly balanced (4,000 per language x class).
- **Language imbalance:** English train is 3.9x Arabic. The subset fixes this with equal language x class cells. Arabic test has 30,676 rows, so Arabic is evaluated on its own.
- **Domain imbalance (English):** places reviews (Yelp) are 34% of English train rows. In the subset, the per-source cap keeps every source at or below 3,000 per cell.
- **Domain imbalance (Arabic):** hotel content (HARD + Arabic 100K reviews) is 64% of Arabic train. In the subset HARD is capped at 25% of the Arabic negative/positive cells.
- **Domain and class are confounded (most important):** neutral exists only in some domains.
  - Arabic neutral comes from tweets (KAUST) and Arabic 100K reviews, with very few company reviews.
  - English GPT, airline, app, banking and company reviews have **no neutral at all**.
  - The model could learn 'tweet style = neutral'. Per-domain results must therefore be read per class, and domains without neutral are scored only on their true classes.
- **Banking reviews (English)** are 97% negative (3,866 negative vs 127 positive in train; 484 vs 16 in test). Too skewed for a fair per-domain score.
- **SemEval Arabic** is small: 1,418 train, 284 validation and 855 test after cleaning. Its test set is still reported separately.
- **MLS label noise:** MLS labels for review sites come from star ratings (for example, Yelp 3 stars = neutral). This is expected noise, and HARD and SemEval act as cleaner checks.

## 12. Decisions needed before training
1. Approve the training subset above for the CPU run (multilingual-e5-small) and/or the Colab run (xlm-roberta-base, `--per-lang-label 60000`).
2. Banking reviews: keep them in training (default) but exclude them from per-domain claims? Or drop the domain entirely?
3. Report per-domain macro-F1 only for domains that have all 3 classes in test, and use per-class recall for the others (recommended).
