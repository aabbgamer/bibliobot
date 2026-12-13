"""Configuração por variáveis de ambiente (veja .env.example)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


def _bool(value: str | None, default: bool) -> bool:
    if value is None or value == "":
        return default
    return value.strip().lower() in {"1", "true", "sim", "yes", "on"}


def _ints(value: str | None) -> frozenset[int]:
    return frozenset(int(v) for v in (value or "").replace(";", ",").split(",") if v.strip().lstrip("-").isdigit())


@dataclass(frozen=True)
class Config:
    token: str = ""
    data_dir: Path = Path("data")
    admin_ids: frozenset[int] = field(default_factory=frozenset)
    default_tz: str = "America/Bahia"
    default_languages: tuple[str, ...] = ("pt", "en")
    max_file_mb: int = 48
    downloads_per_hour: int = 15
    public_domain_years: int = 70
    strict_public_domain: bool = True
    page_size: int = 1600
    gutendex_url: str = "https://gutendex.com"
    openlibrary_url: str = "https://openlibrary.org"
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    elevenlabs_model: str = "eleven_multilingual_v2"

    @property
    def tts_enabled(self) -> bool:
        return bool(self.elevenlabs_api_key and self.elevenlabs_voice_id)

    @property
    def db_path(self) -> Path:
        return self.data_dir / "biblio.sqlite3"

    @property
    def books_dir(self) -> Path:
        return self.data_dir / "books"

    @property
    def files_dir(self) -> Path:
        return self.data_dir / "files"

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Config":
        e = dict(os.environ if env is None else env)
        langs = tuple(x.strip() for x in e.get("DEFAULT_LANGUAGES", "pt,en").split(",") if x.strip())
        return cls(
            token=e.get("TELEGRAM_BOT_TOKEN", "").strip(),
            data_dir=Path(e.get("DATA_DIR", "data")).expanduser(),
            admin_ids=_ints(e.get("ADMIN_IDS")),
            default_tz=e.get("DEFAULT_TZ", "America/Bahia"),
            default_languages=langs or ("pt", "en"),
            max_file_mb=int(e.get("MAX_FILE_MB", "48")),
            downloads_per_hour=int(e.get("DOWNLOADS_PER_HOUR", "15")),
            public_domain_years=int(e.get("PUBLIC_DOMAIN_YEARS", "70")),
            strict_public_domain=_bool(e.get("STRICT_PUBLIC_DOMAIN"), True),
            page_size=int(e.get("PAGE_SIZE", "1600")),
            gutendex_url=e.get("GUTENDEX_URL", "https://gutendex.com"),
            openlibrary_url=e.get("OPENLIBRARY_URL", "https://openlibrary.org"),
            elevenlabs_api_key=e.get("ELEVENLABS_API_KEY", "").strip(),
            elevenlabs_voice_id=e.get("ELEVENLABS_VOICE_ID", "").strip(),
            elevenlabs_model=e.get("ELEVENLABS_MODEL", "eleven_multilingual_v2"),
        )
