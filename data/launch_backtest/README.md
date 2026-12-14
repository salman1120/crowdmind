# Blinded product-launch backtest

The corpus contains 30 historical launches, 14 in India and 16 international products evaluated at their US launch. Each market group is balanced by outcome. The cases were selected retrospectively for clear public records. Success means documented material adoption or sustained commercial availability. Failure means documented withdrawal, severe underperformance, or failure to fulfil the proposed launch. The evidence sources cover different follow-up periods. Some closures involved an acquisition, a market exit, or regulation.

- [Blinded briefs](briefs.json) contains the launch-day offer, launch price and redacted facts. The facts paraphrase contemporaneous announcements or reporting. They may share a single launch source and are not customer reviews.
- [Answer key and sources](outcomes.json) contains the product names, launch dates, contemporaneous source links, retrospective outcome evidence, and labels. The runner loads this file only for scoring. Product details can still reveal familiar launches to a pretrained model.
- India prices are nominal launch INR. US prices are converted with the prior complete calendar year's mean INR/USD exchange rate, rounded to the nearest rupee. The original price and billing terms are visible to both methods. This conversion is an input convention. It does not convert the Indian persona incomes to historical or US incomes. [Federal Reserve exchange-rate series](https://fred.stlouisfed.org/series/AEXINUS)

Run from the repository root with the API dependencies installed. Live collection requires the Q5 persona calibration code and configured Groq and Upstash credentials. The optional Gemini fallback uses `GEMINI_API_KEY` when set. Scoring the saved forecasts requires no credentials.

```sh
python -m scripts.backtest_launches --output /tmp/crowdmind-launch-observations.jsonl --gemini-fallback
python -m scripts.backtest_launches --output data/launch_backtest/observations.jsonl --score-only
```

Crowd Mind runs the calibrated five-person graph with a fixed profile seed per case. The research adapter gives every persona the same five launch-day facts and makes no retrieval calls to current sources. The plain method sends one standalone forecast request with the same blinded information. Accuracy thresholds are 35% panel BUY and 50% plain-model success probability. The majority rule breaks the balanced class tie in favor of success and uses 0.5 probability for Brier scoring. For Crowd Mind, the observed panel BUY fraction is used as the success-probability proxy for Brier scoring. Scores require all 30 paired observations. The runner saves forecasts and intermediate structured responses so an interrupted run can resume with the same input and provider settings.

## Live results

On 3 Dec 2026, both methods completed all 30 cases. The live runner used Groq GPT-OSS 20B and 120B, with Gemini Flash-Lite enabled as a fallback. [Per-launch forecasts](observations.jsonl) · [Machine-readable scores](metrics.json)

| Method | Correct | Accuracy | Brier score ↓ |
| --- | ---: | ---: | ---: |
| Crowd Mind | 17/30 | 56.7% | 0.4227 |
| Plain LLM prompt | 18/30 | 60.0% | 0.2201 |
| Majority guess (tie) | 15/30 | 50.0% | 0.2500 |

Crowd Mind lost to the plain prompt on both metrics. Its accuracy exceeded the majority guess, and its Brier score was worse. This is one run per method on a selected, balanced sample with varying follow-up. The panel uses current Indian budgets for both markets, and its BUY fraction is an uncalibrated proxy for commercial success.

## Saved-forecast diagnosis

Crowd Mind issued 20 forecasts at 0% and two at 100% (22/30, 73.3%). Nine of the 20 zero forecasts succeeded and one of the two 100% forecasts failed. Those ten errors contributed 10.00 of 12.68 total squared loss (78.9%). Five votes create coarse 20-point steps. Using the tally directly as a commercial success probability turned unanimous votes into certainty.

| Launch market | Crowd Mind accuracy | Crowd Mind Brier | Plain accuracy | Plain Brier | Crowd Mind at 0% or 100% (wrong) |
| --- | ---: | ---: | ---: | ---: | ---: |
| India | 10/14 (71.4%) | 0.3029 | 8/14 (57.1%) | 0.2098 | 9 (3) |
| United States | 7/16 (43.8%) | 0.5275 | 10/16 (62.5%) | 0.2291 | 13 (7) |

The fixed profile seeds and original INR prices reproduce the hard budget cap. All five voters were forced to NO on 11/16 US launches (including six successes) and 9/14 Indian launches (including three successes). These were exactly the 20 zero forecasts. The same price-cap logic is applied before and during debate. The use of Indian budgets on US launches is confirmed and the cap explains the unanimity. The cap also rejects high-ticket offers in India, and the saved forecasts cannot measure how much market-specific budgets would improve the US result.

The confidently wrong forecasts had at least 80% implied confidence in the wrong outcome.

| Market | Crowd Mind forecast | Observed outcome | Launches |
| --- | ---: | --- | --- |
| India | 0% | Success | Maruti Suzuki Swift India, Tata Nexon EV, Xiaomi Redmi Note 4 India |
| India | 20% | Success | Reliance Jio 4G |
| United States | 0% | Success | Nintendo Switch, Apple AirPods, Apple iPhone, Apple Watch, Amazon Kindle, Sony PlayStation 4 |
| United States | 80% | Failure | CNN+, Microsoft Kin |
| United States | 100% | Failure | Quibi |

## Offline recalibration

On 4 Dec 2026, each launch was held out in turn. Using the original 35% BUY cutoff, we grouped the other 29 launches by whether their tally met that cutoff. The held-out launch received the success rate of its group with one prior success and one prior failure, calculated as `(successes + 1) / (group size + 2)`. Classification used a 50% success-probability threshold. The held-out outcome played no part in its forecast. The two groups and smoothing were fixed before scoring the calibration. The saved plain forecasts, prompts, and original metrics were preserved. No model or provider calls were made.

| Method | Correct | Accuracy | Brier score ↓ |
| --- | ---: | ---: | ---: |
| Crowd Mind, 3 Dec raw BUY fraction | 17/30 | 56.7% | 0.4227 |
| Crowd Mind, 4 Dec leave-one-out calibration | 17/30 | 56.7% | 0.2753 |
| Plain LLM prompt, 3 Dec saved forecasts | 18/30 | 60.0% | 0.2201 |
| Majority guess (tie), unchanged | 15/30 | 50.0% | 0.2500 |

Calibration improved Brier by 0.1473 and kept all classifications unchanged. Calibrated Brier was 0.2480 in India and 0.2993 in the US. Crowd Mind still lost to the plain prompt on both metrics. The accuracy gap was one launch, with five cases correct only for Crowd Mind and six correct only for the plain prompt. Thirty selected, balanced launches and an exploratory calibration give limited confidence about which method would win on new launches. Market-specific budgets and larger panels remain untested.

```sh
python -m scripts.backtest_launches --output data/launch_backtest/observations.jsonl --score-only --calibrate
```

## Launch outlook evaluation · 14 December 2026

The [held-out cohort](held_out/) was frozen in commit `b6403f653ff66c47210a0b1482c112749bb75c70` before inference. It contains 30 additional launches, 15 per market and 15 per outcome overall. Candidate names, sources, and later outcomes stay in the answer key. Both model methods see the same blinded launch information. The plain prompt is unchanged. The overall-majority baseline uses 50% and breaks the tie in favor of success in both market slices.

The new Crowd Mind forecast is a reasoning-model probability based on the brief, panel tally, and top objections. Classification uses 50%, and Brier scoring uses the final probability clamped to 5–95%. This clamp was fixed independently of outcomes. The historical vote-group recalibration above is an offline comparison only. The new probability is evaluated separately from the five-person vote and its Wilson range.

Indian sampling uses the existing documented local income model. The U.S. uses equal-weight bands from the [Census Bureau's 2023 household income quintile thresholds](https://www.census.gov/library/publications/2024/demo/p60-282.html), with the top band bounded by the published top-5% threshold for sampling. The spare-money assumptions are illustrative, not Census estimates. Historical nominal launch prices are compared with present-day reference budgets, so this evaluation does not model historical purchasing power. The live panel weighs affordability alongside evidence, considers installments or savings for durables, and compares subscription charges with monthly spare money.

Use a separate output file for each set. Reuse those exact paths to resume. Individual model responses are checkpointed beside the forecasts. Raw model checkpoints stay local.

```sh
python -m scripts.backtest_launches --dataset original --outlook --gemini-fallback --output /tmp/crowdmind-outlook-v2-original.jsonl --case L01 --case L02
python -m scripts.backtest_launches --dataset held-out --outlook --gemini-fallback --output /tmp/crowdmind-outlook-v2-held-out.jsonl --case H01 --case H02
python -m scripts.backtest_launches --dataset original --outlook --score-only --output /tmp/crowdmind-outlook-v2-original.jsonl
python -m scripts.backtest_launches --dataset held-out --outlook --score-only --output /tmp/crowdmind-outlook-v2-held-out.jsonl
```

An initial provider smoke run hit rejected debate responses. The evaluation requires the revised debate format and separate `outlook-v2` files so smoke outputs cannot enter either comparison. The revised format asks for shorter turns and explicit nulls.

### Original 30 launches

| Market | Crowd Mind | Plain LLM prompt | Majority guess |
| --- | ---: | ---: | ---: |
| Overall | 16/30 (53.3%), Brier 0.2597 | 23/30 (76.7%), Brier 0.1506 | 15/30 (50.0%), Brier 0.2500 |
| India | 7/14 (50.0%), Brier 0.2396 | 10/14 (71.4%), Brier 0.1922 | 7/14 (50.0%), Brier 0.2500 |
| United States | 9/16 (56.2%), Brier 0.2772 | 13/16 (81.2%), Brier 0.1141 | 8/16 (50.0%), Brier 0.2500 |

### Held-out 30 launches

| Market | Crowd Mind | Plain LLM prompt | Majority guess |
| --- | ---: | ---: | ---: |
| Overall | 16/30 (53.3%), Brier 0.2862 | 13/30 (43.3%), Brier 0.2671 | 15/30 (50.0%), Brier 0.2500 |
| India | 7/15 (46.7%), Brier 0.3318 | 3/15 (20.0%), Brier 0.3508 | 8/15 (53.3%), Brier 0.2500 |
| United States | 9/15 (60.0%), Brier 0.2407 | 10/15 (66.7%), Brier 0.1834 | 7/15 (46.7%), Brier 0.2500 |

On the original cohort, Crowd Mind's correct classifications went from 17/30 to 16/30 and its Brier score moved from 0.4227 to 0.2597. None of the new outlooks was 0% or 100% because of the fixed probability bounds. The old evaluation scored the raw panel vote, while this evaluation scores the separate forecaster. On the original U.S. slice, Crowd Mind improved from 7/16 to 9/16 correct. Its India accuracy fell from 10/14 to 7/14. On the held-out cohort, Crowd Mind classified three more launches correctly than the plain prompt, while the plain prompt had the lower Brier score. The public accuracy copy retains the original comparison because the new method did not win on both metrics. Both methods used the configured Groq models with Gemini Flash-Lite fallback when needed. These scores measure that provider mix on the two retrospective cohorts.

[Saved forecasts and metrics](results-2026-12-14/)
