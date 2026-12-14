import json
from pathlib import Path

from src.api.simulation.prompts import prompt_hashes


def test_prompt_hashes_match_golden_manifest() -> None:
    actual = prompt_hashes()
    golden = json.loads((Path(__file__).parent / "golden/prompts.json").read_text(encoding="utf-8"))
    changes = sorted(name for name in actual.keys() | golden.keys() if actual.get(name) != golden.get(name))
    assert not changes, (
        f"Prompt manifest differs for: {', '.join(changes)}. "
        "For intentional edits, bump the prompt version and update its references, then regenerate "
        "tests/api/golden/prompts.json from the repository root with:\n"
        "python -c 'import json; from src.api.simulation.prompts import prompt_hashes; "
        "print(json.dumps(prompt_hashes(), indent=2))' > tests/api/golden/prompts.json"
    )


def test_failed_retry_records_only_attempted_prompts() -> None:
    import pytest
    from langchain_core.runnables import RunnableLambda

    from src.api.schemas.product import IdeaInput
    from src.api.simulation.persona_evidence import InvalidPanelOutput
    from src.api.simulation.simulation_graph import run_simulation

    idea = IdeaInput(name="Lunchbox", description="Weekday lunch", target_customer="Office workers", price_inr="499")
    used: dict[str, str] = {}
    with pytest.raises(InvalidPanelOutput):
        run_simulation(idea, RunnableLambda(lambda _: {}), used_prompt_hashes=used)
    assert used == {name: prompt_hashes()[name] for name in ("PERSONAS_V1", "RETRY_V1")}
