from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT_DIR / ".env"


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://ujevidel:ujevidel_dev@localhost:5432/ujevidel"
    jwt_secret: str = "ujevidel-local-dev-secret-2026-change-in-prod"
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 10080  # 7 дней

    # Админ-панель. Пустой ADMIN_SECRET полностью отключает доступ.
    admin_secret: str = ""
    admin_token_minutes: int = 480

    # Pepper для HMAC-хешей кодов подписки. Если пуст — используется
    # JWT_SECRET. ВАЖНО: смена значения делает все выданные коды
    # недействительными, поэтому в проде задайте отдельный и не меняйте его.
    subscription_code_pepper: str = ""

    # Ограничение на попытки ввода кода подписки.
    subscription_code_attempts: int = 10
    subscription_code_window_seconds: int = 600

    # Ограничение на попытки входа в админ-панель (по IP).
    admin_login_attempts: int = 10
    admin_login_window_seconds: int = 600

    tmdb_api_key: str = ""
    kinopoisk_api_key: str = ""
    kinopoisk_dev_key: str = ""

    use_hf_vibe_model: bool = False
    hf_vibe_model_name: str = "intfloat/multilingual-e5-small"

    model_config = SettingsConfigDict(
        env_file=str(ENV_PATH) if ENV_PATH.exists() else None,
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
