from time import monotonic
from unittest.mock import Mock

import httpx
import pytest
from groq import APIStatusError
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableLambda

from src.api.model_providers import FakeProvider, LiveProvider, StructuredProvider
from src.api.simulation import SearchPhrase


@pytest.mark.parametrize("status", [429, 502, 503])
def test_live_failover_keeps_fallback_for_later_calls(status: int) -> None:
    primary = Mock(spec=StructuredProvider)
    response = httpx.Response(status, request=httpx.Request("POST", "https://test.example"))

    def unavailable(_messages: object) -> SearchPhrase:
        raise APIStatusError("Synthetic provider detail", response=response, body=None)

    invocation = Mock(side_effect=unavailable)
    primary.structured.return_value = RunnableLambda(lambda messages: invocation(messages))
    output = SearchPhrase(phrase="tiffin lunches", city=None)
    provider = LiveProvider(primary, FakeProvider(output), monotonic() + 85)
    first = provider.structured(SearchPhrase)
    later = provider.structured(SearchPhrase)
    messages = [HumanMessage(content="Synthetic fixture")]

    assert first.invoke(messages) == output
    assert later.invoke(messages) == output
    invocation.assert_called_once_with(messages)


def test_live_provider_keeps_groq_for_nontransient_errors() -> None:
    response = httpx.Response(400, request=httpx.Request("POST", "https://test.example"))
    primary = Mock(spec=StructuredProvider)

    def rejected(_messages: object) -> SearchPhrase:
        raise APIStatusError("Synthetic provider detail", response=response, body=None)

    primary.structured.return_value = RunnableLambda(rejected)
    fallback = Mock(spec=StructuredProvider)
    invoke = LiveProvider(primary, fallback, monotonic() + 85).structured(SearchPhrase)
    with pytest.raises(APIStatusError) as failure:
        invoke.invoke([HumanMessage(content="Synthetic fixture")])
    assert failure.value.status_code == 400
    fallback.structured.return_value.invoke.assert_not_called()
