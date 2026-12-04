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
