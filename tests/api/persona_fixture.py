import json

from src.api.schemas.product import PersonaPanel


def panel_for_assigned_evidence(panel: PersonaPanel, messages: object) -> str:
    """Keep the canned votes and reasons while echoing the fake request's assigned excerpts."""
    assert isinstance(messages, list) and isinstance(messages[1]["content"], str)
    lenses = json.loads(messages[1]["content"])["lenses"]
    adjusted = panel.model_copy(deep=True)
    for customer, lens in zip(adjusted.customers, lenses, strict=True):
        customer.evidence_ref = lens["evidence_ref"]
    return adjusted.model_dump_json()
