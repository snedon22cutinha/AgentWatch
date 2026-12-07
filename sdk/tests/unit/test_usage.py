"""Provider usage extraction: real numbers only, 'unavailable' otherwise, never fabricated."""

import json
from enum import Enum
from types import SimpleNamespace as NS

import pytest

from agentwatch import extract_gemini_usage, extract_openai_usage, extract_usage
from agentwatch.usage import count, normalize_cost


def assert_unavailable(u):
    assert u.available is False
    assert (u.input_tokens, u.output_tokens, u.total_tokens) == (None, None, None)
    assert (u.cached_input_tokens, u.reasoning_tokens) == (None, None)


# --- OpenAI ---------------------------------------------------------------------------------


def openai_chat_response():
    return NS(
        id="chatcmpl-1",
        model="gpt-4o-2024-08-06",
        usage=NS(
            prompt_tokens=1200,
            completion_tokens=300,
            total_tokens=1500,
            prompt_tokens_details=NS(cached_tokens=1024, audio_tokens=0),
            completion_tokens_details=NS(
                reasoning_tokens=64,
                audio_tokens=0,
                accepted_prediction_tokens=5,
                rejected_prediction_tokens=2,
            ),
        ),
    )


def test_openai_chat_completion_object():
    u = extract_openai_usage(openai_chat_response())
    assert u.source == "openai" and u.available
    assert (u.input_tokens, u.output_tokens, u.total_tokens) == (1200, 300, 1500)
    assert u.cached_input_tokens == 1024 and u.reasoning_tokens == 64
    assert u.details == {
        "input_audio_tokens": 0,
        "output_audio_tokens": 0,
        "accepted_prediction_tokens": 5,
        "rejected_prediction_tokens": 2,
    }
    assert u.model == "gpt-4o-2024-08-06"


def test_openai_response_as_plain_dict_and_bare_usage_dict():
    usage = {
        "prompt_tokens": 10,
        "completion_tokens": 4,
        "total_tokens": 14,
        "prompt_tokens_details": {"cached_tokens": 8},
    }
    for payload in ({"model": "gpt-4o", "usage": usage}, usage):
        u = extract_openai_usage(payload)
        assert (u.input_tokens, u.output_tokens, u.total_tokens) == (10, 4, 14)
        assert u.cached_input_tokens == 8 and u.reasoning_tokens is None


def test_openai_responses_api_field_names():
    u = extract_openai_usage(
        {
            "usage": {
                "input_tokens": 50,
                "output_tokens": 20,
                "total_tokens": 70,
                "input_tokens_details": {"cached_tokens": 30},
                "output_tokens_details": {"reasoning_tokens": 12},
            }
        }
    )
    assert (u.input_tokens, u.output_tokens, u.cached_input_tokens, u.reasoning_tokens) == (
        50,
        20,
        30,
        12,
    )


def test_openai_pydantic_style_object_keeps_raw_usage():
    class Usage:
        prompt_tokens = 3
        completion_tokens = 4
        total_tokens = 7

        def model_dump(self):
            return {"prompt_tokens": 3, "completion_tokens": 4, "total_tokens": 7}

    u = extract_openai_usage(NS(usage=Usage()))
    assert u.total_tokens == 7 and u.raw == {
        "prompt_tokens": 3,
        "completion_tokens": 4,
        "total_tokens": 7,
    }
    json.dumps(u.raw)


@pytest.mark.parametrize(
    "response",
    [None, {}, NS(), NS(usage=None), {"usage": None}, {"usage": {}}, "just text", 42, [], object()],
)
def test_openai_missing_usage_is_unavailable_not_zero(response):
    assert_unavailable(extract_openai_usage(response))


def test_openai_stream_chunk_without_usage_is_unavailable():
    assert_unavailable(extract_openai_usage(NS(choices=[], usage=None, model="gpt-4o")))


def test_openai_partial_usage_does_not_invent_the_missing_side():
    u = extract_openai_usage({"usage": {"prompt_tokens": 100}})
    assert u.input_tokens == 100 and u.output_tokens is None and u.total_tokens is None
    assert u.available


def test_openai_explicit_zero_is_a_real_value():
    u = extract_openai_usage({"usage": {"prompt_tokens": 5, "completion_tokens": 0}})
    assert u.output_tokens == 0 and u.available


@pytest.mark.parametrize("bad", [-1, True, False, "abc", 1.5, float("nan"), float("inf"), [], {}])
def test_openai_malformed_counts_become_none(bad):
    u = extract_openai_usage({"usage": {"prompt_tokens": 10, "completion_tokens": bad}})
    assert u.input_tokens == 10 and u.output_tokens is None


# --- Gemini ---------------------------------------------------------------------------------


def test_gemini_sdk_object_snake_case_with_thinking_and_cache():
    meta = NS(
        prompt_token_count=500,
        candidates_token_count=100,
        total_token_count=700,
        cached_content_token_count=400,
        thoughts_token_count=100,
        tool_use_prompt_token_count=None,
    )
    u = extract_gemini_usage(NS(usage_metadata=meta, model_version="gemini-2.5-flash"))
    assert u.source == "gemini" and u.available
    assert u.input_tokens == 500 and u.cached_input_tokens == 400
    assert u.output_tokens == 200  # candidates 100 + thinking 100 (billed as output)
    assert u.reasoning_tokens == 100 and u.total_tokens == 700
    assert u.model == "gemini-2.5-flash"


def test_gemini_rest_json_camel_case():
    u = extract_gemini_usage(
        {
            "candidates": [],
            "modelVersion": "models/gemini-2.0-flash",
            "usageMetadata": {
                "promptTokenCount": 11,
                "candidatesTokenCount": 22,
                "totalTokenCount": 33,
            },
        }
    )
    assert (u.input_tokens, u.output_tokens, u.total_tokens) == (11, 22, 33)
    assert u.reasoning_tokens is None and u.cached_input_tokens is None
    assert u.model == "gemini-2.0-flash"  # "models/" prefix stripped


def test_gemini_bare_metadata_and_protobuf_string_counts():
    u = extract_gemini_usage(
        {"promptTokenCount": "7", "candidatesTokenCount": "9", "totalTokenCount": "16"}
    )
    assert (u.input_tokens, u.output_tokens, u.total_tokens) == (7, 9, 16)


def test_gemini_modality_details_and_tool_use_tokens():
    class Modality(Enum):
        TEXT = 1
        IMAGE = 2

    u = extract_gemini_usage(
        {
            "usageMetadata": {
                "promptTokenCount": 300,
                "candidatesTokenCount": 10,
                "toolUsePromptTokenCount": 40,
                "promptTokensDetails": [
                    {"modality": "TEXT", "tokenCount": 100},
                    {"modality": Modality.IMAGE, "tokenCount": 200},
                ],
                "candidatesTokensDetails": [{"modality": "TEXT", "tokenCount": 10}],
            }
        }
    )
    assert u.input_tokens == 300  # reported prompt count is kept as-is
    assert u.details == {
        "tool_use_prompt_tokens": 40,
        "prompt_text_tokens": 100,
        "prompt_image_tokens": 200,
        "candidates_text_tokens": 10,
    }


def test_gemini_thinking_without_candidates_leaves_output_unavailable():
    u = extract_gemini_usage({"usageMetadata": {"promptTokenCount": 5, "thoughtsTokenCount": 3}})
    assert u.output_tokens is None and u.reasoning_tokens == 3 and u.input_tokens == 5


def test_gemini_only_total_is_kept_without_inventing_a_split():
    u = extract_gemini_usage({"usageMetadata": {"totalTokenCount": 99}})
    assert u.total_tokens == 99 and u.input_tokens is None and u.output_tokens is None
    assert u.available


@pytest.mark.parametrize(
    "response",
    [None, {}, NS(), NS(usage_metadata=None), {"usageMetadata": {}}, {"candidates": ["x"]}, "text"],
)
def test_gemini_missing_metadata_is_unavailable_not_zero(response):
    assert_unavailable(extract_gemini_usage(response))


def test_gemini_raw_metadata_is_json_safe():
    u = extract_gemini_usage(
        {"usageMetadata": {"promptTokenCount": 1, "candidatesTokenCount": 2, "extra": object()}}
    )
    json.dumps(u.raw)


# --- dispatcher / robustness ------------------------------------------------------------------


def test_auto_detects_provider_from_shape():
    assert extract_usage({"usageMetadata": {"promptTokenCount": 1}}).source == "gemini"
    assert extract_usage(NS(usage_metadata=NS(prompt_token_count=1))).source == "gemini"
    assert extract_usage({"usage": {"prompt_tokens": 1}}).source == "openai"
    assert extract_usage({"usage": {"input_tokens": 1}}).source == "openai"


def test_auto_detect_does_not_mislabel_anthropic_shaped_responses():
    anthropic = {
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 3, "output_tokens": 4, "cache_read_input_tokens": 0},
    }
    assert_unavailable(extract_usage(anthropic))
    assert_unavailable(
        extract_usage({"usage": {"input_tokens": 3, "cache_creation_input_tokens": 1}})
    )
    # the OpenAI Responses API shape is still recognised
    assert extract_usage({"usage": {"input_tokens": 3, "output_tokens": 4}}).source == "openai"


def test_explicit_provider_and_aliases():
    assert extract_usage({"usageMetadata": {"promptTokenCount": 4}}, "google").input_tokens == 4
    assert extract_usage({"usage": {"prompt_tokens": 4}}, "Azure_OpenAI").input_tokens == 4


def test_unknown_shape_or_provider_is_unavailable(caplog):
    assert_unavailable(extract_usage({"something": "else"}))
    assert_unavailable(extract_usage({"usage": {"prompt_tokens": 1}}, "mystery-ai"))
    assert "not supported" in caplog.text


def test_wrong_provider_for_shape_does_not_misread_numbers():
    # an OpenAI-shaped response parsed as Gemini finds nothing: unavailable, not guessed
    assert_unavailable(
        extract_gemini_usage({"usage": {"prompt_tokens": 5, "completion_tokens": 6}})
    )
    assert_unavailable(extract_openai_usage({"usageMetadata": {"promptTokenCount": 5}}))


def test_hostile_objects_never_raise():
    class Boom:
        def __getattr__(self, name):
            raise RuntimeError("no attribute for you")

    class BadDump:
        usage = {"prompt_tokens": 2, "completion_tokens": 3}

        def model_dump(self):
            raise RuntimeError("nope")

    cyclic = {}
    cyclic["usage"] = cyclic
    for obj in (Boom(), cyclic, NS(usage=Boom())):
        for fn in (extract_usage, extract_openai_usage, extract_gemini_usage):
            fn(obj)
    u = extract_openai_usage(BadDump())
    assert u.input_tokens == 2 and u.raw == {"prompt_tokens": 2, "completion_tokens": 3}


def test_count_helper():
    assert [count(v) for v in (0, 5, "12", 3.0, None, -1, True, "x", 2.5)] == [
        0,
        5,
        12,
        3,
        None,
        None,
        None,
        None,
        None,
    ]


def test_normalize_cost():
    assert normalize_cost("0.0123") == "0.0123"
    assert normalize_cost(0.1) == "0.1" and normalize_cost(2) == "2"
    assert normalize_cost(0) == "0"
    for bad in (-1, "abc", float("nan"), float("inf"), None, True, object()):
        assert normalize_cost(bad) is None
