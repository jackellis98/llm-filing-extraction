import pytest

from src import route


def _row(
    outcome="correct",
    confidence=0.9,
    schema_ok=True,
    scale_ok=True,
    citation_ok=True,
    sanity_ok=True,
    number_in_snippet_ok=True,
    stratum="typical",
):
    return {
        "ticker": "ACME",
        "figure": "revenue",
        "stratum": stratum,
        "outcome": outcome,
        "confidence": confidence,
        "schema_ok": schema_ok,
        "scale_ok": scale_ok,
        "citation_ok": citation_ok,
        "sanity_ok": sanity_ok,
        "number_in_snippet_ok": number_in_snippet_ok,
    }


def test_route_auto_accepts_high_confidence_passing_checks():
    assert route.route(0.9, True, True, True, True, True, threshold=0.5) == "auto_accepted"


def test_route_flags_low_confidence_even_if_checks_pass():
    assert route.route(0.3, True, True, True, True, True, threshold=0.5) == "needs_review"


def test_route_flags_failed_validation_even_at_high_confidence():
    # A failed deterministic check always goes to review -- the model's
    # own confidence in itself isn't a substitute for that.
    assert route.route(0.99, True, True, False, True, True, threshold=0.0) == "needs_review"
    assert route.route(0.99, False, True, True, True, True, threshold=0.0) == "needs_review"
    assert route.route(0.99, True, False, True, True, True, threshold=0.0) == "needs_review"
    assert route.route(0.99, True, True, True, False, True, threshold=0.0) == "needs_review"
    assert route.route(0.99, True, True, True, True, False, threshold=0.0) == "needs_review"


def test_route_boundary_confidence_equal_to_threshold_is_accepted():
    assert route.route(0.5, True, True, True, True, True, threshold=0.5) == "auto_accepted"


def test_routing_metrics_precision_and_recall():
    rows = [
        _row(outcome="wrong_value", confidence=0.2),  # flagged (low conf), correctly: TP
        _row(outcome="correct", confidence=0.2),  # flagged, incorrectly: FP
        _row(outcome="missed", confidence=0.9),  # not flagged, should've been: FN
        _row(outcome="correct", confidence=0.9),  # not flagged, correctly: TN
    ]
    metrics = route.routing_metrics(rows, threshold=0.5)

    assert metrics["n_needs_review"] == 2
    assert metrics["n_auto_accepted"] == 2
    assert metrics["precision"] == pytest.approx(0.5)  # 1 TP of 2 flagged
    assert metrics["recall"] == pytest.approx(0.5)  # 1 of 2 actual errors caught
    assert metrics["share_auto_accepted"] == pytest.approx(0.5)


def test_routing_metrics_recall_is_vacuously_perfect_when_nothing_is_wrong():
    rows = [_row(outcome="correct", confidence=0.9)] * 5
    metrics = route.routing_metrics(rows, threshold=0.5)
    assert metrics["recall"] == 1.0
    assert metrics["n_wrong_total"] == 0


def test_routing_metrics_precision_is_none_when_nothing_flagged():
    rows = [_row(outcome="correct", confidence=0.9)] * 5
    metrics = route.routing_metrics(rows, threshold=0.0)
    assert metrics["n_needs_review"] == 0
    assert metrics["precision"] is None


def test_threshold_sweep_recall_is_non_decreasing_as_threshold_rises():
    rows = (
        [_row(outcome="wrong_value", confidence=0.4)] * 3
        + [_row(outcome="correct", confidence=0.9)] * 7
    )
    sweep = route.threshold_sweep(rows, thresholds=[0.0, 0.3, 0.5, 0.8, 1.0])
    recalls = [s["recall"] for s in sweep]
    assert recalls == sorted(recalls)


def test_pick_threshold_chooses_lowest_threshold_meeting_recall_floor():
    sweep = [
        {"threshold": 0.0, "recall": 0.4},
        {"threshold": 0.3, "recall": 0.7},
        {"threshold": 0.5, "recall": 0.95},  # first to clear a 90% floor
        {"threshold": 0.8, "recall": 1.0},
    ]
    chosen = route.pick_threshold(sweep, recall_floor=0.90)
    assert chosen["threshold"] == 0.5


def test_pick_threshold_falls_back_to_most_conservative_when_floor_unreachable():
    sweep = [
        {"threshold": 0.0, "recall": 0.2},
        {"threshold": 0.5, "recall": 0.5},
        {"threshold": 1.0, "recall": 0.6},
    ]
    chosen = route.pick_threshold(sweep, recall_floor=0.90)
    assert chosen["threshold"] == 1.0


def test_load_joined_rows_excludes_unverifiable(tmp_path, monkeypatch):
    extractions_csv = tmp_path / "extractions.csv"
    extractions_csv.write_text(
        "ticker,figure,confidence,schema_ok,scale_ok,citation_ok,sanity_ok,number_in_snippet_ok\n"
        "ACME,revenue,0.9,True,True,True,True,True\n"
    )
    evaluation_csv_dir = tmp_path / "results"
    evaluation_csv_dir.mkdir()
    (evaluation_csv_dir / "evaluation.csv").write_text(
        "ticker,figure,stratum,outcome\n"
        "ACME,revenue,typical,correct\n"
        "ACME,long_term_debt,typical,unverifiable\n"
    )

    monkeypatch.setattr(route.config, "DATA_PROCESSED", tmp_path)
    monkeypatch.setattr(route.config, "ROOT", tmp_path)

    rows = route.load_joined_rows()
    assert len(rows) == 1
    assert rows[0]["figure"] == "revenue"


def test_load_joined_rows_defaults_missing_extraction_to_always_review(tmp_path, monkeypatch):
    # A ticker/figure that parse.py never found has no extractions.csv row
    # at all -- it should default to confidence 0 / all checks failed, so
    # it always routes to needs_review rather than silently auto-accepting.
    (tmp_path / "extractions.csv").write_text(
        "ticker,figure,confidence,schema_ok,scale_ok,citation_ok,sanity_ok,number_in_snippet_ok\n"
    )
    results_dir = tmp_path / "results"
    results_dir.mkdir()
    (results_dir / "evaluation.csv").write_text(
        "ticker,figure,stratum,outcome\nACME,revenue,hard,missed\n"
    )

    monkeypatch.setattr(route.config, "DATA_PROCESSED", tmp_path)
    monkeypatch.setattr(route.config, "ROOT", tmp_path)

    rows = route.load_joined_rows()
    assert len(rows) == 1
    row = rows[0]
    assert row["confidence"] == 0.0
    assert row["schema_ok"] is False
    assert route.route(
        row["confidence"],
        row["schema_ok"],
        row["scale_ok"],
        row["citation_ok"],
        row["sanity_ok"],
        row["number_in_snippet_ok"],
        threshold=0.0,
    ) == ("needs_review")
