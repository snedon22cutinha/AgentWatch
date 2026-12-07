import dataclasses
import enum
import json
import math
from datetime import UTC, datetime

from agentwatch import _utils


def roundtrip(value, **kw):
    return json.loads(json.dumps(_utils.to_jsonable(value, **kw)))


def test_primitives_pass_through():
    assert roundtrip({"a": 1, "b": 2.5, "c": True, "d": None, "e": "x"}) == {
        "a": 1,
        "b": 2.5,
        "c": True,
        "d": None,
        "e": "x",
    }


def test_non_finite_floats_become_strings():
    assert _utils.to_jsonable(math.nan) == "nan"
    assert _utils.to_jsonable(math.inf) == "inf"


def test_collections_enums_dates_bytes():
    class Color(enum.Enum):
        RED = "red"

    out = roundtrip(
        {
            "s": {1, 2},
            "t": (1, 2),
            "e": Color.RED,
            "d": datetime(2026, 1, 1, tzinfo=UTC),
            "b": b"abc",
        }
    )
    assert sorted(out["s"]) == [1, 2] and out["t"] == [1, 2] and out["e"] == "red"
    assert out["d"].startswith("2026-01-01") and out["b"] == "<3 bytes>"


def test_dataclass_and_pydantic_like_objects():
    @dataclasses.dataclass
    class Msg:
        role: str
        content: str

    class Model:
        def model_dump(self):
            return {"x": 1}

    assert roundtrip(Msg("user", "hi")) == {"role": "user", "content": "hi"}
    assert roundtrip(Model()) == {"x": 1}


def test_unknown_objects_fall_back_to_repr_and_never_raise():
    class Bad:
        def __repr__(self):
            raise RuntimeError("no repr for you")

    class Weird:
        def __repr__(self):
            return "Weird()"

    assert roundtrip(Weird()) == "Weird()"
    assert "unrepresentable" in roundtrip(Bad())


def test_cycles_and_deep_nesting_are_bounded():
    a: list = []
    a.append(a)
    d: dict = {}
    d["self"] = d
    assert json.dumps(_utils.to_jsonable(a))
    assert json.dumps(_utils.to_jsonable(d))
    deep: object = "leaf"
    for _ in range(50):
        deep = [deep]
    assert json.dumps(_utils.to_jsonable(deep))


def test_large_collections_are_capped():
    out = _utils.to_jsonable(list(range(10_000)))
    assert len(out) <= 101 and "more items" in str(out[-1])
    big = _utils.to_jsonable({str(i): i for i in range(10_000)})
    assert len(big) <= 101


def test_to_text_strings_and_truncation():
    assert _utils.to_text("hello", 100) == ("hello", False)
    text, truncated = _utils.to_text("x" * 500, 100)
    assert truncated and len(text) == 100 and text.endswith(_utils.TRUNCATION_MARKER)


def test_to_text_json_values():
    text, truncated = _utils.to_text({"q": "é"}, 100)
    assert json.loads(text) == {"q": "é"} and not truncated
    text, truncated = _utils.to_text({"k": "v" * 1000}, 50)
    assert truncated and len(text) <= 50


def test_exception_info_with_traceback():
    try:
        raise ValueError("bad value")
    except ValueError as exc:
        info = _utils.exception_info(exc)
    assert info["type"] == "ValueError" and info["message"] == "bad value"
    assert "Traceback" in info["stack_trace"] and "test_utils" in info["stack_trace"]


def test_exception_info_qualifies_non_builtin_types_and_limits_size():
    class CustomError(Exception):
        pass

    info = _utils.exception_info(CustomError("x" * 10_000))
    assert info["type"].endswith("CustomError") and "." in info["type"]
    assert len(info["message"]) <= _utils.MAX_ERROR_MESSAGE_CHARS
    assert info["stack_trace"] is None  # never raised, so no traceback


def test_exception_info_from_string():
    assert _utils.exception_info("it broke") == {
        "type": "Error",
        "message": "it broke",
        "stack_trace": None,
    }


def test_ids_and_timestamps():
    assert len(_utils.new_trace_id()) == 32 and len(_utils.new_span_id()) == 16
    assert _utils.new_trace_id() != _utils.new_trace_id()
    assert (
        _utils.isoformat(datetime(2026, 1, 2, 3, 4, 5, 6, tzinfo=UTC))
        == "2026-01-02T03:04:05.000006Z"
    )
