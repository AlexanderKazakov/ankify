"""The settings of the public server, read from environment variables ANKIFY__..."""

from pathlib import Path

from pydantic import (
    BaseModel,
    Field,
    HttpUrl,
    SecretStr,
    ValidationError,
    field_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict

from ..settings import AzureProviderAccess
from ..usage_limits import UsageLimits

ENVIRONMENT_PREFIX = "ANKIFY__"
NESTING_DELIMITER = "__"


def _required_group():
    """A group of settings that must not be missing as a whole.

    With an empty group as the default, the error for a missing setting names the
    setting and not only its group.
    """
    return Field(default_factory=dict, validate_default=True)


class RequiredAzureProviderAccess(AzureProviderAccess):
    subscription_key: SecretStr


class PublicServerProviders(BaseModel):
    """The public server uses only Azure Speech."""

    azure: RequiredAzureProviderAccess = _required_group()


class PublicServerTTS(BaseModel):
    max_parallel_requests: int | None = Field(default=None, ge=1)


class PublicServerAddress(BaseModel):
    url: HttpUrl = Field(
        description="The address under which the app users reach the server, without a path."
    )

    @property
    def origin(self) -> str:
        """The address without the slash that HttpUrl adds at the end."""
        return str(self.url).rstrip("/")

    listen_address: str = Field(
        default="127.0.0.1",
        description="The network address the server listens on. The default is reachable only from the own computer.",
    )
    listen_port: int = 8000
    decks_directory: Path = Field(
        description="The folder for the finished deck files. The server deletes them after one day."
    )


class PublicServerDatabase(BaseModel):
    url: SecretStr = Field(
        description="For example postgresql://user:password@host:5432/database"
    )


class PublicServerSignIn(BaseModel):
    """Sign-in with Google. The OAuth client is created in the Google Cloud console."""

    google_client_id: str
    google_client_secret: SecretStr
    allowed_emails: str = Field(
        description="The accounts that may sign in: email addresses, separated by commas."
    )

    @field_validator("allowed_emails")
    @classmethod
    def _has_an_email(cls, value: str) -> str:
        if not _split_emails(value):
            raise ValueError("at least one email address is needed")
        return value

    def allowed_email_set(self) -> set[str]:
        return _split_emails(self.allowed_emails)


def _split_emails(value: str) -> set[str]:
    return {email.strip().lower() for email in value.split(",") if email.strip()}


class PublicServerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix=ENVIRONMENT_PREFIX,
        env_nested_delimiter=NESTING_DELIMITER,
        # Docker Compose passes a setting without a value as an empty text.
        env_ignore_empty=True,
        extra="ignore",
    )

    public_server: PublicServerAddress = _required_group()
    providers: PublicServerProviders = _required_group()
    database: PublicServerDatabase = _required_group()
    sign_in: PublicServerSignIn = _required_group()
    tts: PublicServerTTS = PublicServerTTS()
    usage_limits: UsageLimits = UsageLimits()


class SettingsError(Exception):
    """A setting is missing or wrong. The text names the environment variable."""


def read_public_server_settings() -> PublicServerSettings:
    try:
        return PublicServerSettings()
    except ValidationError as e:
        # The text of a ValidationError contains the values, and some are secret.
        problems = [
            ENVIRONMENT_PREFIX
            + NESTING_DELIMITER.join(str(part) for part in problem["loc"]).upper()
            + f": {problem['msg']}"
            for problem in e.errors(include_input=False, include_url=False)
        ]
    raise SettingsError("Wrong settings:\n" + "\n".join(problems))
