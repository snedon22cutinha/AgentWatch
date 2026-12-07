"""Cost arithmetic: exact Decimal maths, no guessing."""

from decimal import Decimal as D

from app.services.cost import compute_cost


def cost(**kw):
    base = dict(
        input_tokens=1000,
        output_tokens=500,
        cached_input_tokens=None,
        input_price_per_mtok=D("3"),
        output_price_per_mtok=D("15"),
    )
    base.update(kw)
    return compute_cost(**base)


def test_input_and_output_cost_use_separate_prices():
    r = cost()
    assert r.input_cost == D("0.003")  # 1000 x $3 / 1M
    assert r.output_cost == D("0.0075")  # 500 x $15 / 1M
    assert r.total == D("0.0105")


def test_per_token_equivalence():
    r = cost(input_tokens=7, output_tokens=0, input_price_per_mtok=D("2.5"))
    assert r.input_cost == D("7") * (D("2.5") / D(1_000_000))


def test_zero_tokens_cost_zero_when_usage_is_known():
    assert cost(input_tokens=0, output_tokens=0).total == D(0)


def test_missing_usage_gives_none_not_zero():
    assert cost(input_tokens=None) is None
    assert cost(output_tokens=None) is None


def test_cached_tokens_use_cached_price_when_configured():
    r = cost(cached_input_tokens=400, cached_input_price_per_mtok=D("0.3"))
    assert r.input_cost == D("0.0018")  # 600 plain tokens
    assert r.cached_input_cost == D("0.00012")  # 400 x 0.3 / 1M
    assert r.notes == []
    assert r.total == r.input_cost + r.cached_input_cost + r.output_cost


def test_cached_tokens_fall_back_to_input_price_and_say_so():
    r = cost(cached_input_tokens=400)
    assert r.input_cost == D("0.003")
    assert r.cached_input_cost == D(0)
    assert any("no cached-input price" in n for n in r.notes)


def test_cached_greater_than_input_is_capped_and_flagged():
    r = cost(input_tokens=100, cached_input_tokens=500, cached_input_price_per_mtok=D("1"))
    assert r.cached_input_cost == D("0.0001")
    assert r.input_cost == D(0)
    assert any("capped" in n for n in r.notes)


def test_rounding_is_half_up_to_8_places_and_parts_sum_to_total():
    r = cost(
        input_tokens=1,
        output_tokens=1,
        input_price_per_mtok=D("0.5"),
        output_price_per_mtok=D("0.5"),
    )
    assert r.input_cost == D("0.00000050")
    r = cost(
        input_tokens=1,
        output_tokens=1,
        input_price_per_mtok=D("0.04"),
        output_price_per_mtok=D("0.06"),
    )
    assert r.input_cost == D("0.00000004")
    assert r.output_cost == D("0.00000006")
    assert r.total == D("0.0000001")
