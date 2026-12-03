"""Retries and pauses for tests that call the real TTS and speech-to-text services.

The Azure Speech resource of the tests is on the free pricing tier F0.
F0 allows 20 TTS requests per 60 seconds and 1 concurrent speech-to-text request.
Azure answers with an error when a limit is exceeded. A later attempt passes.
"""

import time
import warnings
from collections.abc import Callable

# Seconds to wait before the second, the third and the fourth attempt.
# The sum is 65 seconds. It is longer than the 60-second window of the F0 limit.
WAITS_BETWEEN_ATTEMPTS_S = (5, 15, 45)

# All tests of one pytest session share these waiting seconds.
# When they are used up, a failed call is not repeated anymore.
# So a service that is down fails the tests fast, before the job time limit.
_remaining_wait_budget_s = 300.0

# 3.5 seconds between two requests give at most 17 Azure TTS requests per 60 seconds.
_MIN_SECONDS_BETWEEN_AZURE_TTS_REQUESTS = 3.5
_last_azure_tts_request_at: float | None = None


def call_with_retries[T](
    call: Callable[[], T],
    description: str,
    retry_on: tuple[type[Exception], ...] = (Exception,),
) -> T:
    """Run `call`. Repeat it after a wait when it raises one of `retry_on`."""
    global _remaining_wait_budget_s

    for wait_s in (*WAITS_BETWEEN_ATTEMPTS_S, None):
        try:
            return call()
        except retry_on as exc:
            if wait_s is None or wait_s > _remaining_wait_budget_s:
                raise
            _remaining_wait_budget_s -= wait_s
            # pytest lists warnings at the end of the run, also for tests that pass.
            warnings.warn(
                f"{description} failed: {type(exc).__name__}: {exc}. "
                f"Next attempt in {wait_s} seconds.",
                stacklevel=2,
            )
            time.sleep(wait_s)

    raise AssertionError("unreachable: the last attempt returns or raises")


def wait_before_azure_tts_request() -> None:
    """Keep the Azure TTS requests of the tests below the F0 limit."""
    global _last_azure_tts_request_at

    if _last_azure_tts_request_at is not None:
        seconds_since_last_request = time.monotonic() - _last_azure_tts_request_at
        remaining_s = (
            _MIN_SECONDS_BETWEEN_AZURE_TTS_REQUESTS - seconds_since_last_request
        )
        if remaining_s > 0:
            time.sleep(remaining_s)
    _last_azure_tts_request_at = time.monotonic()
