import pytest

from data_pipeline import extract
from starter.api.dott_api import GBFSError
from starter.api.weather_api import WeatherAPIError


def test_with_retries_succeeds_after_failures():
    calls = {"n": 0}
    sleeps = []

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise GBFSError("temporaire")
        return "ok"

    result = extract.with_retries(flaky, (GBFSError,), attempts=3, backoff_seconds=1, sleep=sleeps.append)
    assert result == "ok"
    assert sleeps == [1, 2]


def test_with_retries_raises_extraction_error():
    def always_fail():
        raise WeatherAPIError("down")

    with pytest.raises(extract.ExtractionError, match="down"):
        extract.with_retries(always_fail, (WeatherAPIError,), attempts=2, sleep=lambda _: None)


def test_with_retries_does_not_catch_other_errors():
    def bug():
        raise KeyError("bug")

    with pytest.raises(KeyError):
        extract.with_retries(bug, (GBFSError,), sleep=lambda _: None)


def test_extract_vehicles_and_weather(monkeypatch):
    monkeypatch.setattr(extract, "get_vehicles", lambda: [{"bike_id": "a"}])
    monkeypatch.setattr(
        extract,
        "get_current_weather",
        lambda latitude, longitude: {"current": {"lat": latitude, "lon": longitude}},
    )
    assert extract.extract_vehicles() == [{"bike_id": "a"}]
    assert extract.extract_weather(1.0, 2.0) == {"current": {"lat": 1.0, "lon": 2.0}}
