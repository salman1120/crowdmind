"""Persona panels and simulation graphs."""


def __getattr__(name: str) -> object:
    """Resolve model names stored in checkpoints from earlier releases."""
    from src.api.schemas import product

    return getattr(product, name)
