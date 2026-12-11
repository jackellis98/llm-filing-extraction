import json
from types import SimpleNamespace

import pytest

from src import config, extract


def _fake_figure(**overrides):
    base = {
        "reported": True,
        "value_as_stated": 100.0,
        "unit_as_stated": "USD millions",
        "normalized_usd": 100_000_000.0,
        "source_snippet": "Revenue $100",
        "section_reference": "Consolidated Statements of Operations",
        "confidence": 0.9,
        "confidence_reason": "clear match",
    }
    base.update(overrides)
    return base


def _fake_response(input_tokens=1000, output_tokens=500):
    tool_input = {name: _fake_figure() for name in extract.FIGURES}
    tool_use_block = SimpleNamespace(type="tool_use", input=tool_input)
    return SimpleNamespace(
        content=[tool_use_block],
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
        stop_reason="tool_use",
    )


@pytest.fixture(autouse=True)
def isolated_paths(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LLM_CACHE_DIR", tmp_path / "llm_cache")
    monkeypatch.setattr(config, "LLM_COST_LEDGER", tmp_path / "ledger.json")
    monkeypatch.setattr(config, "MAX_SPEND_USD", 10.0)
    monkeypatch.setattr(config, "PER_CALL_COST_CEILING_USD", 0.50)


def test_extract_figures_calls_api_and_writes_cache(monkeypatch):
    calls = []

    class FakeMessages:
        def create(self, **kwargs):
            calls.append(kwargs)
            return _fake_response()

    monkeypatch.setattr(extract, "_client", lambda: SimpleNamespace(messages=FakeMessages()))

    result = extract.extract_figures("0000000001", "acc-1", "some text", "2024-12-31", "Acme Inc")
    assert len(calls) == 1
    assert result["_meta"]["cache_hit"] is False
    assert result["_meta"]["cost_usd"] > 0
    assert (config.LLM_CACHE_DIR / f"0000000001_acc-1_{config.PROMPT_VERSION}.json").exists()


def test_extract_figures_second_call_hits_cache_no_api_call(monkeypatch):
    call_count = {"n": 0}

    class FakeMessages:
        def create(self, **kwargs):
            call_count["n"] += 1
            return _fake_response()

    monkeypatch.setattr(extract, "_client", lambda: SimpleNamespace(messages=FakeMessages()))

    extract.extract_figures("0000000001", "acc-1", "some text", "2024-12-31", "Acme Inc")
    result = extract.extract_figures("0000000001", "acc-1", "some text", "2024-12-31", "Acme Inc")

    assert call_count["n"] == 1
    assert result["_meta"]["cache_hit"] is True


def test_extract_figures_refuses_once_near_spending_cap(monkeypatch):
    ledger = {"total_usd": 9.8, "calls": []}
    config.LLM_COST_LEDGER.parent.mkdir(parents=True, exist_ok=True)
    config.LLM_COST_LEDGER.write_text(json.dumps(ledger))

    def fail_if_called(**kwargs):
        raise AssertionError("should not call the API once over the safety margin")

    monkeypatch.setattr(extract, "_client", lambda: SimpleNamespace(messages=SimpleNamespace(create=fail_if_called)))

    with pytest.raises(extract.SpendingCapExceeded):
        extract.extract_figures("0000000002", "acc-2", "some text", "2024-12-31", "Acme Inc")


def test_is_cached_true_only_after_a_call_is_cached(monkeypatch):
    monkeypatch.setattr(extract, "_client", lambda: SimpleNamespace(messages=SimpleNamespace(
        create=lambda **kwargs: _fake_response()
    )))

    assert extract.is_cached("0000000004", "acc-4") is False
    extract.extract_figures("0000000004", "acc-4", "some text", "2024-12-31", "Acme Inc")
    assert extract.is_cached("0000000004", "acc-4") is True


def test_cost_tracked_in_ledger(monkeypatch):
    class FakeMessages:
        def create(self, **kwargs):
            return _fake_response(input_tokens=10_000, output_tokens=1_000)

    monkeypatch.setattr(extract, "_client", lambda: SimpleNamespace(messages=FakeMessages()))
    monkeypatch.setattr(config, "MODEL_NAME", "claude-sonnet-5-5")

    extract.extract_figures("0000000003", "acc-3", "some text", "2024-12-31", "Acme Inc")
    ledger = json.loads(config.LLM_COST_LEDGER.read_text())
    expected_cost = 10_000 * 2.00 / 1_000_000 + 1_000 * 10.00 / 1_000_000
    assert ledger["total_usd"] == pytest.approx(expected_cost, rel=1e-3)
