from src import config


def test_cash_tag_map_excludes_restricted_cash():
    # The prompt asks for balance-sheet cash and cash equivalents only, not
    # restricted cash, so ground truth must not fall back to a tag that
    # bundles the two together.
    assert "CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents" not in config.TAG_MAP["cash"]
