"""Helpers for pulling a specific figure's value out of SEC XBRL companyfacts."""


def get_annual_fact(companyfacts: dict, tags: list[str], fiscal_year_end: str) -> tuple[str | None, float | None]:
    """Try each tag in priority order; return the first one with a 10-K annual
    datapoint ending on fiscal_year_end. Returns (tag_used, value) or (None, None).
    """
    us_gaap = companyfacts.get("facts", {}).get("us-gaap", {})
    for tag in tags:
        if tag not in us_gaap:
            continue
        for unit_values in us_gaap[tag]["units"].values():
            for point in unit_values:
                if point.get("form") != "10-K" or point.get("end") != fiscal_year_end:
                    continue
                if "start" in point and not _is_full_year_duration(point["start"], point["end"]):
                    continue
                return tag, point["val"]
    return None, None


def _is_full_year_duration(start: str, end: str) -> bool:
    from datetime import date

    start_date = date.fromisoformat(start)
    end_date = date.fromisoformat(end)
    return 350 <= (end_date - start_date).days <= 380
