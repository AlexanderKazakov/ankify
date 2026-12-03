from types import SimpleNamespace

import pytest

from . import live_api_retries
from .live_api_retries import call_with_retries, wait_before_azure_tts_request


@pytest.fixture
def fake_time(monkeypatch) -> SimpleNamespace:
    """Replace the clock of `live_api_retries`, so the tests do not wait.

    `fake_time.waits` lists the seconds of every `sleep` call.
    `fake_time.now` is the value that `monotonic` returns.
    """
    clock = SimpleNamespace(waits=[], now=100.0)
    clock.sleep = clock.waits.append
    clock.monotonic = lambda: clock.now
    monkeypatch.setattr(live_api_retries, "time", clock)
    monkeypatch.setattr(live_api_retries, "_remaining_wait_budget_s", 300.0)
    monkeypatch.setattr(live_api_retries, "_last_azure_tts_request_at", None)
    return clock


class FailingCall:
    """A call that raises `RuntimeError` a given number of times, then returns."""

    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.attempts = 0

    def __call__(self) -> str:
        self.attempts += 1
        if self.attempts <= self.failures:
            raise RuntimeError("service error")
        return "audio"


def test_call_is_repeated_until_it_passes(fake_time):
    call = FailingCall(failures=2)

    with pytest.warns(UserWarning, match="TTS failed: RuntimeError: service error"):
        result = call_with_retries(call, description="TTS")

    assert result == "audio"
    assert call.attempts == 3
    assert fake_time.waits == [5, 15]


def test_last_error_is_raised_after_four_attempts(fake_time):
    call = FailingCall(failures=10)

    with pytest.warns(UserWarning), pytest.raises(RuntimeError, match="service error"):
        call_with_retries(call, description="TTS")

    assert call.attempts == 4
    assert fake_time.waits == [5, 15, 45]


def test_call_is_not_repeated_when_the_waiting_seconds_are_used_up(
    fake_time, monkeypatch
):
    monkeypatch.setattr(live_api_retries, "_remaining_wait_budget_s", 10.0)
    call = FailingCall(failures=10)

    with pytest.warns(UserWarning), pytest.raises(RuntimeError, match="service error"):
        call_with_retries(call, description="TTS")

    # The wait of 5 seconds fits into 10 seconds. The next wait of 15 seconds does not.
    assert call.attempts == 2
    assert fake_time.waits == [5]
    assert live_api_retries._remaining_wait_budget_s == 5.0


def test_error_of_another_type_is_not_repeated(fake_time):
    call = FailingCall(failures=10)

    with pytest.raises(RuntimeError, match="service error"):
        call_with_retries(call, description="TTS", retry_on=(ValueError,))

    assert call.attempts == 1
    assert fake_time.waits == []


def test_azure_tts_requests_keep_a_minimum_distance(fake_time):
    wait_before_azure_tts_request()
    assert fake_time.waits == []

    fake_time.now += 1.0
    wait_before_azure_tts_request()
    assert fake_time.waits == [pytest.approx(2.5)]

    fake_time.now += 10.0
    wait_before_azure_tts_request()
    assert fake_time.waits == [pytest.approx(2.5)]
