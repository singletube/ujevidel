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

    # Реферальная программа. Оба участника получают бонусные дни после
    # первой платной активации приглашённого. 0 дней выключает начисление.
    referral_bonus_days: int = 7
    # Максимум награждённых приглашений на одного приглашающего.
    # 0 — без ограничения. Приглашённый получает бонус в любом случае.
    referral_max_rewards: int = 20

    # Telegram-бот. Пустой TELEGRAM_BOT_TOKEN полностью выключает бота:
    # API привязки отвечает 503, polling-скрипт не стартует.
    telegram_bot_token: str = ""
    # Username бота без @ — нужен для deep-link вида t.me/<username>?start=...
    telegram_bot_username: str = ""
    # Сколько живёт одноразовая ссылка привязки.
    telegram_link_ttl_minutes: int = 15
    # Базовый URL Bot API. Отдельная настройка упрощает тесты и прокси.
    telegram_api_base: str = "https://api.telegram.org"
    # Если DNS/часть IP Telegram заблокированы, можно явно указать рабочий
    # IP. Бот подменит только разрешение имени api.telegram.org в своём
    # процессе; TLS-сертификат и SNI остаются настоящими.
    telegram_api_ip: str = ""
    # Прокси для Bot API, если api.telegram.org недоступен напрямую.
    # Пример: http://user:pass@host:3128 или socks5://host:1080
    # (для SOCKS нужен пакет socksio: pip install "httpx[socks]").
    telegram_proxy: str = ""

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
