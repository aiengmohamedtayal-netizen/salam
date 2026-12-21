from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_API_DIR = Path(__file__).resolve().parents[1]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AMAL_",
        env_file=_API_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    env: Literal["development", "test", "production"]
    allowed_origins: str = "http://localhost:5173"
    database_path: str = "./data/amal.sqlite3"
    max_text_length: int = Field(default=2500, ge=15, le=10000)
    rate_limit: str = "30/minute"
    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""
    frontend_url: str = "http://127.0.0.1:5173"
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from_name: str = "منصة أمل | AMAL"
    otp_dev_window: bool = False
    sovereign_api_key: str = ""
    sovereign_base_url: str = "https://backend.sovereigneg.com/v1"
    sovereign_model: str = "SovereignEG/Qwen3.8-27B-FP8"
    text_model_path: str = ""
    trimodal_model_path: str = ""
    model_device: Literal["auto", "cpu", "cuda"] = "auto"
    voice_model_dir: str = ""
    voice_integration_dir: str = ""
    voice_device: Literal["auto", "cpu", "cuda"] = "cpu"
    max_audio_bytes: int = Field(default=15 * 1024 * 1024, ge=1024, le=50 * 1024 * 1024)
    image_cache_dir: str = "./.cache/image_models"
    image_device: Literal["auto", "cpu", "cuda"] = "auto"
    max_image_bytes: int = Field(default=10 * 1024 * 1024, ge=1024, le=25 * 1024 * 1024)
    max_video_bytes: int = Field(default=50 * 1024 * 1024, ge=1024, le=100 * 1024 * 1024)
    video_affect_model_dir: str = ""
    video_affect_device: Literal["cpu", "auto", "cuda"] = "cpu"

    @model_validator(mode="after")
    def require_https_for_production(self):
        if self.env != "production":
            return self

        frontend = urlsplit(self.frontend_url)
        if (
            frontend.scheme != "https"
            or not frontend.netloc
            or frontend.path not in ("", "/")
            or frontend.query
            or frontend.fragment
        ):
            raise ValueError("AMAL_FRONTEND_URL must be an HTTPS origin in production")

        if not self.origins:
            raise ValueError("AMAL_ALLOWED_ORIGINS must contain HTTPS origins in production")
        for origin in self.origins:
            parsed = urlsplit(origin)
            if parsed.scheme != "https" or not parsed.netloc or parsed.path or parsed.query or parsed.fragment:
                raise ValueError("AMAL_ALLOWED_ORIGINS must contain only HTTPS origins in production")

        if self.google_redirect_uri:
            redirect = urlsplit(self.google_redirect_uri)
            if redirect.scheme != "https" or not redirect.netloc:
                raise ValueError("AMAL_GOOGLE_REDIRECT_URI must use HTTPS in production")

        return self

    @property
    def google_auth_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret and self.google_redirect_uri)

    @property
    def origins(self) -> list[str]:
        return [item.strip() for item in self.allowed_origins.split(",") if item.strip()]


settings = Settings()
