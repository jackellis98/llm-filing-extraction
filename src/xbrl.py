"""Helpers for pulling a specific figure's value out of SEC XBRL companyfacts."""


def get_annual_fact(
    companyfacts: dict, tags: list[str], fiscal_year_end: str, accession: str | None = None
) -> tuple[str | None, float | None]:
    """Try each tag in priority order; return the first one with a 10-K annual
    datapoint ending on fiscal_year_end. Returns (tag_used, value) or (None, None).

    A later filing can re-report the same fiscal period as a prior-year
    comparative -- possibly restated -- giving two datapoints with the same
    `end` but different `accn` (accession number) and value. When `accession`
    is given (the accession of the filing we actually extracted from), we
    prefer the datapoint whose accn matches it, so a later restatement can't
    silently override the value as originally filed. Falls back to the first
    matching datapoint if none matches that accession, or if accession isn't
    given.
    """
    us_gaap = companyfacts.get("facts", {}).get("us-gaap", {})
    for tag in tags:
        if tag not in us_gaap:
            continue
        candidates = []
        for unit_values in us_gaap[tag]["units"].values():
            for point in unit_values:
                if point.get("form") != "10-K" or point.get("end") != fiscal_year_end:
                    continue
                if "start" in point and not _is_full_year_duration(point["start"], point["end"]):
                    continue
                candidates.append(point)
        if not candidates:
            continue
        if accession:
            matching_accession = [p for p in candidates if p.get("accn") == accession]
            if matching_accession:
                return tag, matching_accession[0]["val"]
        return tag, candidates[0]["val"]
    return None, None


def _is_full_year_duration(start: str, end: str) -> bool:
    from datetime import date

    start_date = date.fromisoformat(start)
    end_date = date.fromisoformat(end)
    return 350 <= (end_date - start_date).days <= 380
