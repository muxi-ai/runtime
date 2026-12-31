"""Transcription model selection.

OpenAI shuts down whisper-1 and the gpt-4o transcription models on 2027-02-26.
Formations that name them must keep working, and every other configured model
must reach the provider unchanged.
"""

import pytest

from muxi.runtime.services.llm.llm import resolve_transcription_model


@pytest.mark.parametrize(
    "model", ["openai/whisper-1", "openai/gpt-4o-transcribe", "openai/gpt-4o-mini-transcribe"]
)
def test_retired_openai_models_are_replaced(model):
    assert resolve_transcription_model(model) == "openai/gpt-transcribe"


@pytest.mark.parametrize(
    "model",
    ["openai/gpt-transcribe", "groq/whisper-large-v3", "azure/whisper-1", "openai/whispr-1"],
)
def test_other_models_are_unchanged(model):
    assert resolve_transcription_model(model) == model
