"""Settings read from the environment (and `.env` in development).

Owns: what differs between deployments, with its default. Secrets are `SecretStr`, so they never
print in a repr, a log line or a traceback.
"""

from typing import ClassVar

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config: ClassVar[SettingsConfigDict] = SettingsConfigDict(env_file=".env", extra="ignore")

    # The defaults match the host ports in compose.yaml.
    qdrant_url: str = "http://127.0.0.1:56333"
    redis_url: SecretStr = SecretStr("redis://127.0.0.1:56379/0")
    postgres_dsn: SecretStr = SecretStr(
        "postgresql://konsultant:konsultant@127.0.0.1:55433/konsultant"
    )

    # One deadline per dependency check; the checks run concurrently, so a readiness request
    # takes at most about this long however many dependencies hang.
    probe_timeout_s: float = Field(default=2.0, gt=0, le=30)

    # The Claude API key (from M1: golden-set drafts). None until set in `.env`.
    anthropic_api_key: SecretStr | None = None

    # OpenAI Moderation (M8), only for the comparison of the filters for harmful messages.
    openai_api_key: SecretStr | None = None

    # Traces of the answers (M4). Without both keys there are none.
    langfuse_public_key: SecretStr | None = None
    langfuse_secret_key: SecretStr | None = None
    langfuse_base_url: str = "https://cloud.langfuse.com"
