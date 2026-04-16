"""
Central configuration — all secrets loaded from environment / .env file.
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict
from pydantic import Field


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # ── Fal.AI ────────────────────────────────────────────────────────────────
    fal_key: str = Field("", alias="FAL_KEY")

    # ── Meta (Instagram + Facebook) ───────────────────────────────────────────
    meta_app_id: str = Field("", alias="META_APP_ID")
    meta_app_secret: str = Field("", alias="META_APP_SECRET")
    meta_access_token: str = Field("", alias="META_ACCESS_TOKEN")

    instagram_account_id: str = Field("", alias="INSTAGRAM_ACCOUNT_ID")

    facebook_page_id: str = Field("", alias="FACEBOOK_PAGE_ID")
    facebook_page_access_token: str = Field("", alias="FACEBOOK_PAGE_ACCESS_TOKEN")

    # ── TikTok ────────────────────────────────────────────────────────────────
    tiktok_client_key: str = Field("", alias="TIKTOK_CLIENT_KEY")
    tiktok_client_secret: str = Field("", alias="TIKTOK_CLIENT_SECRET")
    tiktok_access_token: str = Field("", alias="TIKTOK_ACCESS_TOKEN")
    tiktok_open_id: str = Field("", alias="TIKTOK_OPEN_ID")

    # ── LinkedIn ──────────────────────────────────────────────────────────────
    linkedin_client_id: str = Field("", alias="LINKEDIN_CLIENT_ID")
    linkedin_client_secret: str = Field("", alias="LINKEDIN_CLIENT_SECRET")
    linkedin_access_token: str = Field("", alias="LINKEDIN_ACCESS_TOKEN")
    linkedin_person_urn: str = Field("", alias="LINKEDIN_PERSON_URN")
    linkedin_org_urn: Optional[str] = Field(None, alias="LINKEDIN_ORG_URN")

    # ── Infrastructure ────────────────────────────────────────────────────────
    redis_url: str = Field("redis://localhost:6379/0", alias="REDIS_URL")
    database_url: str = Field("sqlite:///./automate.db", alias="DATABASE_URL")

    # ── App ───────────────────────────────────────────────────────────────────
    content_output_dir: Path = Field(Path("./generated_content"), alias="CONTENT_OUTPUT_DIR")
    log_level: str = Field("INFO", alias="LOG_LEVEL")

    def ensure_output_dir(self) -> Path:
        self.content_output_dir.mkdir(parents=True, exist_ok=True)
        return self.content_output_dir

    def validate_platform(self, platform: str) -> bool:
        """Return True if the required credentials for `platform` are set."""
        checks = {
            "instagram": bool(self.meta_access_token and self.instagram_account_id),
            "facebook": bool(self.facebook_page_access_token and self.facebook_page_id),
            "tiktok": bool(self.tiktok_access_token and self.tiktok_open_id),
            "linkedin": bool(self.linkedin_access_token and self.linkedin_person_urn),
        }
        return checks.get(platform.lower(), False)

    def configured_platforms(self) -> list[str]:
        return [p for p in ["instagram", "facebook", "tiktok", "linkedin"] if self.validate_platform(p)]


settings = Settings()
