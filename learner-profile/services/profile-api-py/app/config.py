from pathlib import Path
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_datasets_dir() -> str:
    here = Path(__file__).resolve()
    for candidate in (here.parents[1] / "datasets", here.parents[3] / "datasets" if len(here.parents) > 3 else here.parent):
        if candidate.exists():
            return str(candidate)
    return "/app/datasets"


def _env_file() -> Path | None:
    """learner-profile/.env, whichever folder the server is started from. In Docker, settings come from Compose."""
    here = Path(__file__).resolve()
    return here.parents[3] / ".env" if len(here.parents) > 3 else None


MIN_KEY_LENGTH = 24


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_env_file(), env_ignore_empty=True, extra="ignore")

    app_name: str = "PALS T2I Team 1 — Student Learning Profile & Course Knowledge Base"
    student_hash_salt: str = "local-dev-only-change-me"

    # Access keys, one per team (see access.py). With none set, only this computer can use the API.
    instructor_api_key: str = ""
    partner_kcg_api_key: str = ""
    partner_svce_api_key: str = ""
    tutor_api_key: str = ""
    portal_origins: str = "http://localhost:3000,http://127.0.0.1:3000"

    # Uses local SQLite by default so dev & pytest work zero-config; switch via DATABASE_URL in Docker/Prod
    database_url: str = "sqlite+aiosqlite:///./data/pals_team1.db"
    redis_url: str = "redis://localhost:6379/0"

    rust_engine_http_url: str = "http://localhost:8011"
    rust_engine_grpc_addr: str = "localhost:50051"
    dkt_sidecar_timeout_ms: int = 150
    ai_agent_confidence_threshold: float = 0.80

    litellm_primary_model: str = "gemini/gemini-2.5-flash"
    litellm_fallback_model: str = "ollama/llama3.2:3b"
    gemini_api_key: str = ""
    ollama_base_url: str = "http://localhost:11434"
    clickhouse_http_url: str = ""
    clickhouse_user: str = "default"
    clickhouse_password: str = ""

    datasets_dir: str = _default_datasets_dir()
    artifacts_dir: str = "./data/minio_local"
    otel_logs_file: str = "./data/otel_logs.jsonl"

    @model_validator(mode="after")
    def _check_keys(self):
        keys = [k for k in (self.instructor_api_key, self.partner_kcg_api_key, self.partner_svce_api_key, self.tutor_api_key) if k]
        if any(len(k) < MIN_KEY_LENGTH for k in keys):
            raise ValueError(f"Access keys must have at least {MIN_KEY_LENGTH} characters.")
        if len(set(keys)) != len(keys):
            raise ValueError("Each team needs its own access key.")
        return self


settings = Settings()
