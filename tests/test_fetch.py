import json

import pytest

from src import fetch


def test_find_latest_10k_picks_most_recent_and_excludes_amendments():
    submissions = {
        "filings": {
            "recent": {
                "form": ["10-K", "10-K/A", "10-K", "10-Q"],
                "accessionNumber": ["acc-old", "acc-amend", "acc-new", "acc-q"],
                "filingDate": ["2023-02-01", "2023-06-01", "2024-02-01", "2024-05-01"],
                "reportDate": ["2022-12-31", "2022-12-31", "2023-12-31", "2024-03-31"],
                "primaryDocument": ["old.htm", "amend.htm", "new.htm", "q.htm"],
            }
        }
    }
    result = fetch.find_latest_10k(submissions)
    assert result["accessionNumber"] == "acc-new"
    assert result["form"] == "10-K"


def test_find_latest_10k_returns_none_when_no_10k_present():
    submissions = {
        "filings": {
            "recent": {
                "form": ["10-Q", "8-K"],
                "accessionNumber": ["acc-q", "acc-8k"],
                "filingDate": ["2024-05-01", "2024-03-01"],
                "reportDate": ["2024-03-31", "2024-03-01"],
                "primaryDocument": ["q.htm", "k.htm"],
            }
        }
    }
    assert fetch.find_latest_10k(submissions) is None


def test_fetch_cached_json_skips_network_call_on_cache_hit(tmp_path, monkeypatch):
    cache_path = tmp_path / "cached.json"
    cache_path.write_text(json.dumps({"hello": "world"}))

    def fail_if_called(*args, **kwargs):
        raise AssertionError("should not make a network request on cache hit")

    monkeypatch.setattr(fetch, "_rate_limited_get", fail_if_called)
    result = fetch._fetch_cached_json("https://example.com/unused", cache_path)
    assert result == {"hello": "world"}


def test_fetch_cached_json_writes_cache_on_miss(tmp_path, monkeypatch):
    cache_path = tmp_path / "subdir" / "cached.json"

    class FakeResponse:
        text = json.dumps({"hello": "world"})

        def json(self):
            return json.loads(self.text)

    monkeypatch.setattr(fetch, "_rate_limited_get", lambda url, headers: FakeResponse())
    monkeypatch.setattr(fetch, "_user_agent_headers", lambda: {"User-Agent": "test"})

    result = fetch._fetch_cached_json("https://example.com/unused", cache_path)
    assert result == {"hello": "world"}
    assert cache_path.exists()
