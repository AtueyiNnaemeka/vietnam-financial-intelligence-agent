from evaluations.score import first_figure, is_correct, summarise

CASE = {"kind": "answerable", "expected_value": "1,000,000"}


def test_first_figure_ignores_years():
    assert first_figure("HPG 2025 Net Revenue: 1,005,000 VND.") == 1005000
    assert first_figure("2030 is not present. Available years: 2023, 2024.") is None


def test_one_percent_tolerance():
    assert is_correct(CASE, "value: 1,009,000 VND")
    assert not is_correct(CASE, "value: 1,020,000 VND")
    assert not is_correct(CASE, "NOT AVAILABLE")


def test_figure_on_unanswerable_question_fails():
    case = {"kind": "unanswerable", "expected_value": ""}
    assert is_correct(case, "NOT AVAILABLE")
    assert not is_correct(case, "HPG revenue: 1,000,000 VND")


def test_summary_needs_both_criteria():
    base = {"latency_ms": 1, "tokens_in": 0, "tokens_out": 0}
    results = [{**base, "kind": "answerable", "correct": True},
               {**base, "kind": "unanswerable", "correct": False}]
    assert summarise(results)["passed"] is False
