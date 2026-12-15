"""Settings, read from environment variables and the .env file in the project root."""
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    app_env: str = "development"
    data_dir: Path = ROOT / "data"
    database_url: str = ""
    qdrant_url: str = ""
    qdrant_api_key: str = ""

    gemini_api_key: str = ""
    # Tried in order, so a busy or retired model does not stop the app.
    gemini_models: str = "gemini-3.5-flash-lite,gemini-3.1-flash-lite,gemini-3.5-flash,gemini-3.8-flash"

    embed_model: str = "BAAI/bge-small-en-v1.5"
    rerank_model: str = "Xenova/ms-marco-MiniLM-L-6-v2"

    jwt_secret: str = ""
    admin_password: str = ""
    supervisor_password: str = ""
    technician_password: str = ""

    max_upload_mb: int = 100
    # When the manual does not cover a question, offer general maintenance advice from Gemini, clearly labelled.
    general_advice: bool = True
    static_dir: Path = ROOT / "frontend" / "out"

    @property
    def has_gemini(self) -> bool:
        key = self.gemini_api_key.strip()
        return bool(key) and not key.startswith("PASTE")

    @property
    def db_url(self) -> str:
        return self.database_url or f"sqlite:///{(self.data_dir / 'geargenie.db').as_posix()}"

    def secret(self) -> str:
        """JWT signing key: from the environment, or generated once and kept in the data folder."""
        if self.jwt_secret:
            return self.jwt_secret
        path = self.data_dir / "jwt_secret"
        if not path.exists():
            self.data_dir.mkdir(parents=True, exist_ok=True)
            path.write_text(secrets.token_hex(32))
        return path.read_text().strip()


@lru_cache
def get_settings() -> Settings:
    return Settings()
