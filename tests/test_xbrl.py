from src.xbrl import get_annual_fact


def _companyfacts(tag, points):
    return {"facts": {"us-gaap": {tag: {"units": {"USD": points}}}}}


def test_picks_first_matching_tag_in_priority_order():
    facts = {
        "facts": {
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {"start": "2024-01-01", "end": "2024-12-31", "val": 100, "form": "10-K"}
                        ]
                    }
                },
                "RevenueFromContractWithCustomerExcludingAssessedTax": {
                    "units": {
                        "USD": [
                            {"start": "2024-01-01", "end": "2024-12-31", "val": 200, "form": "10-K"}
                        ]
                    }
                },
            }
        }
    }
    tag, value = get_annual_fact(
        facts, ["RevenueFromContractWithCustomerExcludingAssessedTax", "Revenues"], "2024-12-31"
    )
    assert tag == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert value == 200


def test_skips_non_10k_and_wrong_period_points():
    points = [
        {"start": "2024-01-01", "end": "2024-12-31", "val": 999, "form": "10-Q"},
        {"start": "2023-01-01", "end": "2023-12-31", "val": 50, "form": "10-K"},
        {"start": "2024-01-01", "end": "2024-12-31", "val": 100, "form": "10-K"},
    ]
    tag, value = get_annual_fact(_companyfacts("Revenues", points), ["Revenues"], "2024-12-31")
    assert value == 100


def test_skips_quarterly_duration_even_if_end_date_matches():
    points = [
        {"start": "2024-10-01", "end": "2024-12-31", "val": 30, "form": "10-K"},
    ]
    tag, value = get_annual_fact(_companyfacts("Revenues", points), ["Revenues"], "2024-12-31")
    assert tag is None and value is None


def test_instant_concepts_have_no_start_and_are_not_filtered():
    points = [{"end": "2024-12-31", "val": 500, "form": "10-K"}]
    tag, value = get_annual_fact(_companyfacts("Assets", points), ["Assets"], "2024-12-31")
    assert value == 500


def test_returns_none_when_no_tag_matches():
    tag, value = get_annual_fact({"facts": {"us-gaap": {}}}, ["Assets"], "2024-12-31")
    assert tag is None and value is None


def test_prefers_datapoint_matching_the_filing_accession():
    # Same period reported twice: once (restated) as a prior-year comparative
    # in a later filing, once in the filing we actually extracted from.
    points = [
        {"start": "2024-01-01", "end": "2024-12-31", "val": 999, "form": "10-K", "accn": "0001-25-000002"},
        {"start": "2024-01-01", "end": "2024-12-31", "val": 100, "form": "10-K", "accn": "0001-24-000001"},
    ]
    tag, value = get_annual_fact(
        _companyfacts("Revenues", points), ["Revenues"], "2024-12-31", accession="0001-24-000001"
    )
    assert tag == "Revenues"
    assert value == 100


def test_falls_back_to_first_match_when_accession_does_not_match_any_point():
    points = [
        {"start": "2024-01-01", "end": "2024-12-31", "val": 999, "form": "10-K", "accn": "0001-25-000002"},
    ]
    tag, value = get_annual_fact(
        _companyfacts("Revenues", points), ["Revenues"], "2024-12-31", accession="0001-99-999999"
    )
    assert value == 999


def test_no_accession_given_keeps_first_match_behavior():
    points = [
        {"start": "2024-01-01", "end": "2024-12-31", "val": 100, "form": "10-K", "accn": "0001-24-000001"},
        {"start": "2024-01-01", "end": "2024-12-31", "val": 999, "form": "10-K", "accn": "0001-25-000002"},
    ]
    tag, value = get_annual_fact(_companyfacts("Revenues", points), ["Revenues"], "2024-12-31")
    assert value == 100
