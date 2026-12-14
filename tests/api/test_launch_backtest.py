from scripts.backtest_launches import leave_one_out_probabilities


def test_calibration_uses_only_other_cases_in_the_same_buy_group() -> None:
    votes = {"held_out": 0, "other_low": 20, "high_one": 40, "high_two": 100}
    labels = {"held_out": 1, "other_low": 0, "high_one": 1, "high_two": 0}

    forecasts = leave_one_out_probabilities(votes, labels)

    assert forecasts == {"held_out": 1 / 3, "other_low": 2 / 3, "high_one": 1 / 3, "high_two": 2 / 3}
    changed_key = {**labels, "held_out": 0, "high_one": 0, "high_two": 1}
    assert leave_one_out_probabilities(votes, changed_key)["held_out"] == forecasts["held_out"]


def test_calibration_uses_a_half_probability_for_an_empty_training_group() -> None:
    votes = {"only_low": 20, "high_one": 40, "high_two": 60}
    labels = {"only_low": 0, "high_one": 1, "high_two": 1}

    assert leave_one_out_probabilities(votes, labels)["only_low"] == 0.5


def test_held_out_briefs_were_committed_without_the_results() -> None:
    import json
    from collections import Counter
    from subprocess import check_output

    from scripts.backtest_launches import DATA, HELD_OUT_COMMIT, verify_held_out

    root = DATA / "held_out"
    verify_held_out(root)
    briefs = json.loads((root / "briefs.json").read_text())
    labels = json.loads((root / "outcomes.json").read_text())
    assert Counter(row["market"] for row in briefs) == {"India": 15, "United States": 15}
    assert Counter(row["succeeded"] for row in labels) == {0: 15, 1: 15}
    assert not ({row["product"] for row in labels} & {
        row["product"] for row in json.loads((DATA / "outcomes.json").read_text())
    })
    files = check_output(
        ("git", "ls-tree", "-r", "--name-only", HELD_OUT_COMMIT, "data/launch_backtest/held_out"),
        cwd=DATA.parents[1], text=True,
    ).splitlines()
    assert {path.rsplit("/", 1)[-1] for path in files} == {"README.md", "briefs.json", "outcomes.json"}


def test_launch_outlook_scoring_uses_a_fixed_cutoff_and_rejects_extremes() -> None:
    import pytest

    from scripts.backtest_launches import score

    forecasts = {("a", "crowd_mind"): 40, ("a", "plain"): 40}
    labels = {"a": 0}
    assert score(forecasts, labels, outlook=True, prevalence_percent=50)["crowd_mind"]["correct"] == 1
    assert score(forecasts, labels)["crowd_mind"]["correct"] == 0
    with pytest.raises(ValueError, match="between 5 and 95"):
        score({**forecasts, ("a", "crowd_mind"): 0}, labels, outlook=True)
