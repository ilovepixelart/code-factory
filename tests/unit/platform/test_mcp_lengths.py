"""Overlong tool arguments receive a retry hint without reflecting private content."""

import pytest
from pydantic import BaseModel, Field, ValidationError

from code_factory.platform.mcp.errors import arguments_sentence


class _Question(BaseModel):
    topic: str = Field(max_length=12)


def test_retry_names_the_field_and_limit_without_echoing_the_value() -> None:
    private = "private decision"
    with pytest.raises(ValidationError) as caught:
        _Question(topic=private)
    message = arguments_sentence(caught.value)
    assert "topic" in message
    assert "12 characters" in message
    assert "Shorten this field" in message
    assert private not in message
