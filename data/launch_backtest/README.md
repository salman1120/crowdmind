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
