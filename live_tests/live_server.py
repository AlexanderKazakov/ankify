"""The public server of the live tests.

The journeys use the server through `LiveServer`. So the same journeys run against the
server as a process (`server_process.py`) and against the production containers
(`production_containers.py`).
"""

import ssl
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from pathlib import Path

import httpx

PROJECT_DIRECTORY = Path(__file__).parent.parent


class HiddenValues(dict[str, str]):
    """Settings or environment variables. Some values are secrets, like the Azure key.

    pytest prints the arguments of a failed call. So this dict shows only its names.
    """

    def __repr__(self) -> str:
        return "{" + ", ".join(f"{name!r}: <hidden>" for name in self) + "}"


class LiveServer(ABC):
    # The address that app users and AI clients use, without a path.
    url: str
    # The address of the stand-in Google in the browser of the app user. The tests
    # reach the stand-in there too.
    stand_in_google_url: str
    # What an HTTP client needs to check the HTTPS certificate of the server. `True`
    # means the certificates that the computer trusts.
    trusted_certificates: ssl.SSLContext | bool = True

    def http_client(self) -> httpx.AsyncClient:
        """An HTTP client without sign-in, like a browser that opens a link."""
        return httpx.AsyncClient(verify=self.trusted_certificates)

    @abstractmethod
    def start(self) -> None: ...

    @abstractmethod
    def stop(self) -> None:
        """Stops the server like a deployment does it: it may finish open requests."""

    @abstractmethod
    def restart(self) -> None:
        """Stops the server and starts a new one, like a deployment."""

    @abstractmethod
    def log_text(self) -> str:
        """Everything that the server has logged since the start of the run."""

    def log_text_of_all_programs(self) -> str:
        """The logs of all programs that see the requests of the app users."""
        return self.log_text()

    def wait_until_it_answers(
        self, seconds: float, problem: Callable[[], str | None] = lambda: None
    ) -> None:
        """Waits until /health answers. `problem` names a reason to stop waiting."""
        end = time.monotonic() + seconds
        last_error = "no answer"
        while time.monotonic() < end:
            if reason := problem():
                raise RuntimeError(reason)
            try:
                answer = httpx.get(
                    f"{self.url}/health", verify=self.trusted_certificates, timeout=2
                )
                if answer.status_code == 200:
                    return
                last_error = f"HTTP {answer.status_code}"
            except httpx.TransportError as e:
                last_error = repr(e)
            time.sleep(0.1)
        raise RuntimeError(
            f"{self.url}/health did not answer in {seconds} seconds: {last_error}"
        )
