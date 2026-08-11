"""Security-boundary tests for the official FRED acquisition client."""

from __future__ import annotations

import pytest

from scripts.acquire_laus_v2 import _validate_fred_url


@pytest.mark.parametrize(
    "url",
    [
        "https://api.stlouisfed.org/fred/release/series?release_id=112",
        "https://api.stlouisfed.org:443/fred/series/observations",
    ],
)
def test_validate_fred_url_accepts_only_official_https_urls(url: str) -> None:
    assert _validate_fred_url(url) == url


@pytest.mark.parametrize(
    "url",
    [
        "http://api.stlouisfed.org/fred/release/series",
        "file:///fred/release/series",
        "https://evil.example/fred/release/series",
        "https://api.stlouisfed.org.evil.example/fred/release/series",
        "https://user:secret@api.stlouisfed.org/fred/release/series",
        "https://api.stlouisfed.org:444/fred/release/series",
        "https://api.stlouisfed.org/not-fred/release/series",
        "https://api.stlouisfed.org/fred/release/series#fragment",
        "https://api.stlouisfed.org:notaport/fred/release/series",
    ],
)
def test_validate_fred_url_rejects_urls_outside_boundary(url: str) -> None:
    with pytest.raises(ValueError):
        _validate_fred_url(url)
