from src.api.schemas.personas import PersonaProfile
from src.api.schemas.product import BetterOffer, BiasFlag, Customer, DebateRound, DebateTurn
from src.api.simulation.results import build_result


def test_segmentation_counts_bias_adjusted_votes_by_profile() -> None:
    profile = PersonaProfile(age=27, age_band="25–34", city_tier="Tier 2", income_min_inr=25_000, income_max_inr=30_000,
                             work_status="Salaried", occupation="Teacher")
    profiles = [profile] * 3 + [profile.model_copy(update={"city_tier": "Tier 1", "age_band": "35–44"})] * 2
    customers = [Customer(name=f"Persona {i}", reason="Fits my budget.", decision="BUY" if i > 1 else "NO", profile=p)
                 for i, p in enumerate(profiles, 1)]
    round_ = DebateRound(
        turns=[DebateTurn(persona_id=i, text="I would buy.", decision="BUY", objection=None) for i in range(1, 6)],
        better_offer=BetterOffer(kind="price", summary="Try a lower price.", price_inr="300"),
    )
    result = build_result(customers, [round_, round_], None, bias_flags=[BiasFlag(persona_id=4, blocker="Too expensive.")])
    assert result.report is not None and result.report.segmentation is not None
    segments = result.report.segmentation
    city = next(row for row in segments.city_tier if row.label == "Tier 2")
    assert city.total == 3 and (city.before.buy_count, city.before.buy_percent) == (2, 67)
    assert (city.after.buy_count, city.after.buy_percent) == (3, 100)
    for rows in (segments.city_tier, segments.income_band, segments.age_band):
        assert sum(row.total for row in rows) == 5
        assert sum(row.before.buy_count for row in rows) == result.report.before.buy_count
        assert sum(row.after.buy_count for row in rows) == result.report.after.buy_count == 4
