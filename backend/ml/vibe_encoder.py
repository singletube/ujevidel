import hashlib
import logging
import math
import re
import threading
from functools import lru_cache

import numpy as np

from app.config import settings

logger = logging.getLogger(__name__)

VIBE_DIM = 384
_HF_LOCK = threading.Lock()

# Группы атмосферных/семантических концептов (первые 64 измерения вектора выделены под явные вайб-концепты,
# остальные 320 — под стеммы слов и символьные n-граммы). Это дает отличное качество даже без интернета.
VIBE_CONCEPTS: list[tuple[str, list[str]]] = [
    ("new_year_christmas", ["новогод", "новый год", "рождеств", "санта", "дед мороз", "елк", "ёлк", "гирлянд", "курант", "мандарин", "christmas", "new year", "xmas", "santa", "holiday"]),
    ("winter_snow", ["зим", "зима", "зимн", "снег", "снеж", "мороз", "метел", "вьюг", "лед", "льда", "коньк", "winter", "snow", "frost", "ice"]),
    ("autumn", ["осен", "осень", "сентябр", "октябр", "ноябр", "листв", "дожд", "пасмур", "сыр", "промозг", "autumn", "rain", "fall"]),
    ("summer_sun", ["лет", "лето", "летн", "солнц", "пляж", "море", "жар", "отпуск", "каникул", "summer", "beach", "sun"]),
    ("dark_gloomy", ["мрач", "темн", "гнет", "депресс", "безысход", "тяжел", "траг", "жест", "grim", "dark", "bleak", "gloomy"]),
    ("noir", ["нуар", "неонуар", "тени", "неон", "ночн", "noir", "neon", "shadow", "night"]),
    ("detective_mystery", ["детектив", "расслед", "убий", "маньяк", "исчез", "улик", "следств", "загад", "тайн", "mystery", "detective", "murder", "crime"]),
    ("thriller_suspense", ["триллер", "напряж", "саспенс", "погон", "опасн", "парано", "thriller", "suspense", "tension"]),
    ("sci_fi_space", ["фантаст", "космос", "планет", "будущ", "кибер", "робот", "ии", "время", "sci-fi", "space", "future", "cyberpunk"]),
    ("magic_fairy", ["волшеб", "маги", "сказк", "сказоч", "чуд", "фэнтез", "хогвартс", "magic", "fantasy", "fairy"]),
    ("cozy_warm", ["уют", "тепл", "добр", "лампов", "друж", "семь", "сказ", "чуд", "cozy", "warm", "heartwarming", "whimsical"]),
    ("romance_love", ["любов", "романт", "мелодрам", "свидан", "чувств", "сердц", "влюблен", "love", "romance"]),
    ("family_kids", ["семейн", "семь", "детск", "дет", "мульт", "анимац", "family", "kids", "animation"]),
    ("horror_scary", ["ужас", "хоррор", "страш", "пуга", "мистик", "призрак", "демон", "кошмар", "horror", "scary", "ghost"]),
    ("psychological", ["психолог", "разум", "безум", "сознан", "сон", "сны", "память", "травм", "psychological", "mind", "dream"]),
    ("philosophical", ["философ", "смысл", "экзистенц", "одиноч", "медитатив", "неспеш", "slow", "philosophical", "meditative"]),
    ("action_drive", ["экшн", "боев", "драйв", "перестрел", "динамич", "адреналин", "action", "fast", "adrenaline"]),
    ("comedy_satire", ["комед", "юмор", "сатир", "ирон", "смеш", "абсурд", "черн юмор", "comedy", "satire", "funny"]),
    ("road_journey", ["дорог", "путешеств", "роуд", "поездк", "трасс", "авто", "путь", "road", "journey", "trip"]),
    ("crime_gangster", ["криминал", "бандит", "мафи", "гангстер", "ограблен", "тюрьм", "афер", "90-е", "crime", "mafia", "heist"]),
    ("historical_epic", ["истор", "эпос", "войн", "древн", "средневек", "импер", "history", "epic", "war"]),
    ("war_military", ["воен", "войн", "фронт", "солдат", "арми", "битв", "war", "military"]),
    ("visually_stunning", ["визуал", "оператор", "кадр", "красив", "эстет", "симметр", "палитр", "цветокор", "cinematography", "visual"]),
    ("music_sound", ["музык", "саундтрек", "джаз", "оркестр", "мюзикл", "барабан", "music", "soundtrack", "jazz"]),
    ("small_town", ["провинц", "городок", "маленьк город", "глубин", "деревн", "остров", "маяк", "small town", "island", "lighthouse"]),
    ("russian_context", ["росс", "совет", "москв", "питер", "петербург", "панел", "хрущев", "русск", "russian"]),
]


def _tokenize(text: str) -> list[str]:
    return re.findall(r"[a-zа-яё0-9]+", text.lower())


def _hash_bucket(token: str, start: int, size: int) -> int:
    digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
    val = int.from_bytes(digest, "little")
    return start + (val % size)


@lru_cache(maxsize=1)
def _load_hf_model():
    if not settings.use_hf_vibe_model:
        return None
    # Первая загрузка занимает секунды; lock не даёт нескольким потокам
    # (прогрев + первый запрос) загружать модель параллельно.
    with _HF_LOCK:
        try:
            from sentence_transformers import SentenceTransformer

            model = SentenceTransformer(settings.hf_vibe_model_name)
            logger.info("HF vibe-энкодер загружен: %s", settings.hf_vibe_model_name)
            return model
        except Exception as exc:
            logger.warning(
                "HF vibe-энкодер недоступен (%s), используется хэш-энкодер", exc
            )
            return None


def hf_vibe_active() -> bool:
    """True, если реально используется HF-модель, а не хэш-фоллбэк."""
    return _load_hf_model() is not None


def _hash_vibe(text: str) -> list[float]:
    """Локальный офлайн-энкодер: концепты + стеммы + символьные 3-граммы."""
    vec = np.zeros(VIBE_DIM, dtype=np.float32)
    lowered = text.lower()

    # 1. Семантические концепты (первые 64 координаты, с усиленным весом)
    for idx, (_, stems) in enumerate(VIBE_CONCEPTS):
        hits = sum(1 for s in stems if s in lowered)
        if hits > 0:
            vec[idx] += 3.5 * math.log1p(hits)

    # 2. Токены, стеммы (первые 4-5 букв) и символьные 3-граммы (остальные 320 координат)
    tokens = _tokenize(lowered)
    for tok in tokens:
        b1 = _hash_bucket(f"w:{tok}", 64, 160)
        vec[b1] += 1.0
        if len(tok) >= 4:
            stem = tok[:5]
            b2 = _hash_bucket(f"s:{stem}", 64, 160)
            vec[b2] += 0.85
        padded = f"<{tok}>"
        for i in range(len(padded) - 2):
            gram = padded[i : i + 3]
            b3 = _hash_bucket(f"g:{gram}", 224, 160)
            vec[b3] += 0.15

    norm = float(np.linalg.norm(vec))
    if norm > 1e-8:
        vec /= norm
    return vec.tolist()


def encode_vibe_texts(
    texts: list[str],
    *,
    is_query: bool = False,
) -> list[list[float]]:
    """
    Кодирует пачку текстов в L2-нормированные векторы 384d.

    Для E5-моделей важны префиксы: `query:` для поискового запроса и
    `passage:` для описания фильма. Без них качество заметно падает.
    """
    cleaned = [(text or "").strip() for text in texts]
    if not cleaned:
        return []

    hf_model = _load_hf_model()
    if hf_model is not None:
        prefix = "query: " if is_query else "passage: "
        non_empty = [i for i, text in enumerate(cleaned) if text]
        if non_empty:
            inputs = [prefix + cleaned[i] for i in non_empty]
            vectors = hf_model.encode(
                inputs,
                normalize_embeddings=True,
                batch_size=32,
                show_progress_bar=False,
            )
            arr = np.asarray(vectors, dtype=np.float32)
            if arr.ndim == 2 and arr.shape[1] == VIBE_DIM:
                result = [[0.0] * VIBE_DIM for _ in cleaned]
                for position, index in enumerate(non_empty):
                    result[index] = arr[position].tolist()
                return result

    return [_hash_vibe(text) if text else [0.0] * VIBE_DIM for text in cleaned]


def encode_vibe_text(text: str, *, is_query: bool = False) -> list[float]:
    """Превращает текст фильма или поисковый запрос в вектор 384d."""
    return encode_vibe_texts([text], is_query=is_query)[0]


def encode_vibe_query(text: str) -> list[float]:
    """Вектор поискового запроса по вайбу (с query-префиксом для E5)."""
    return encode_vibe_text(text, is_query=True)
