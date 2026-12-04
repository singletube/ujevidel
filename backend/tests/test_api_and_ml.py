import pytest
import torch
from httpx import ASGITransport, AsyncClient

from app.database import engine, init_db
from app.main import app
from ml.models.two_tower import (
    ITEM_EMB_DIM,
    NUM_CRITERIA,
    NUM_NUMERIC_FEATS,
    MovieTwoTowerNet,
    VIBE_DIM,
)
from scripts.seed_movies import seed


@pytest.fixture(scope="session", autouse=True)
async def setup_db():
    await init_db()
    await seed()
    await engine.dispose()
    yield
    await engine.dispose()


async def _register(client: AsyncClient, username: str, email: str, name: str) -> tuple[str, int]:
    res = await client.post(
        "/api/auth/register",
        json={
            "username": username,
            "email": email,
            "display_name": name,
            "password": "secret_password_123",
        },
    )
    if res.status_code == 409:
        res = await client.post(
            "/api/auth/login",
            json={"username_or_email": username, "password": "secret_password_123"},
        )
    assert res.status_code in (200, 201), res.text
    data = res.json()
    return data["access_token"], data["user"]["id"]


async def _register_with_referral(
    client: AsyncClient,
    username: str,
    email: str,
    name: str,
    referral_code: str,
) -> tuple[str, int, str]:
    res = await client.post(
        "/api/auth/register",
        json={
            "username": username,
            "email": email,
            "display_name": name,
            "password": "secret_password_123",
            "referral_code": referral_code,
        },
    )
    assert res.status_code == 201, res.text
    data = res.json()
    return data["access_token"], data["user"]["id"], data["user"]["referral_code"]


async def _activate_subscription(
    client: AsyncClient,
    headers: dict,
    plan: str = "year",
    batch: str = "tests",
) -> str:
    """Создаёт код через сервис и активирует его. Возвращает код."""
    from app.database import AsyncSessionLocal
    from app.subscription_codes import create_subscription_codes

    async with AsyncSessionLocal() as db:
        created = await create_subscription_codes(db, plan, 1, batch=batch)
        await db.commit()
        code = created[0].code

    res = await client.post(
        "/api/subscriptions/activate",
        headers=headers,
        json={"code": code},
    )
    assert res.status_code == 200, res.text
    return code


def test_two_tower_forward_pass():
    model = MovieTwoTowerNet(emb_dim=ITEM_EMB_DIM)
    B, H = 2, 4
    vibe = torch.randn(B, VIBE_DIM)
    num = torch.randn(B, NUM_NUMERIC_FEATS)
    ent = torch.randint(1, 100, (B, 24))
    ent_type = torch.randint(1, 5, (B, 24))

    h_emb = torch.randn(B, H, ITEM_EMB_DIM)
    h_sig = torch.rand(B, H, 1) * 2 - 1
    h_crit = torch.zeros(B, H, NUM_CRITERIA)
    h_mask = torch.ones(B, H)

    probs = model(vibe, num, ent, h_emb, h_sig, h_crit, h_mask, ent_type)
    assert probs.shape == (B,)
    assert torch.all((probs >= 0.0) & (probs <= 1.0))

    # Обратная совместимость: без типов все сущности считаются одним типом.
    probs_default = model(vibe, num, ent, h_emb, h_sig, h_crit, h_mask)
    assert probs_default.shape == (B,)


def test_training_metrics_and_soft_labels():
    from ml.train_two_tower import _auc, _ndcg_at_k, _soft_label

    assert _soft_label(-1.0) == 0.0
    assert abs(_soft_label(0.0) - 0.5) < 1e-9
    assert _soft_label(1.0) == 1.0
    # Идеальное разделение классов
    assert _auc([0.0, 0.0, 1.0, 1.0], [0.1, 0.2, 0.8, 0.9]) == 1.0
    # Одинаковые скоры — случайное угадывание
    assert _auc([0.0, 1.0], [0.5, 0.5]) == 0.5
    # Идеальный порядок в NDCG
    assert _ndcg_at_k([1.0, 0.0], [0.9, 0.1]) == 1.0


def test_ranker_features_are_bounded():
    from app.models import Movie
    from ml.features import PersonWeights
    from ml.ranker import NUM_RANKER_FEATURES, build_ranker_features

    movie = Movie(
        id=1002,
        title_ru="Выброс",
        title_orig="Outlier",
        release_year=1850,
        runtime_minutes=600,
        kp_rating=10.0,
        imdb_rating=10.0,
        kp_votes=10_000_000,
        imdb_votes=10_000_000,
        overview="",
        genres=["Драма", "Комедия", "Ужасы"],
        countries=[],
        directors=["Режиссер"],
        cinematographers=["Оператор"],
        cast_members=["Актер 1", "Актер 2", "Актер 3"],
        keywords=[],
        criteria_profile={c: 1.0 for c in ("script", "acting", "directing")},
    )
    weights = PersonWeights(
        directors={"режиссер": 99.0},
        cinematographers={"оператор": 99.0},
        actors={"актер 1": 99.0, "актер 2": 99.0, "актер 3": 99.0},
        genres={"Драма": 99.0, "Комедия": 99.0, "Ужасы": 99.0},
        criteria={"script": 99.0, "acting": 99.0, "directing": 99.0},
    )

    features = build_ranker_features(movie, neural_score=5.0, weights=weights)
    assert len(features) == NUM_RANKER_FEATURES
    assert all(0.0 <= value <= 1.0 for value in features)


def test_ranker_net_forward_shape():
    from ml.ranker import NUM_RANKER_FEATURES, RankerNet

    model = RankerNet()
    logits = model(torch.rand(3, NUM_RANKER_FEATURES))
    assert logits.shape == (3,)


def _ranker_test_movie():
    from app.models import Movie

    return Movie(
        id=1003,
        title_ru="Ранкер",
        title_orig="Ranker",
        release_year=2010,
        runtime_minutes=120,
        kp_rating=8.0,
        imdb_rating=7.5,
        kp_votes=1000,
        imdb_votes=2000,
        overview="",
        genres=["Драма"],
        countries=[],
        directors=[],
        cinematographers=[],
        cast_members=[],
        keywords=[],
        criteria_profile={},
    )


def test_ranker_absent_falls_back_to_heuristic(monkeypatch):
    from ml import ranker
    from ml.features import PersonWeights, heuristic_taste_score
    from ml.recommender import _score_movie_for_user

    monkeypatch.setattr(
        ranker, "RANKER_CHECKPOINT", ranker.CHECKPOINT_DIR / "missing_ranker.pt"
    )
    ranker.clear_ranker_cache()
    try:
        movie = _ranker_test_movie()
        weights = PersonWeights()
        score = _score_movie_for_user(movie, None, None, weights)
        expected = heuristic_taste_score(movie, 0.5, weights)
        assert abs(score[0] - round(expected, 4)) < 1e-6
    finally:
        ranker.clear_ranker_cache()


def test_ranker_checkpoint_roundtrip(monkeypatch, tmp_path):
    from ml import ranker
    from ml.features import PersonWeights

    ranker.clear_ranker_cache()
    path = tmp_path / "ranker.pt"
    model = ranker.RankerNet()

    def _save(enabled: bool) -> None:
        torch.save(
            {
                "state_dict": model.state_dict(),
                "features": list(ranker.RANKER_FEATURES),
                "enabled": enabled,
            },
            path,
        )
        ranker.clear_ranker_cache()

    monkeypatch.setattr(ranker, "RANKER_CHECKPOINT", path)
    try:
        _save(True)
        score = ranker.predict_taste_score(
            _ranker_test_movie(), 0.6, PersonWeights()
        )
        assert score is not None
        assert 0.0 <= score <= 1.0

        _save(False)
        assert (
            ranker.predict_taste_score(_ranker_test_movie(), 0.6, PersonWeights())
            is None
        )
    finally:
        ranker.clear_ranker_cache()


def test_movie_tensors_entity_types():
    from app.models import Movie
    from ml.train_two_tower import MAX_ENTITIES, movie_to_tensors

    movie = Movie(
        id=1001,
        title_ru="Тест",
        title_orig="Test",
        release_year=2020,
        runtime_minutes=120,
        overview="",
        genres=["Драма"],
        countries=[],
        directors=["Режиссер"],
        cinematographers=["Оператор"],
        cast_members=["Актер"],
        keywords=[],
        criteria_profile={},
        vibe_embedding=[0.0] * VIBE_DIM,
    )
    vibe, numeric, entities, entity_types = movie_to_tensors(movie)

    assert len(vibe) == VIBE_DIM
    assert len(numeric) == NUM_NUMERIC_FEATS
    assert len(entities) == MAX_ENTITIES == len(entity_types)
    # Жанр -> режиссер -> оператор -> актер
    assert entity_types[:4] == [1, 2, 3, 4]
    assert all(t == 0 for t in entity_types[4:])


def test_favorite_actor_bonus_and_tiebreak():
    from app.models import Movie
    from app.people import person_key
    from ml.features import PersonWeights
    from ml.models.two_tower import CRITERIA_ORDER
    from ml.recommender import _rank_key, _score_movie_for_user
    from ml.train_two_tower import rating_to_signal

    movie = Movie(
        id=999,
        title_ru="Тестовый фильм",
        title_orig="Test Movie",
        release_year=2000,
        overview="",
        genres=["Драма"],
        countries=[],
        directors=[],
        cinematographers=[],
        cast_members=["Тим Роббинс"],
        keywords=[],
        criteria_profile={},
    )

    empty = PersonWeights()
    base = _score_movie_for_user(movie, None, None, empty, use_ranker=False)
    fav = _score_movie_for_user(
        movie,
        None,
        None,
        empty,
        favorite_actors={"тим роббинс"},
        use_ranker=False,
    )
    # Тот же человек в другом написании — тоже любимый
    fav_canonical = _score_movie_for_user(
        movie,
        None,
        None,
        empty,
        favorite_actors={person_key("Роббинс, Тим")},
        use_ranker=False,
    )
    assert base[5] == 0
    assert fav[5] == 1
    assert fav_canonical[5] == 1
    assert fav[0] > base[0]
    assert any("Любимый актёр" in reason for reason in fav[3])

    # При равном отображаемом проценте фильм с любимым актером должен идти выше
    class _Rec:
        def __init__(self, score: float, hits: int) -> None:
            self.match_score = score
            self.favorite_actor_hits = hits

    ordered = sorted([_Rec(0.724, 0), _Rec(0.721, 2)], key=_rank_key, reverse=True)
    assert ordered[0].favorite_actor_hits == 2

    # Тег actor:<Имя> попадает в критерии нейросети через «Актерскую игру»
    rating = type(
        "R",
        (),
        {
            "score": 8.0,
            "quick_verdict": "like",
            "liked_criteria": ["actor:Тим Роббинс"],
            "disliked_criteria": [],
        },
    )()
    _, crit_vec = rating_to_signal(rating)
    assert crit_vec[CRITERIA_ORDER.index("acting")] == 1.0
    assert crit_vec[CRITERIA_ORDER.index("characters")] == 1.0


def test_actor_name_matching_handles_transliteration():
    from app.actor_photos import _name_matches

    # Википедия пишет «Фримен», в базе фильмов — «Фриман»
    assert _name_matches("Фримен, Морган", "Морган Фриман")
    assert _name_matches("Роббинс, Тим", "Тим Роббинс")
    assert _name_matches("Ди Каприо, Леонардо", "Леонардо ДиКаприо")
    # Чужой человек не должен пройти проверку
    assert not _name_matches("Берк, Билли (актёр)", "Морган Фриман")
    assert not _name_matches("Тим Бертон", "Тим Роббинс")


def test_person_key_canonicalization():
    from app.people import display_person_name, person_key

    # Порядок слов, запятая, скобки и слитное написание не создают нового человека
    assert person_key("Фриман, Морган") == person_key("Морган Фриман")
    assert person_key("Роббинс, Тим") == person_key("Тим Роббинс")
    assert person_key("ДиКаприо, Леонардо") == person_key("Леонардо Ди Каприо")
    assert person_key("Тим Роббинс (актёр)") == person_key("Тим Роббинс")
    assert person_key("Тим Роббинс") != person_key("Тим Бертон")

    assert display_person_name("Фриман, Морган") == "Морган Фриман"
    assert display_person_name("Тим Роббинс (актёр)") == "Тим Роббинс"


def test_entity_hashing_is_canonical_for_people():
    from app.people import person_key
    from ml.models.two_tower import ENTITY_BUCKETS, hash_entity

    # Один и тот же человек при разном написании -> один бакет
    assert hash_entity("actor", "Фриман, Морган") == hash_entity("actor", "Морган Фриман")
    assert hash_entity("director", "Роббинс, Тим") == hash_entity("director", "Тим Роббинс")
    # Разные люди не обязаны различаться на 100% (хэш), но ключи у них разные
    assert person_key("Тим Роббинс") != person_key("Тим Бертон")
    assert 1 <= hash_entity("genre", "Драма") < ENTITY_BUCKETS


def test_user_vector_cache_signature_changes_on_edit():
    from ml.recommender import _ratings_signature

    class _Rating:
        status = "watched"
        movie_id = 1
        id = 1
        updated_at = None
        score = 5.0
        quick_verdict = None
        liked_criteria: list[str] = []
        disliked_criteria: list[str] = []

    rating = _Rating()
    before = _ratings_signature([rating])
    rating.score = 9.0
    after = _ratings_signature([rating])
    assert before != after

    # Смена статуса на «Буду смотреть» тоже должна инвалидировать вектор вкуса
    rating.status = "watchlist"
    assert _ratings_signature([rating]) != after


def test_watchlist_is_weak_positive_and_not_watched_is_ignored():
    from app.models import Movie
    from app.people import person_key
    from ml.features import (
        WATCHLIST_SIGNAL,
        compute_person_weights,
        preference_signal,
    )

    class _Rating:
        def __init__(
            self,
            movie_id: int,
            status: str,
            score: float | None = None,
        ) -> None:
            self.movie_id = movie_id
            self.status = status
            self.score = score
            self.quick_verdict = None
            self.liked_criteria: list[str] = []
            self.disliked_criteria: list[str] = []

    def _movie(movie_id: int, genre: str, director: str) -> Movie:
        return Movie(
            id=movie_id,
            title_ru=f"Фильм {movie_id}",
            title_orig=f"Movie {movie_id}",
            release_year=2000,
            overview="",
            genres=[genre],
            countries=[],
            directors=[director],
            cinematographers=[],
            cast_members=[],
            keywords=[],
            criteria_profile={},
        )

    watchlist = _Rating(1, "watchlist")
    not_watched = _Rating(2, "not_watched")
    watched = _Rating(3, "watched", score=9.0)

    assert preference_signal(watchlist) == WATCHLIST_SIGNAL
    assert preference_signal(not_watched) == 0.0
    assert preference_signal(watched) > 0.5

    movies = {
        1: _movie(1, "Драма", "Режиссер А"),
        2: _movie(2, "Ужасы", "Режиссер Б"),
    }
    weights = compute_person_weights([watchlist, not_watched], movies)

    # «Буду смотреть» даёт слабый плюс жанру и режиссёру
    assert 0.0 < weights.genres.get("Драма", 0.0) <= WATCHLIST_SIGNAL + 1e-9
    assert weights.directors.get(person_key("Режиссер А"), 0.0) > 0.0
    # «Не смотрел» не влияет ни на что
    assert "Ужасы" not in weights.genres
    assert person_key("Режиссер Б") not in weights.directors


def test_vibe_encoder_outputs_normalized_vectors():
    from ml.vibe_encoder import VIBE_DIM, encode_vibe_query, encode_vibe_text

    query = encode_vibe_query("мрачный осенний детектив")
    passage = encode_vibe_text("мрачный осенний детектив")
    assert len(query) == len(passage) == VIBE_DIM
    assert abs(sum(v * v for v in query) ** 0.5 - 1.0) < 1e-4
    assert abs(sum(v * v for v in passage) ** 0.5 - 1.0) < 1e-4
    assert encode_vibe_query("") == [0.0] * VIBE_DIM


@pytest.mark.asyncio(loop_scope="session")
async def test_ann_candidate_retrieval_and_filters():
    import numpy as np
    from sqlalchemy import select

    from app.database import AsyncSessionLocal
    from app.models import Movie
    from ml.recommender import _retrieve_candidate_movies

    async with AsyncSessionLocal() as db:
        movie = (
            await db.execute(
                select(Movie).where(Movie.item_embedding.is_not(None)).limit(1)
            )
        ).scalar_one()
        vector = np.asarray(movie.item_embedding, dtype=np.float32)

        candidates = await _retrieve_candidate_movies(
            db, user_vecs=[vector], vibe_vecs=[], limit=10
        )
        assert movie.id in {m.id for m in candidates}

        # Исключённый фильм не должен попасть в кандидаты
        excluded = await _retrieve_candidate_movies(
            db, user_vecs=[vector], vibe_vecs=[], limit=10, exclude_ids={movie.id}
        )
        assert movie.id not in {m.id for m in excluded}

        # Фильтры года применяются и в SQL-выборке, и в итоговом пуле
        year = movie.release_year
        same_year = await _retrieve_candidate_movies(
            db,
            user_vecs=[vector],
            vibe_vecs=[],
            limit=10,
            year_from=year,
            year_to=year,
        )
        assert same_year
        assert all(m.release_year == year for m in same_year)

        # Жанр сравнивается без учёта регистра и внутри JSONB-массива
        if movie.genres:
            genre = movie.genres[0]
            same_genre = await _retrieve_candidate_movies(
                db, user_vecs=[vector], vibe_vecs=[], limit=5, genre=genre.lower()
            )
            assert same_genre
            assert all(
                genre.lower() in [g.lower() for g in (m.genres or [])]
                for m in same_genre
            )


@pytest.mark.asyncio(loop_scope="session")
async def test_people_registry_sync():
    from sqlalchemy import delete, select

    from app.database import AsyncSessionLocal
    from app.models import Person
    from app.people import person_key, sync_people_from_pairs

    variants = ["Канонов, Иван", "Иван Канонов"]
    key = person_key(variants[0])
    async with AsyncSessionLocal() as db:
        await db.execute(delete(Person).where(Person.key == key))
        await db.commit()

        stats = await sync_people_from_pairs(
            db,
            [("actor", name) for name in variants],
            imdb_links={"Иван Канонов": "nm7777777"},
        )
        await db.commit()

        person = (await db.execute(select(Person).where(Person.key == key))).scalar_one()
        assert stats["created"] == 1
        assert person.display_name == "Иван Канонов"
        assert set(person.aliases) == set(variants)
        assert person.imdb_nconst == "nm7777777"

        await db.delete(person)
        await db.commit()


@pytest.mark.asyncio(loop_scope="session")
async def test_full_user_flow_vibe_and_team():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        tok1, uid1 = await _register(client, "test_alex_1", "alex1@test.local", "Алексей")
        tok2, uid2 = await _register(client, "test_maria_2", "maria2@test.local", "Мария")

        h1 = {"Authorization": f"Bearer {tok1}"}
        h2 = {"Authorization": f"Bearer {tok2}"}
        # Умный подбор — премиум-функция, для теста открываем подписку.
        await _activate_subscription(client, h1)

        # 1. Получаем колоду
        deck_res = await client.get("/api/movies/deck?limit=15", headers=h1)
        assert deck_res.status_code == 200
        deck = deck_res.json()
        assert len(deck) >= 10
        first_movie = deck[0]
        second_movie = deck[1]
        assert first_movie["poster_url"] and "st.kp.yandex.net" in first_movie["poster_url"]

        # 2. Проверяем порог шторки критериев: 4..7 не спрашивает, 8 -> positive, 3 -> negative
        for neutral_score in (4.0, 7.0):
            rn = await client.post(
                f"/api/movies/{first_movie['id']}/rate",
                headers=h1,
                json={"status": "watched", "score": neutral_score},
            )
            assert rn.status_code == 200
            assert rn.json()["ask_criteria_feedback"] is None

        rn_neg = await client.post(
            f"/api/movies/{first_movie['id']}/rate",
            headers=h1,
            json={"status": "watched", "score": 3.0},
        )
        assert rn_neg.status_code == 200
        assert rn_neg.json()["ask_criteria_feedback"] == "negative"

        # Ставим 8/10 -> ожидаем ask_criteria_feedback == "positive"
        r1 = await client.post(
            f"/api/movies/{first_movie['id']}/rate",
            headers=h1,
            json={"status": "watched", "score": 8.0},
        )
        assert r1.status_code == 200
        assert r1.json()["ask_criteria_feedback"] == "positive"

        # Доотправляем расширенные критерии + актёра в actor:<Name>
        r1_crit = await client.post(
            f"/api/movies/{first_movie['id']}/rate",
            headers=h1,
            json={
                "status": "watched",
                "score": 8.0,
                "liked_criteria": ["cinematography", "setting", "plot_twist", "atmosphere", "dialogues", "actor:Евгений Ткачук"],
            },
        )
        assert r1_crit.status_code == 200
        assert r1_crit.json()["ask_criteria_feedback"] is None
        assert "plot_twist" in r1_crit.json()["rating"]["liked_criteria"]
        assert "actor:Евгений Ткачук" in r1_crit.json()["rating"]["liked_criteria"]

        # Изменяем оценку (10.0 -> 6.0 с новыми критериями)
        r1_edit = await client.post(
            f"/api/movies/{first_movie['id']}/rate",
            headers=h1,
            json={
                "status": "watched",
                "score": 6.0,
                "liked_criteria": ["atmosphere"],
                "disliked_criteria": ["pacing"],
            },
        )
        assert r1_edit.status_code == 200
        assert r1_edit.json()["rating"]["score"] == 6.0
        assert r1_edit.json()["rating"]["disliked_criteria"] == ["pacing"]

        # 3. Ставим 2/10 -> ожидаем ask_criteria_feedback == "negative"
        r2 = await client.post(
            f"/api/movies/{second_movie['id']}/rate",
            headers=h1,
            json={"status": "watched", "score": 2.0},
        )
        assert r2.status_code == 200
        assert r2.json()["ask_criteria_feedback"] == "negative"

        # 4. Вайб-подбор "осенний мрачный детектив"
        rec_res = await client.get(
            "/api/recommendations/personal",
            params={"q": "осенний мрачный детектив", "limit": 10},
            headers=h1,
        )
        assert rec_res.status_code == 200
        recs = rec_res.json()
        assert len(recs) > 0
        rec_ids = {item["movie"]["id"] for item in recs}
        assert first_movie["id"] not in rec_ids
        assert second_movie["id"] not in rec_ids

        # Фильтры по году соблюдаются и после ANN-отбора кандидатов
        filtered_res = await client.get(
            "/api/recommendations/personal",
            params={"year_from": 2000, "year_to": 2020, "limit": 8},
            headers=h1,
        )
        assert filtered_res.status_code == 200
        assert all(
            2000 <= item["movie"]["release_year"] <= 2020
            for item in filtered_res.json()
        )

        # 5. Тима: создание, вход второго участника, генерация и мэтч
        t_create = await client.post(
            "/api/teams",
            headers=h1,
            json={"name": "Пятничный просмотр", "vibe_prompt": "осенний триллер", "allow_rewatch": False},
        )
        assert t_create.status_code == 201
        code = t_create.json()["code"]

        t_join = await client.post(f"/api/teams/{code}/join", headers=h2)
        assert t_join.status_code == 200
        assert len(t_join.json()["members"]) == 2

        t_gen = await client.post(
            f"/api/teams/{code}/generate",
            headers=h1,
            json={"vibe_prompt": "осенний мрачный детектив", "allow_rewatch": False, "limit": 8},
        )
        assert t_gen.status_code == 200
        cands = t_gen.json()["candidates"]
        assert len(cands) >= 3
        chosen_id = cands[0]["movie"]["id"]
        assert chosen_id not in {first_movie["id"], second_movie["id"]}

        v1 = await client.post(
            f"/api/teams/{code}/vote",
            headers=h1,
            json={"movie_id": chosen_id, "vote": "like"},
        )
        assert v1.status_code == 200
        assert v1.json()["status"] == "voting"

        v2 = await client.post(
            f"/api/teams/{code}/vote",
            headers=h2,
            json={"movie_id": chosen_id, "vote": "like"},
        )
        assert v2.status_code == 200
        assert v2.json()["status"] == "matched"
        assert v2.json()["matched_movie"]["id"] == chosen_id

        # 6. Проверяем taste-profile и collection
        prof = await client.get("/api/recommendations/taste-profile", headers=h1)
        assert prof.status_code == 200
        assert prof.json()["total_watched"] >= 2

        col = await client.get("/api/movies/collection?status=watched", headers=h1)
        assert col.status_code == 200
        assert len(col.json()) >= 2

        # 7. Удаляем оценку у second_movie и проверяем что она удалена
        del_res = await client.delete(f"/api/movies/{second_movie['id']}/rate", headers=h1)
        assert del_res.status_code == 200
        assert del_res.json()["status"] == "deleted"


@pytest.mark.asyncio(loop_scope="session")
async def test_large_db_fuzzy_search_and_new_year_vibe():
    from sqlalchemy import func, select
    from app.database import AsyncSessionLocal
    from app.models import Movie

    async with AsyncSessionLocal() as db:
        count_res = await db.execute(select(func.count()).select_from(Movie))
        total_movies = count_res.scalar_one()
        assert total_movies >= 5000, f"Ожидалось >= 5000 фильмов, получено {total_movies}"

        series_res = await db.execute(
            select(func.count()).select_from(Movie).where(Movie.title_ru.ilike("%сериал%"))
        )
        assert series_res.scalar_one() == 0, "В таблице movies не должно быть сериалов"

        mystic_res = await db.execute(select(Movie).where(Movie.imdb_id == "tt0327056"))
        mystic = mystic_res.scalar_one()
        assert mystic.kp_id == 3730

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        tok, _ = await _register(client, "test_search_user", "search@test.local", "Искатель")
        headers = {"Authorization": f"Bearer {tok}"}
        # Вайб-подбор требует активной подписки.
        await _activate_subscription(client, headers)

        # Нечеткий поиск с перестановкой слов и е вместо ё
        f_res = await client.get(
            "/api/movies/deck",
            params={"search": "как леха чеснок вез витьку штыря", "limit": 10},
            headers=headers,
        )
        assert f_res.status_code == 200
        titles = [m["title_ru"] for m in f_res.json()]
        assert any("Витька Чеснок" in t for t in titles), f"Не найден Витька Чеснок: {titles}"

        # Поиск по вайбу "новогодний" не должен выдавать Дюну или Прибытие
        ny_res = await client.get(
            "/api/recommendations/personal",
            params={"q": "новогодний", "limit": 10},
            headers=headers,
        )
        assert ny_res.status_code == 200
        ny_titles = [item["movie"]["title_ru"] for item in ny_res.json()[:5]]
        assert not any(t in ("Дюна", "Дюна: Часть вторая", "Прибытие", "Одержимость") for t in ny_titles), (
            f"Нерелевантные фильмы в новогоднем поиске: {ny_titles}"
        )
        assert any(
            any(
                k in t.lower()
                for k in (
                    "один дома",
                    "ирония судьбы",
                    "клаус",
                    "чародеи",
                    "гринч",
                    "реальная любовь",
                    "новогод",
                    "елки",
                    "ёлки",
                    "рождеств",
                    "снежн",
                    "морозко",
                )
            )
            for t in ny_titles
        ), f"В топ-5 не найдены новогодние фильмы: {ny_titles}"


def test_movielens_title_key_and_signal():
    from ml.movielens import movielens_signal, title_key

    assert title_key("Matrix, The (1999)") == ("matrix", 1999)
    assert title_key("Toy Story (1995)") == ("toy story", 1995)
    assert title_key("Star Wars: Episode IV - A New Hope (1977)") == (
        "star wars episode iv new hope",
        1977,
    )
    assert title_key("Amelie", 2001) == ("amelie", 2001)

    assert movielens_signal(5.0) == 1.0
    assert movielens_signal(3.0) == 0.0
    assert movielens_signal(0.5) == -1.0


def test_movielens_pretrain_samples_skip_neutral_and_target_in_history():
    from app.models import Movie
    from ml.movielens import (
        MovieLensDataset,
        build_pretrain_samples,
        title_key,
    )

    def _movie(movie_id: int, title: str, year: int) -> Movie:
        return Movie(
            id=movie_id,
            title_ru=title,
            title_orig=title,
            release_year=year,
            overview="",
            genres=[],
            countries=[],
            directors=[],
            cinematographers=[],
            cast_members=[],
            keywords=[],
            criteria_profile={},
        )

    movies = [
        _movie(1, "Alpha", 2000),
        _movie(2, "Beta", 2001),
        _movie(3, "Gamma", 2002),
    ]
    dataset = MovieLensDataset(
        key_by_movie_id={
            10: title_key("Alpha (2000)"),
            11: title_key("Beta (2001)"),
            12: title_key("Gamma (2002)"),
        },
        ratings=[
            (1, 10, 5.0, 1),
            (1, 11, 1.0, 2),
            (1, 12, 3.0, 3),
        ],
    )

    samples, val_groups, stats = build_pretrain_samples(movies, dataset, max_history=4)
    assert val_groups == {}  # у пользователя всего 3 оценки — валидация не отделяется
    assert stats["matched_movies"] == 3
    assert stats["matched_ratings"] == 3
    assert stats["samples"] == 2  # нейтральная оценка 3.0 не становится целью
    assert stats["positives"] == 1
    assert stats["negatives"] == 1

    labels = sorted(sample["label"] for sample in samples)
    assert labels == [0.0, 1.0]
    for sample in samples:
        history_ids = [movie.id for movie, _, _ in sample["hist"]]
        assert sample["target"].id not in history_ids
        assert len(sample["hist"]) == 2


def test_movielens_pretrain_uses_time_based_validation_split():
    from app.models import Movie
    from ml.movielens import (
        MovieLensDataset,
        build_pretrain_samples,
        title_key,
    )

    movies = []
    key_by_movie_id = {}
    for idx in range(1, 7):
        title = f"Film {idx}"
        movies.append(
            Movie(
                id=idx,
                title_ru=title,
                title_orig=title,
                release_year=2000 + idx,
                overview="",
                genres=[],
                countries=[],
                directors=[],
                cinematographers=[],
                cast_members=[],
                keywords=[],
                criteria_profile={},
            )
        )
        key_by_movie_id[idx] = title_key(f"{title} ({2000 + idx})")

    ratings = [
        (1, idx, 3.0 if idx == 3 else 5.0, idx)
        for idx in range(1, 7)
    ]
    dataset = MovieLensDataset(key_by_movie_id=key_by_movie_id, ratings=ratings)

    samples, val_groups, stats = build_pretrain_samples(movies, dataset, max_history=8)
    assert stats["val_users"] == 1
    assert stats["val_targets"] == 1
    assert len(samples) == 4  # нейтральная оценка (3.0) не становится целью

    history_pairs, targets = val_groups[1]
    assert [movie.id for movie, _ in targets] == [6]
    # История валидации не содержит отложенный фильм
    assert 6 not in [movie.id for movie, _, _ in history_pairs]


def test_personal_ranker_learns_user_specific_preference():
    from ml.personal import train_personal_ranker

    liked = [0.9, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.0, 0.0, 0.0, 0.0]
    disliked = [0.1, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.0, 0.0, 0.0, 0.0]
    features = [liked] * 4 + [disliked] * 3
    labels = [1.0] * 4 + [0.0] * 3

    model = train_personal_ranker(features, labels)
    assert model is not None
    assert model.n_pairs == 12
    assert model.n_positives == 4
    assert model.n_negatives == 3
    assert model.score(liked) > model.score(disliked)
    assert 0.0 < model.confidence <= 0.8


def test_personal_ranker_falls_back_without_negatives():
    from ml.personal import train_personal_ranker

    features = [[0.9] * 12 for _ in range(6)]
    assert train_personal_ranker(features, [1.0] * 6) is None


def test_personal_ranker_enables_when_it_beats_baseline():
    from ml.personal import train_personal_ranker

    liked = [0.5] * 12
    liked[5] = 1.0  # director_hit
    disliked = [0.5] * 12
    disliked[5] = 0.0
    features = [liked] * 4 + [disliked] * 3
    labels = [1.0] * 4 + [0.0] * 3
    baseline = [0.5] * 7  # общий скор не разделяет фильмы

    model = train_personal_ranker(
        features, labels, baseline_scores=baseline
    )
    assert model is not None
    assert model.enabled
    assert model.weight > 0.0
    assert model.loo_auc is not None and model.loo_auc > 0.9
    assert model.baseline_auc == 0.5


def test_personal_ranker_disabled_when_baseline_is_already_good():
    from ml.personal import train_personal_ranker

    liked = [0.5] * 12
    liked[5] = 1.0
    disliked = [0.5] * 12
    disliked[5] = 0.0
    features = [liked] * 4 + [disliked] * 3
    labels = [1.0] * 4 + [0.0] * 3
    baseline = list(labels)  # общий скор уже идеально ранжирует

    model = train_personal_ranker(
        features, labels, baseline_scores=baseline
    )
    assert model is not None
    assert not model.enabled
    assert model.weight == 0.0
    assert model.baseline_auc == 1.0


def test_personal_model_is_cached_and_retrained_on_edit():
    from datetime import datetime, timezone

    from app.models import Movie, UserRating
    from ml import recommender
    from ml.features import compute_person_weights

    recommender.clear_user_vector_cache()

    def _movie(movie_id: int, genre: str) -> Movie:
        return Movie(
            id=movie_id,
            title_ru=f"Фильм {movie_id}",
            title_orig=f"Movie {movie_id}",
            release_year=2000,
            overview="",
            genres=[genre],
            countries=[],
            directors=[],
            cinematographers=[],
            cast_members=[],
            keywords=[],
            criteria_profile={},
        )

    movies = {i: _movie(i, "Драма" if i <= 4 else "Ужасы") for i in range(1, 7)}
    now = datetime.now(timezone.utc)
    ratings = [
        UserRating(
            id=i,
            user_id=99,
            movie_id=i,
            status="watched",
            score=9.0 if i <= 4 else 2.0,
            quick_verdict="like" if i <= 4 else "dislike",
            liked_criteria=[],
            disliked_criteria=[],
            updated_at=now,
        )
        for i in range(1, 7)
    ]

    weights = compute_person_weights(ratings, movies)
    first, first_weight = recommender._personal_model_for_user(
        99, ratings, movies, None, weights, 3.5
    )
    assert first is not None
    # На таких простых данных общий скор уже хорошо разделяет жанры,
    # поэтому персональная модель может быть отключена гейтом. Кэш от этого
    # не зависит: модель всё равно обучается и переиспользуется.
    assert 0.0 <= first_weight <= 0.8

    second, _ = recommender._personal_model_for_user(
        99, ratings, movies, None, weights, 3.5
    )
    assert second is first  # повторный запрос берёт модель из кэша

    # Любая правка оценки меняет подпись и переобучает персональную модель.
    ratings[0].score = 1.0
    ratings[0].quick_verdict = "dislike"
    third, _ = recommender._personal_model_for_user(
        99, ratings, movies, None, weights, 3.5
    )
    assert third is not first


@pytest.mark.asyncio(loop_scope="session")
async def test_onboarding_calibration_flow():
    from uuid import uuid4

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        suffix = uuid4().hex[:8]
        token, _ = await _register(
            client,
            f"calib_{suffix}",
            f"calib_{suffix}@test.local",
            "Калибровка",
        )
        headers = {"Authorization": f"Bearer {token}"}

        status_res = await client.get(
            "/api/movies/calibration/status", headers=headers
        )
        assert status_res.status_code == 200, status_res.text
        assert status_res.json()["needs_calibration"] is True
        assert status_res.json()["rated_count"] == 0

        deck_res = await client.get(
            "/api/movies/calibration?limit=10", headers=headers
        )
        assert deck_res.status_code == 200, deck_res.text
        deck = deck_res.json()
        assert len(deck) >= 5
        assert len({m["id"] for m in deck}) == len(deck)
        # Колода должна быть разнообразной, а не пятнадцать триллеров подряд.
        genres = {g for movie in deck for g in movie["genres"]}
        assert len(genres) >= 3

        chosen = deck[:6]
        payload = []
        for i, movie in enumerate(chosen):
            if i < 3:
                payload.append(
                    {
                        "movie_id": movie["id"],
                        "status": "watched",
                        "quick_verdict": "like",
                    }
                )
            elif i < 5:
                payload.append(
                    {
                        "movie_id": movie["id"],
                        "status": "watched",
                        "quick_verdict": "dislike",
                    }
                )
            else:
                payload.append(
                    {"movie_id": movie["id"], "status": "not_watched"}
                )
        # Несуществующий фильм пропускается, а не ломает всю пачку.
        payload.append({"movie_id": 999_999_999, "status": "not_watched"})

        submit_res = await client.post(
            "/api/movies/calibration", headers=headers, json={"ratings": payload}
        )
        assert submit_res.status_code == 200, submit_res.text
        result = submit_res.json()
        assert result["saved"] == 6
        assert result["skipped"] == 1

        after = await client.get(
            "/api/movies/calibration/status", headers=headers
        )
        assert after.json()["rated_count"] == 5
        assert after.json()["needs_calibration"] is False

        # Повторная колода уже не содержит оценённые фильмы.
        deck2 = await client.get(
            "/api/movies/calibration?limit=10", headers=headers
        )
        ids2 = {m["id"] for m in deck2.json()}
        assert ids2.isdisjoint({m["id"] for m in chosen})


@pytest.mark.asyncio(loop_scope="session")
async def test_team_guest_invite_flow():
    from uuid import uuid4

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        suffix = uuid4().hex[:8]
        host_token, _ = await _register(
            client,
            f"host_{suffix}",
            f"host_{suffix}@test.local",
            "Хост",
        )
        host_headers = {"Authorization": f"Bearer {host_token}"}

        created = await client.post(
            "/api/teams",
            headers=host_headers,
            json={
                "name": "Киновечер",
                "vibe_prompt": "осенний триллер",
                "allow_rewatch": False,
            },
        )
        assert created.status_code == 201, created.text
        code = created.json()["code"]

        # Публичный preview доступен без авторизации.
        preview = await client.get(f"/api/teams/{code}/preview")
        assert preview.status_code == 200, preview.text
        preview_data = preview.json()
        assert preview_data["code"] == code
        assert preview_data["name"] == "Киновечер"
        assert preview_data["member_count"] == 1
        assert preview_data["host_display_name"] == "Хост"

        # Гостевой вход без регистрации.
        guest_res = await client.post(
            f"/api/teams/{code}/join-guest",
            json={"display_name": "Гость Аня"},
        )
        assert guest_res.status_code == 201, guest_res.text
        guest_payload = guest_res.json()
        guest = guest_payload["user"]
        guest_token = guest_payload["access_token"]
        guest_headers = {"Authorization": f"Bearer {guest_token}"}

        assert guest["display_name"] == "Гость Аня"
        assert guest["username"].startswith("guest_")
        assert any(
            m["user_id"] == guest["id"] for m in guest_payload["team"]["members"]
        )
        assert len(guest_payload["team"]["members"]) == 2

        # Токен гостя — обычный токен: работает /me, комната и голоса.
        me = await client.get("/api/auth/me", headers=guest_headers)
        assert me.status_code == 200, me.text
        assert me.json()["id"] == guest["id"]

        generated = await client.post(
            f"/api/teams/{code}/generate",
            headers=guest_headers,
            json={"vibe_prompt": "", "allow_rewatch": False, "limit": 5},
        )
        assert generated.status_code == 200, generated.text
        state = generated.json()
        assert len(state["candidates"]) >= 3

        movie_id = state["candidates"][0]["movie"]["id"]
        voted = await client.post(
            f"/api/teams/{code}/vote",
            headers=guest_headers,
            json={"movie_id": movie_id, "vote": "like"},
        )
        assert voted.status_code == 200, voted.text
        candidate = next(
            c for c in voted.json()["candidates"] if c["movie"]["id"] == movie_id
        )
        assert guest["id"] in candidate["liked_by_user_ids"]

        missing = await client.post(
            "/api/teams/ZZZZZZ/join-guest",
            json={"display_name": "Никто"},
        )
        assert missing.status_code == 404


@pytest.mark.asyncio(loop_scope="session")
async def test_pair_mode_flow():
    from uuid import uuid4

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        suffix = uuid4().hex[:8]
        t1, _ = await _register(
            client, f"pair_a_{suffix}", f"pair_a_{suffix}@test.local", "Аня"
        )
        t2, _ = await _register(
            client, f"pair_b_{suffix}", f"pair_b_{suffix}@test.local", "Борис"
        )
        t3, _ = await _register(
            client, f"pair_c_{suffix}", f"pair_c_{suffix}@test.local", "Вера"
        )
        h1 = {"Authorization": f"Bearer {t1}"}
        h2 = {"Authorization": f"Bearer {t2}"}
        h3 = {"Authorization": f"Bearer {t3}"}

        # 1. Создание пары: создатель сразу внутри, ждём второго.
        created = await client.post(
            "/api/pairs",
            headers=h1,
            json={"name": "Наши вечера", "vibe_prompt": "уютное кино", "allow_rewatch": False},
        )
        assert created.status_code == 201, created.text
        state = created.json()
        code = state["code"]
        assert len(code) == 8
        assert state["status"] == "waiting"
        assert len(state["members"]) == 1
        assert state["members"][0]["display_name"] == "Аня"
        assert state["candidates"] == []

        # 2. Личная пара видна через /me; публичный preview работает без токена.
        mine = await client.get("/api/pairs/me", headers=h1)
        assert mine.status_code == 200, mine.text
        assert mine.json()["code"] == code

        preview = await client.get(f"/api/pairs/{code}/preview")
        assert preview.status_code == 200, preview.text
        assert preview.json()["name"] == "Наши вечера"
        assert preview.json()["member_count"] == 1
        assert preview.json()["creator_display_name"] == "Аня"

        # 3. Посторонний не видит состояние пары.
        forbidden = await client.get(f"/api/pairs/{code}", headers=h3)
        assert forbidden.status_code == 403

        # 4. Пока партнёра нет, генерировать колоду нельзя.
        too_early = await client.post(
            f"/api/pairs/{code}/generate",
            headers=h1,
            json={"vibe_prompt": "", "allow_rewatch": False, "limit": 8},
        )
        assert too_early.status_code == 409

        # 5. Второй участник входит, пара становится активной.
        joined = await client.post(f"/api/pairs/{code}/join", headers=h2)
        assert joined.status_code == 200, joined.text
        assert joined.json()["status"] == "active"
        assert len(joined.json()["members"]) == 2

        mine2 = await client.get("/api/pairs/me", headers=h2)
        assert mine2.status_code == 200
        assert mine2.json()["code"] == code

        # 6. Третьего не пускаем, повторное создание — тоже конфликт.
        third = await client.post(f"/api/pairs/{code}/join", headers=h3)
        assert third.status_code == 409
        duplicate = await client.post(
            "/api/pairs",
            headers=h1,
            json={"name": "Ещё одна", "vibe_prompt": "", "allow_rewatch": False},
        )
        assert duplicate.status_code == 409

        # 7. Генерация колоды для двух вкусов.
        generated = await client.post(
            f"/api/pairs/{code}/generate",
            headers=h1,
            json={"vibe_prompt": "осенний детектив", "allow_rewatch": False, "limit": 8},
        )
        assert generated.status_code == 200, generated.text
        candidates = generated.json()["candidates"]
        assert len(candidates) >= 1
        movie_id = candidates[0]["movie"]["id"]

        # 8. Лайк одного — ещё не мэтч, лайк обоих — мэтч.
        v1 = await client.post(
            f"/api/pairs/{code}/vote",
            headers=h1,
            json={"movie_id": movie_id, "vote": "like"},
        )
        assert v1.status_code == 200, v1.text
        assert v1.json()["status"] == "active"
        v2 = await client.post(
            f"/api/pairs/{code}/vote",
            headers=h2,
            json={"movie_id": movie_id, "vote": "like"},
        )
        assert v2.status_code == 200, v2.text
        assert v2.json()["status"] == "matched"
        assert v2.json()["matched_movie"]["id"] == movie_id

        # 9. Выход второго возвращает пару в ожидание и чистит колоду.
        left = await client.post(f"/api/pairs/{code}/leave", headers=h2)
        assert left.status_code == 200, left.text
        assert left.json() == {"status": "left", "dissolved": False}

        after_leave = await client.get("/api/pairs/me", headers=h2)
        assert after_leave.status_code == 200
        assert after_leave.json() is None

        remaining = await client.get(f"/api/pairs/{code}", headers=h1)
        assert remaining.status_code == 200, remaining.text
        assert remaining.json()["status"] == "waiting"
        assert len(remaining.json()["members"]) == 1
        assert remaining.json()["candidates"] == []
        assert remaining.json()["matched_movie"] is None

        # 10. Последний участник распускает пару полностью.
        dissolved = await client.post(f"/api/pairs/{code}/leave", headers=h1)
        assert dissolved.status_code == 200
        assert dissolved.json() == {"status": "left", "dissolved": True}
        gone = await client.get(f"/api/pairs/{code}", headers=h1)
        assert gone.status_code == 404


@pytest.mark.asyncio(loop_scope="session")
async def test_history_import_flow():
    import csv
    import io
    from uuid import uuid4

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        suffix = uuid4().hex[:8]
        token, _ = await _register(
            client,
            f"import_{suffix}",
            f"import_{suffix}@test.local",
            "Импортёр",
        )
        headers = {"Authorization": f"Bearer {token}"}

        deck = await client.get("/api/movies/deck?limit=5", headers=headers)
        assert deck.status_code == 200, deck.text
        movies = deck.json()
        assert len(movies) >= 2
        first = movies[0]
        second = movies[1]
        assert first["imdb_id"] and second["id"] != first["id"]

        buffer = io.StringIO()
        writer = csv.writer(buffer)
        writer.writerow(["title", "year", "status", "score", "verdict"])
        writer.writerow([first["title_ru"], first["release_year"], "watched", "9", "like"])
        writer.writerow([second["title_ru"], second["release_year"], "watchlist", "", ""])
        writer.writerow(["Совершенно неизвестный фильм", 1999, "watched", "7", ""])
        # Повтор фильма в файле не должен создать вторую оценку.
        writer.writerow([first["title_ru"], first["release_year"], "watched", "8", "like"])
        content = buffer.getvalue()

        # 1. Предпросмотр ничего не пишет.
        preview = await client.post(
            "/api/import/history",
            headers=headers,
            json={"content": content, "dry_run": True},
        )
        assert preview.status_code == 200, preview.text
        preview_data = preview.json()
        assert preview_data["dry_run"] is True
        assert preview_data["total"] == 4
        assert preview_data["imported"] == 2
        assert preview_data["updated"] == 0
        assert preview_data["skipped"] == 1
        assert preview_data["not_found_count"] == 1
        assert preview_data["not_found"][0]["title"] == "Совершенно неизвестный фильм"

        collection = await client.get("/api/movies/collection", headers=headers)
        assert collection.status_code == 200
        assert collection.json() == []

        # 2. Реальный импорт создаёт оценки с правильными полями.
        applied = await client.post(
            "/api/import/history",
            headers=headers,
            json={"content": content, "dry_run": False},
        )
        assert applied.status_code == 200, applied.text
        applied_data = applied.json()
        assert applied_data["imported"] == 2
        assert applied_data["skipped"] == 1

        collection = await client.get("/api/movies/collection", headers=headers)
        assert collection.status_code == 200
        by_id = {item["movie"]["id"]: item for item in collection.json()}
        assert len(by_id) == 2
        assert by_id[first["id"]]["rating"]["score"] == 9
        assert by_id[first["id"]]["rating"]["quick_verdict"] == "like"
        assert by_id[second["id"]]["rating"]["status"] == "watchlist"
        assert by_id[second["id"]]["rating"]["score"] is None

        # 3. Формат IMDb (`Const`, `Your Rating`) обновляет существующую оценку.
        imdb_buffer = io.StringIO()
        imdb_writer = csv.writer(imdb_buffer)
        imdb_writer.writerow(["Const", "Title", "Year", "Your Rating"])
        imdb_writer.writerow(
            [first["imdb_id"], first["title_orig"], first["release_year"], "3"]
        )
        reimport = await client.post(
            "/api/import/history",
            headers=headers,
            json={"content": imdb_buffer.getvalue(), "dry_run": False},
        )
        assert reimport.status_code == 200, reimport.text
        reimport_data = reimport.json()
        assert reimport_data["imported"] == 0
        assert reimport_data["updated"] == 1

        collection = await client.get("/api/movies/collection", headers=headers)
        by_id = {item["movie"]["id"]: item for item in collection.json()}
        assert by_id[first["id"]]["rating"]["score"] == 3
        assert by_id[first["id"]]["rating"]["quick_verdict"] == "dislike"

        # 4. Файл без колонок названия/id отклоняется с понятной ошибкой.
        bad = await client.post(
            "/api/import/history",
            headers=headers,
            json={"content": "foo,bar\n1,2\n", "dry_run": True},
        )
        assert bad.status_code == 400

        # 5. Без авторизации импорт недоступен.
        unauth = await client.post(
            "/api/import/history",
            json={"content": "title\nМатрица\n", "dry_run": True},
        )
        assert unauth.status_code in (401, 403)


@pytest.mark.asyncio(loop_scope="session")
async def test_subscription_code_activation_flow():
    from datetime import datetime, timezone
    from uuid import uuid4

    from sqlalchemy import select

    from app.database import AsyncSessionLocal
    from app.models import SubscriptionCode
    from app.subscriptions import (
        SUBSCRIPTION_PLANS,
        hash_code,
        mask_code,
        plan_seconds,
    )

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        suffix = uuid4().hex[:8]
        token, _ = await _register(
            client,
            f"sub_{suffix}",
            f"sub_{suffix}@test.local",
            "Подписчик",
        )
        headers = {"Authorization": f"Bearer {token}"}

        status_res = await client.get("/api/subscriptions/status", headers=headers)
        assert status_res.status_code == 200, status_res.text
        status_data = status_res.json()
        assert status_data["active"] is False
        assert status_data["remaining_seconds"] == 0
        assert {p["key"] for p in status_data["plans"]} == set(SUBSCRIPTION_PLANS)

        empty_history = await client.get(
            "/api/subscriptions/history", headers=headers
        )
        assert empty_history.status_code == 200
        assert empty_history.json() == []

        hour_code = f"UJ-TEST-{suffix[:4].upper()}-HOUR"
        day_code = f"UJ-TEST-{suffix[:4].upper()}-DAY1"
        async with AsyncSessionLocal() as db:
            db.add(
                SubscriptionCode(
                    code=hash_code(hour_code),
                    code_masked=mask_code(hour_code),
                    plan="hour",
                    duration_seconds=plan_seconds("hour"),
                    batch=f"test-{suffix}",
                )
            )
            db.add(
                SubscriptionCode(
                    code=hash_code(day_code),
                    code_masked=mask_code(day_code),
                    plan="day",
                    duration_seconds=plan_seconds("day"),
                    batch=f"test-{suffix}",
                )
            )
            await db.commit()

            # В БД нет plaintext: только HMAC-хеш и маска.
            stored = (
                await db.execute(
                    select(SubscriptionCode).where(
                        SubscriptionCode.code == hash_code(hour_code)
                    )
                )
            ).scalar_one()
            assert stored.code != hour_code
            assert len(stored.code) == 64
            assert stored.code_masked == mask_code(hour_code)

        # Код можно ввести строчными буквами и без дефисов.
        raw_input = hour_code.replace("-", "").lower()
        activated = await client.post(
            "/api/subscriptions/activate",
            headers=headers,
            json={"code": raw_input},
        )
        assert activated.status_code == 200, activated.text
        activated_data = activated.json()
        assert activated_data["active"] is True
        assert activated_data["activated_plan"] == "hour"
        first_until = datetime.fromisoformat(activated_data["subscription_until"])
        now = datetime.now(timezone.utc)
        assert 3500 <= (first_until - now).total_seconds() <= 3700

        # Повторная активация того же кода запрещена.
        reused = await client.post(
            "/api/subscriptions/activate",
            headers=headers,
            json={"code": hour_code},
        )
        assert reused.status_code == 409

        # Второй код продлевает подписку от конца текущей, а не от now.
        extended = await client.post(
            "/api/subscriptions/activate",
            headers=headers,
            json={"code": day_code},
        )
        assert extended.status_code == 200, extended.text
        second_until = datetime.fromisoformat(extended.json()["subscription_until"])
        assert abs((second_until - first_until).total_seconds() - 86400) < 5

        # Неизвестный код.
        missing = await client.post(
            "/api/subscriptions/activate",
            headers=headers,
            json={"code": "UJ-NOPE-NOPE-NOPE"},
        )
        assert missing.status_code == 404

        # /me отдаёт актуальный статус подписки.
        me = await client.get("/api/auth/me", headers=headers)
        assert me.status_code == 200, me.text
        assert me.json()["subscription_active"] is True
        assert me.json()["subscription_until"] is not None

        # История: два события, новые сверху, с корректными снимками.
        history_res = await client.get(
            "/api/subscriptions/history", headers=headers
        )
        assert history_res.status_code == 200, history_res.text
        history = history_res.json()
        assert len(history) == 2
        assert history[0]["plan"] == "day"
        assert history[0]["kind"] == "extension"
        assert history[0]["code"] == mask_code(day_code)
        assert history[0]["duration_seconds"] == 86400
        assert history[0]["previous_until"] is not None
        assert history[1]["plan"] == "hour"
        assert history[1]["kind"] == "activation"
        assert history[1]["code"] == mask_code(hour_code)
        assert history[1]["previous_until"] is None
        assert history[1]["new_until"] == activated_data["subscription_until"]


@pytest.mark.asyncio(loop_scope="session")
async def test_premium_recommendations_require_subscription():
    from uuid import uuid4

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        suffix = uuid4().hex[:8]
        token, _ = await _register(
            client,
            f"premium_{suffix}",
            f"premium_{suffix}@test.local",
            "Премиум",
        )
        headers = {"Authorization": f"Bearer {token}"}

        # Без подписки умный подбор и дообучение закрыты.
        denied = await client.get(
            "/api/recommendations/personal",
            params={"limit": 5},
            headers=headers,
        )
        assert denied.status_code == 403
        assert denied.headers.get("x-subscription-required") == "1"

        retrain = await client.post(
            "/api/recommendations/retrain", headers=headers
        )
        assert retrain.status_code == 403

        # Профиль вкуса и колода остаются бесплатными.
        profile = await client.get(
            "/api/recommendations/taste-profile", headers=headers
        )
        assert profile.status_code == 200
        deck = await client.get("/api/movies/deck?limit=5", headers=headers)
        assert deck.status_code == 200

        # После активации кода умный подбор открывается.
        await _activate_subscription(client, headers)
        allowed = await client.get(
            "/api/recommendations/personal",
            params={"limit": 5},
            headers=headers,
        )
        assert allowed.status_code == 200, allowed.text


@pytest.mark.asyncio(loop_scope="session")
async def test_subscription_code_rate_limit():
    from app.config import settings

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        from uuid import uuid4

        suffix = uuid4().hex[:8]
        token, _ = await _register(
            client,
            f"ratelimit_{suffix}",
            f"ratelimit_{suffix}@test.local",
            "Лимит",
        )
        headers = {"Authorization": f"Bearer {token}"}

        # Чистим счётчики, чтобы лимит не зависел от порядка тестов.
        from sqlalchemy import delete

        from app.database import AsyncSessionLocal
        from app.models import SubscriptionAttempt

        async with AsyncSessionLocal() as db:
            await db.execute(delete(SubscriptionAttempt))
            await db.commit()

        old_attempts = settings.subscription_code_attempts
        settings.subscription_code_attempts = 3
        try:
            for _ in range(3):
                res = await client.post(
                    "/api/subscriptions/activate",
                    headers=headers,
                    json={"code": "UJ-NOPE-NOPE-NOPE"},
                )
                assert res.status_code == 404
            blocked = await client.post(
                "/api/subscriptions/activate",
                headers=headers,
                json={"code": "UJ-NOPE-NOPE-NOPE"},
            )
            assert blocked.status_code == 429
            assert blocked.headers.get("retry-after")
        finally:
            settings.subscription_code_attempts = old_attempts


@pytest.mark.asyncio(loop_scope="session")
async def test_admin_login_rate_limit():
    from sqlalchemy import delete

    from app.config import settings
    from app.database import AsyncSessionLocal
    from app.models import SubscriptionAttempt

    async with AsyncSessionLocal() as db:
        await db.execute(delete(SubscriptionAttempt))
        await db.commit()

    old_secret = settings.admin_secret
    old_attempts = settings.admin_login_attempts
    settings.admin_secret = "test-admin-secret"
    settings.admin_login_attempts = 3
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            for _ in range(3):
                res = await client.post(
                    "/api/admin/login", json={"secret": "wrong-secret"}
                )
                assert res.status_code == 401
            blocked = await client.post(
                "/api/admin/login", json={"secret": "wrong-secret"}
            )
            assert blocked.status_code == 429
            assert blocked.headers.get("retry-after")
    finally:
        settings.admin_secret = old_secret
        settings.admin_login_attempts = old_attempts


@pytest.mark.asyncio(loop_scope="session")
async def test_admin_panel_flow():
    from uuid import uuid4

    from app.config import settings

    old_secret = settings.admin_secret
    settings.admin_secret = "test-admin-secret"

    from sqlalchemy import delete

    from app.database import AsyncSessionLocal
    from app.models import SubscriptionAttempt

    async with AsyncSessionLocal() as db:
        await db.execute(delete(SubscriptionAttempt))
        await db.commit()
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            suffix = uuid4().hex[:8]

            # Без токена админ-API недоступен.
            unauth = await client.get("/api/admin/subscriptions/batches")
            assert unauth.status_code == 401

            bad_login = await client.post(
                "/api/admin/login", json={"secret": "wrong-secret"}
            )
            assert bad_login.status_code == 401

            # Не-ASCII секрет не должен ронять compare_digest в 500.
            bad_unicode = await client.post(
                "/api/admin/login", json={"secret": "неверный-секрет"}
            )
            assert bad_unicode.status_code == 401

            login = await client.post(
                "/api/admin/login", json={"secret": "test-admin-secret"}
            )
            assert login.status_code == 200, login.text
            admin_headers = {
                "Authorization": f"Bearer {login.json()['access_token']}"
            }

            # Обычный пользовательский токен не даёт прав администратора.
            user_token, user_id = await _register(
                client,
                f"admin_{suffix}",
                f"admin_{suffix}@test.local",
                "Админ Тест",
            )
            user_headers = {"Authorization": f"Bearer {user_token}"}
            forbidden = await client.get("/api/admin/users", headers=user_headers)
            assert forbidden.status_code == 403

            batch = f"admin-test-{suffix}"
            generated = await client.post(
                "/api/admin/subscriptions/codes",
                headers=admin_headers,
                json={"plan": "month", "count": 2, "batch": batch},
            )
            assert generated.status_code == 201, generated.text
            codes = generated.json()["codes"]
            assert len(codes) == 2

            listed = await client.get(
                "/api/admin/subscriptions/codes",
                params={"batch": batch},
                headers=admin_headers,
            )
            assert listed.status_code == 200
            listed_items = listed.json()
            assert len(listed_items) == 2

            # Список отдаёт только маску, а не полный код.
            from app.subscriptions import mask_code

            assert {item["code_masked"] for item in listed_items} == {
                mask_code(codes[0]),
                mask_code(codes[1]),
            }
            assert all("id" in item for item in listed_items)
            assert all(
                codes[0] not in item["code_masked"]
                and codes[1] not in item["code_masked"]
                for item in listed_items
            )

            batches = await client.get(
                "/api/admin/subscriptions/batches", headers=admin_headers
            )
            row = next(
                item for item in batches.json() if item["batch"] == batch
            )
            assert row["total"] == 2
            assert row["used"] == 0
            assert row["free"] == 2

            found = await client.get(
                "/api/admin/users",
                params={"query": f"admin_{suffix}"},
                headers=admin_headers,
            )
            assert found.status_code == 200
            assert any(user["id"] == user_id for user in found.json())

            # Пользователь активирует один код — он появляется в истории.
            activated = await client.post(
                "/api/subscriptions/activate",
                headers=user_headers,
                json={"code": codes[0]},
            )
            assert activated.status_code == 200, activated.text

            history = await client.get(
                f"/api/admin/users/{user_id}/history", headers=admin_headers
            )
            assert history.status_code == 200
            history_data = history.json()
            assert history_data["user"]["subscription_active"] is True
            assert len(history_data["events"]) == 1
            assert history_data["events"][0]["code"] == mask_code(codes[0])

            used_id = next(
                item["id"]
                for item in listed_items
                if item["code_masked"] == mask_code(codes[0])
            )
            free_id = next(
                item["id"]
                for item in listed_items
                if item["code_masked"] == mask_code(codes[1])
            )

            # Использованный код отозвать нельзя, свободный — можно (по id).
            revoke_used = await client.delete(
                f"/api/admin/subscriptions/codes/{used_id}",
                headers=admin_headers,
            )
            assert revoke_used.status_code == 409
            revoke_free = await client.delete(
                f"/api/admin/subscriptions/codes/{free_id}",
                headers=admin_headers,
            )
            assert revoke_free.status_code == 200
            remaining = await client.get(
                "/api/admin/subscriptions/codes",
                params={"batch": batch},
                headers=admin_headers,
            )
            assert len(remaining.json()) == 1
            assert remaining.json()[0]["id"] == used_id
    finally:
        settings.admin_secret = old_secret


@pytest.mark.asyncio(loop_scope="session")
async def test_telegram_link_flow():
    from uuid import uuid4

    from sqlalchemy import select

    from app.config import settings
    from app.database import AsyncSessionLocal
    from app.models import TelegramLinkToken
    from app.telegram import (
        consume_link_token,
        find_user_by_telegram_id,
        hash_link_token,
    )

    old_token = settings.telegram_bot_token
    old_username = settings.telegram_bot_username
    settings.telegram_bot_token = "test-token"
    settings.telegram_bot_username = "ujevidel_test_bot"
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            suffix = uuid4().hex[:8]
            token, user_id = await _register(
                client,
                f"tg_{suffix}",
                f"tg_{suffix}@test.local",
                "Телеграм",
            )
            headers = {"Authorization": f"Bearer {token}"}

            status_res = await client.get("/api/telegram/status", headers=headers)
            assert status_res.status_code == 200, status_res.text
            assert status_res.json() == {
                "configured": True,
                "linked": False,
                "telegram_id": None,
                "telegram_username": None,
                "notifications_enabled": False,
            }

            # Без привязки включить уведомления нельзя.
            early_settings = await client.patch(
                "/api/telegram/settings",
                headers=headers,
                json={"notifications_enabled": True},
            )
            assert early_settings.status_code == 409

            link_res = await client.post("/api/telegram/link", headers=headers)
            assert link_res.status_code == 200, link_res.text
            payload = link_res.json()
            assert payload["bot_username"] == "ujevidel_test_bot"
            assert payload["deep_link"] == (
                f"https://t.me/ujevidel_test_bot?start={payload['token']}"
            )
            raw = payload["token"]

            # В БД лежит только SHA-256 токена, а не сам токен.
            async with AsyncSessionLocal() as db:
                stored = (
                    await db.execute(
                        select(TelegramLinkToken).where(
                            TelegramLinkToken.user_id == user_id
                        )
                    )
                ).scalar_one()
                assert stored.token_hash == hash_link_token(raw)
                assert stored.token_hash != raw

            telegram_id = 700_000_000 + (user_id % 100_000_000)
            async with AsyncSessionLocal() as db:
                result = await consume_link_token(
                    db, raw, telegram_id, f"tg_{suffix}"
                )
            assert result.status == "linked"
            assert result.user is not None and result.user.id == user_id

            # Повторный update после рестарта бота не пугает пользователя.
            async with AsyncSessionLocal() as db:
                again = await consume_link_token(
                    db, raw, telegram_id, f"tg_{suffix}"
                )
            assert again.status == "already_linked"

            linked = await client.get("/api/telegram/status", headers=headers)
            assert linked.json()["linked"] is True
            assert linked.json()["telegram_id"] == telegram_id
            assert linked.json()["telegram_username"] == f"tg_{suffix}"
            assert linked.json()["notifications_enabled"] is False

            enabled = await client.patch(
                "/api/telegram/settings",
                headers=headers,
                json={"notifications_enabled": True},
            )
            assert enabled.status_code == 200, enabled.text
            assert enabled.json()["notifications_enabled"] is True

            disabled = await client.patch(
                "/api/telegram/settings",
                headers=headers,
                json={"notifications_enabled": False},
            )
            assert disabled.status_code == 200, disabled.text
            assert disabled.json()["notifications_enabled"] is False

            enabled_again = await client.patch(
                "/api/telegram/settings",
                headers=headers,
                json={"notifications_enabled": True},
            )
            assert enabled_again.status_code == 200
            assert enabled_again.json()["notifications_enabled"] is True

            unlinked = await client.delete("/api/telegram/link", headers=headers)
            assert unlinked.status_code == 200
            assert unlinked.json()["linked"] is False
            assert unlinked.json()["notifications_enabled"] is False

            async with AsyncSessionLocal() as db:
                assert await find_user_by_telegram_id(db, telegram_id) is None
    finally:
        settings.telegram_bot_token = old_token
        settings.telegram_bot_username = old_username


@pytest.mark.asyncio(loop_scope="session")
async def test_telegram_link_token_expiry_and_conflict():
    from datetime import timedelta
    from uuid import uuid4

    from sqlalchemy import select

    from app.config import settings
    from app.database import AsyncSessionLocal
    from app.models import TelegramLinkToken
    from app.subscriptions import utcnow
    from app.telegram import consume_link_token

    old_token = settings.telegram_bot_token
    old_username = settings.telegram_bot_username
    settings.telegram_bot_token = "test-token"
    settings.telegram_bot_username = "ujevidel_test_bot"
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            suffix = uuid4().hex[:8]
            token_a, user_a = await _register(
                client,
                f"tga_{suffix}",
                f"tga_{suffix}@test.local",
                "Первый",
            )
            token_b, user_b = await _register(
                client,
                f"tgb_{suffix}",
                f"tgb_{suffix}@test.local",
                "Второй",
            )
            headers_a = {"Authorization": f"Bearer {token_a}"}
            headers_b = {"Authorization": f"Bearer {token_b}"}

            link_a = await client.post("/api/telegram/link", headers=headers_a)
            raw_a = link_a.json()["token"]
            telegram_id = 800_000_000 + (user_a % 100_000_000)
            async with AsyncSessionLocal() as db:
                assert (
                    await consume_link_token(db, raw_a, telegram_id, None)
                ).status == "linked"

            # Тот же Telegram нельзя привязать ко второму аккаунту.
            link_b = await client.post("/api/telegram/link", headers=headers_b)
            raw_b = link_b.json()["token"]
            async with AsyncSessionLocal() as db:
                conflict = await consume_link_token(db, raw_b, telegram_id, None)
            assert conflict.status == "conflict"

            # Истёкший токен не привязывается.
            expired_res = await client.post("/api/telegram/link", headers=headers_b)
            raw_expired = expired_res.json()["token"]
            async with AsyncSessionLocal() as db:
                row = (
                    await db.execute(
                        select(TelegramLinkToken).where(
                            TelegramLinkToken.user_id == user_b
                        )
                    )
                ).scalar_one()
                row.expires_at = utcnow() - timedelta(seconds=1)
                await db.commit()
            async with AsyncSessionLocal() as db:
                expired = await consume_link_token(
                    db, raw_expired, telegram_id + 1, None
                )
            assert expired.status == "expired"

            # Неизвестный/подделанный токен.
            async with AsyncSessionLocal() as db:
                unknown = await consume_link_token(
                    db, "not-a-real-token", telegram_id + 2, None
                )
            assert unknown.status == "not_found"

            await client.delete("/api/telegram/link", headers=headers_a)
    finally:
        settings.telegram_bot_token = old_token
        settings.telegram_bot_username = old_username


@pytest.mark.asyncio(loop_scope="session")
async def test_telegram_disabled_without_token():
    from uuid import uuid4

    from app.config import settings

    old_token = settings.telegram_bot_token
    old_username = settings.telegram_bot_username
    settings.telegram_bot_token = ""
    settings.telegram_bot_username = ""
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            suffix = uuid4().hex[:8]
            token, _ = await _register(
                client,
                f"tgoff_{suffix}",
                f"tgoff_{suffix}@test.local",
                "Без бота",
            )
            headers = {"Authorization": f"Bearer {token}"}

            status_res = await client.get("/api/telegram/status", headers=headers)
            assert status_res.status_code == 200
            assert status_res.json()["configured"] is False
            assert status_res.json()["linked"] is False

            link_res = await client.post("/api/telegram/link", headers=headers)
            assert link_res.status_code == 503
    finally:
        settings.telegram_bot_token = old_token
        settings.telegram_bot_username = old_username


def test_telegram_api_method_names_are_camelcase(monkeypatch):
    """
    Bot API принимает только camelCase-имена методов.

    Регрессия `send_message` вместо `sendMessage` возвращает 404 Not Found:
    getUpdates при этом работает, поэтому бот «жив», но молчит в ответ.
    """
    import asyncio

    from app.telegram_api import TelegramAPI

    captured: list[str] = []

    async def fake_call(self, method: str, **params):
        captured.append(method)
        return None

    monkeypatch.setattr(TelegramAPI, "call", fake_call)

    async def run() -> None:
        api = TelegramAPI("token", "https://api.telegram.org")
        try:
            await api.send_message(1, "hi")
            await api.delete_webhook()
            await api.set_my_commands([])
            await api.get_updates(0)
        finally:
            await api.close()

    asyncio.run(run())
    assert captured == [
        "sendMessage",
        "deleteWebhook",
        "setMyCommands",
        "getUpdates",
    ]


def test_telegram_bot_parsing_and_chunks():
    from scripts.telegram_bot import _chunks, _parse_command

    assert _parse_command("/recommend@ujevidel_bot мрачный осенний") == (
        "recommend",
        "мрачный осенний",
    )
    assert _parse_command("/help") == ("help", "")
    assert _parse_command("просто текст") == ("", "")
    assert len(_chunks("a" * 3000 + "\n\n" + "b" * 3000)) == 2


@pytest.mark.asyncio(loop_scope="session")
async def test_telegram_notification_dedupe_and_failure_retry(monkeypatch):
    from uuid import uuid4

    from sqlalchemy import func, select

    from app.config import settings
    from app.database import AsyncSessionLocal
    from app.models import NotificationLog, User
    from app.notifications import notify_user

    old_token = settings.telegram_bot_token
    old_username = settings.telegram_bot_username
    settings.telegram_bot_token = "test-token"
    settings.telegram_bot_username = "ujevidel_test_bot"
    delivered: list[tuple[int, str]] = []

    async def fake_send(chat_id: int, text: str) -> None:
        delivered.append((chat_id, text))

    async def failing_send(chat_id: int, text: str) -> None:
        raise RuntimeError("network down")

    monkeypatch.setattr("app.notifications.send_telegram_message", fake_send)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            suffix = uuid4().hex[:8]
            token, user_id = await _register(
                client,
                f"notify_{suffix}",
                f"notify_{suffix}@test.local",
                "Уведомляемый",
            )
            assert token

            telegram_id = 930_000_000 + user_id
            async with AsyncSessionLocal() as db:
                user = await db.get(User, user_id)
                assert user is not None
                user.telegram_id = telegram_id
                user.telegram_username = f"notify_{suffix}"
                user.telegram_notifications = True
                await db.commit()

            key = f"test_notification:{suffix}"
            first = await notify_user(
                user_id, "test", "<b>Привет</b>", key
            )
            assert first.status == "sent"
            assert delivered == [(telegram_id, "<b>Привет</b>")]

            # Повтор с тем же ключом не отправляет второе сообщение.
            second = await notify_user(
                user_id, "test", "<b>Привет</b>", key
            )
            assert second.status == "duplicate"
            assert len(delivered) == 1

            async with AsyncSessionLocal() as db:
                log = (
                    await db.execute(
                        select(NotificationLog).where(
                            NotificationLog.dedupe_key == key
                        )
                    )
                ).scalar_one()
                assert log.sent_at is not None

            # Без явного согласия сервис молчит.
            async with AsyncSessionLocal() as db:
                user = await db.get(User, user_id)
                assert user is not None
                user.telegram_notifications = False
                await db.commit()
            skipped = await notify_user(
                user_id, "test", "не должно уйти", f"{key}:off"
            )
            assert skipped.status == "skipped"
            assert len(delivered) == 1

            # Ошибка сети освобождает dedupe-ключ: повторная попытка проходит.
            async with AsyncSessionLocal() as db:
                user = await db.get(User, user_id)
                assert user is not None
                user.telegram_notifications = True
                await db.commit()
            monkeypatch.setattr(
                "app.notifications.send_telegram_message", failing_send
            )
            retry_key = f"{key}:retry"
            failed = await notify_user(user_id, "test", "retry", retry_key)
            assert failed.status == "failed"
            assert failed.error and "network down" in failed.error
            async with AsyncSessionLocal() as db:
                count = await db.scalar(
                    select(func.count())
                    .select_from(NotificationLog)
                    .where(NotificationLog.dedupe_key == retry_key)
                )
                assert int(count or 0) == 0

            monkeypatch.setattr(
                "app.notifications.send_telegram_message", fake_send
            )
            retried = await notify_user(user_id, "test", "retry", retry_key)
            assert retried.status == "sent"
            assert len(delivered) == 2
    finally:
        settings.telegram_bot_token = old_token
        settings.telegram_bot_username = old_username


@pytest.mark.asyncio(loop_scope="session")
async def test_pair_notifications_on_join_and_match(monkeypatch):
    import asyncio
    from uuid import uuid4

    from app.config import settings
    from app.database import AsyncSessionLocal
    from app.models import User

    old_token = settings.telegram_bot_token
    old_username = settings.telegram_bot_username
    settings.telegram_bot_token = "test-token"
    settings.telegram_bot_username = "ujevidel_test_bot"
    delivered: list[tuple[int, str]] = []

    async def fake_send(chat_id: int, text: str) -> None:
        delivered.append((chat_id, text))

    monkeypatch.setattr("app.notifications.send_telegram_message", fake_send)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            suffix = uuid4().hex[:8]
            token_a, id_a = await _register(
                client,
                f"pairnotify_a_{suffix}",
                f"pairnotify_a_{suffix}@test.local",
                "Аня",
            )
            token_b, id_b = await _register(
                client,
                f"pairnotify_b_{suffix}",
                f"pairnotify_b_{suffix}@test.local",
                "Борис",
            )
            headers_a = {"Authorization": f"Bearer {token_a}"}
            headers_b = {"Authorization": f"Bearer {token_b}"}

            async with AsyncSessionLocal() as db:
                for user_id, telegram_id in (
                    (id_a, 940_000_000 + id_a),
                    (id_b, 950_000_000 + id_b),
                ):
                    user = await db.get(User, user_id)
                    assert user is not None
                    user.telegram_id = telegram_id
                    user.telegram_username = f"pairnotify_{user_id}"
                    user.telegram_notifications = True
                await db.commit()

            created = await client.post(
                "/api/pairs",
                headers=headers_a,
                json={
                    "name": "Уведомления",
                    "vibe_prompt": "",
                    "allow_rewatch": False,
                },
            )
            assert created.status_code == 201, created.text
            code = created.json()["code"]

            joined = await client.post(
                f"/api/pairs/{code}/join", headers=headers_b
            )
            assert joined.status_code == 200, joined.text
            for _ in range(50):
                if delivered:
                    break
                await asyncio.sleep(0.02)
            assert len(delivered) == 1
            assert "Борис" in delivered[0][1]

            generated = await client.post(
                f"/api/pairs/{code}/generate",
                headers=headers_a,
                json={
                    "vibe_prompt": "",
                    "allow_rewatch": False,
                    "limit": 5,
                },
            )
            assert generated.status_code == 200, generated.text
            candidates = generated.json()["candidates"]
            assert candidates
            movie_id = candidates[0]["movie"]["id"]

            first_vote = await client.post(
                f"/api/pairs/{code}/vote",
                headers=headers_a,
                json={"movie_id": movie_id, "vote": "like"},
            )
            assert first_vote.status_code == 200, first_vote.text
            second_vote = await client.post(
                f"/api/pairs/{code}/vote",
                headers=headers_b,
                json={"movie_id": movie_id, "vote": "like"},
            )
            assert second_vote.status_code == 200, second_vote.text
            assert second_vote.json()["status"] == "matched"

            for _ in range(50):
                if len(delivered) >= 3:
                    break
                await asyncio.sleep(0.02)
            assert len(delivered) == 3
            assert sum("Мэтч" in text for _, text in delivered) == 2

            # Повторный лайк того же фильма не дублирует мэтч-уведомление.
            repeated = await client.post(
                f"/api/pairs/{code}/vote",
                headers=headers_b,
                json={"movie_id": movie_id, "vote": "like"},
            )
            assert repeated.status_code == 200, repeated.text
            await asyncio.sleep(0.1)
            assert len(delivered) == 3
    finally:
        settings.telegram_bot_token = old_token
        settings.telegram_bot_username = old_username


@pytest.mark.asyncio(loop_scope="session")
async def test_referral_bonus_sends_telegram_notifications(monkeypatch):
    import asyncio
    from uuid import uuid4

    from app.config import settings
    from app.database import AsyncSessionLocal
    from app.models import User
    from app.subscription_codes import create_subscription_codes

    old_token = settings.telegram_bot_token
    old_username = settings.telegram_bot_username
    settings.telegram_bot_token = "test-token"
    settings.telegram_bot_username = "ujevidel_test_bot"
    delivered: list[tuple[int, str]] = []

    async def fake_send(chat_id: int, text: str) -> None:
        delivered.append((chat_id, text))

    monkeypatch.setattr("app.notifications.send_telegram_message", fake_send)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            suffix = uuid4().hex[:8]
            token_a, id_a = await _register(
                client,
                f"refnotify_a_{suffix}",
                f"refnotify_a_{suffix}@test.local",
                "Пригласивший",
            )
            headers_a = {"Authorization": f"Bearer {token_a}"}
            referral_code = (
                await client.get("/api/auth/me", headers=headers_a)
            ).json()["referral_code"]
            token_b, id_b, _ = await _register_with_referral(
                client,
                f"refnotify_b_{suffix}",
                f"refnotify_b_{suffix}@test.local",
                "Приглашённый",
                referral_code,
            )
            headers_b = {"Authorization": f"Bearer {token_b}"}

            async with AsyncSessionLocal() as db:
                for user_id, telegram_id in (
                    (id_a, 960_000_000 + id_a),
                    (id_b, 970_000_000 + id_b),
                ):
                    user = await db.get(User, user_id)
                    assert user is not None
                    user.telegram_id = telegram_id
                    user.telegram_username = f"refnotify_{user_id}"
                    user.telegram_notifications = True
                await db.commit()

            async with AsyncSessionLocal() as db:
                created = await create_subscription_codes(
                    db, "day", 1, batch=f"refnotify-{suffix}"
                )
                await db.commit()
                code = created[0].code

            activated = await client.post(
                "/api/subscriptions/activate",
                headers=headers_b,
                json={"code": code},
            )
            assert activated.status_code == 200, activated.text
            assert activated.json()["referral_bonus_seconds"] > 0

            for _ in range(50):
                if len(delivered) >= 2:
                    break
                await asyncio.sleep(0.02)
            assert len(delivered) == 2
            texts = [text for _, text in delivered]
            assert any("Пригласивший" in text for text in texts)
            assert any("Приглашённый" in text for text in texts)
    finally:
        settings.telegram_bot_token = old_token
        settings.telegram_bot_username = old_username


@pytest.mark.asyncio(loop_scope="session")
async def test_subscription_expiry_notification_job(monkeypatch):
    from datetime import timedelta
    from uuid import uuid4

    from app.config import settings
    from app.database import AsyncSessionLocal
    from app.models import User
    from app.subscriptions import utcnow
    from scripts.telegram_bot import _notify_expiring_subscriptions

    old_token = settings.telegram_bot_token
    old_username = settings.telegram_bot_username
    settings.telegram_bot_token = "test-token"
    settings.telegram_bot_username = "ujevidel_test_bot"
    delivered: list[tuple[int, str]] = []

    async def fake_send(chat_id: int, text: str) -> None:
        delivered.append((chat_id, text))

    monkeypatch.setattr("app.notifications.send_telegram_message", fake_send)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            suffix = uuid4().hex[:8]
            token, user_id = await _register(
                client,
                f"expiry_{suffix}",
                f"expiry_{suffix}@test.local",
                "Скоро конец",
            )
            assert token
            telegram_id = 980_000_000 + user_id
            async with AsyncSessionLocal() as db:
                user = await db.get(User, user_id)
                assert user is not None
                user.telegram_id = telegram_id
                user.telegram_username = f"expiry_{suffix}"
                user.telegram_notifications = True
                user.subscription_until = utcnow() + timedelta(days=2)
                await db.commit()

            checked = await _notify_expiring_subscriptions()
            assert checked >= 1
            ours = [
                text for chat_id, text in delivered if chat_id == telegram_id
            ]
            assert len(ours) == 1
            assert "Подписка скоро закончится" in ours[0]

            # Повторный часовой прогон не дублирует напоминание.
            await _notify_expiring_subscriptions()
            ours_again = [
                text for chat_id, text in delivered if chat_id == telegram_id
            ]
            assert len(ours_again) == 1
    finally:
        settings.telegram_bot_token = old_token
        settings.telegram_bot_username = old_username


@pytest.mark.asyncio(loop_scope="session")
async def test_referral_registration_and_bonus_flow():
    from datetime import datetime, timezone
    from uuid import uuid4

    from app.database import AsyncSessionLocal
    from app.subscription_codes import create_subscription_codes
    from app.subscriptions import DAY

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        suffix = uuid4().hex[:8]
        token_a, _ = await _register(
            client,
            f"ref_a_{suffix}",
            f"ref_a_{suffix}@test.local",
            "Пригласивший",
        )
        headers_a = {"Authorization": f"Bearer {token_a}"}
        me_a = await client.get("/api/auth/me", headers=headers_a)
        assert me_a.status_code == 200, me_a.text
        code_a = me_a.json()["referral_code"]
        assert code_a and code_a.startswith("REF-")

        # Приглашённый вводит код строчными буквами и без дефисов.
        raw_code = code_a.replace("-", "").lower()
        token_b, _, code_b = await _register_with_referral(
            client,
            f"ref_b_{suffix}",
            f"ref_b_{suffix}@test.local",
            "Приглашённый",
            raw_code,
        )
        headers_b = {"Authorization": f"Bearer {token_b}"}
        assert code_b and code_b.startswith("REF-")
        assert code_b != code_a

        info_a = await client.get("/api/referrals/me", headers=headers_a)
        assert info_a.status_code == 200, info_a.text
        data_a = info_a.json()
        assert data_a["code"] == code_a
        assert data_a["invited_count"] == 1
        assert data_a["rewarded_count"] == 0
        assert data_a["bonus_days_earned"] == 0
        assert data_a["referrals"][0]["status"] == "pending"
        assert data_a["referrals"][0]["username"] == f"ref_b_{suffix}"
        assert data_a["can_apply"] is True

        info_b = await client.get("/api/referrals/me", headers=headers_b)
        assert info_b.status_code == 200, info_b.text
        data_b = info_b.json()
        assert data_b["applied"] is not None
        assert data_b["applied"]["referrer_username"] == f"ref_a_{suffix}"
        assert data_b["applied"]["status"] == "pending"
        assert data_b["can_apply"] is False

        # Первая платная активация приглашённого начисляет бонус обоим.
        async with AsyncSessionLocal() as db:
            created = await create_subscription_codes(
                db, "day", 1, batch=f"referral-{suffix}"
            )
            await db.commit()
            sub_code = created[0].code

        activated = await client.post(
            "/api/subscriptions/activate",
            headers=headers_b,
            json={"code": sub_code},
        )
        assert activated.status_code == 200, activated.text
        activated_data = activated.json()
        assert activated_data["referral_bonus_seconds"] == 7 * DAY
        assert activated_data["referral_bonus_days"] == 7
        assert activated_data["referral_message"]
        assert "7" in activated_data["referral_message"]

        now = datetime.now(timezone.utc)
        until_b = datetime.fromisoformat(activated_data["subscription_until"])
        # День по коду + 7 бонусных дней.
        assert 8 * DAY - 20 <= (until_b - now).total_seconds() <= 8 * DAY + 20

        me_a_after = await client.get("/api/auth/me", headers=headers_a)
        assert me_a_after.status_code == 200
        assert me_a_after.json()["subscription_active"] is True
        until_a = datetime.fromisoformat(me_a_after.json()["subscription_until"])
        assert 7 * DAY - 20 <= (until_a - now).total_seconds() <= 7 * DAY + 20

        info_a_after = await client.get("/api/referrals/me", headers=headers_a)
        data_a_after = info_a_after.json()
        assert data_a_after["rewarded_count"] == 1
        assert data_a_after["bonus_days_earned"] == 7
        assert data_a_after["referrals"][0]["status"] == "rewarded"
        assert data_a_after["referrals"][0]["bonus_days"] == 7

        history_a = await client.get(
            "/api/subscriptions/history", headers=headers_a
        )
        assert history_a.status_code == 200, history_a.text
        events_a = history_a.json()
        assert len(events_a) == 1
        assert events_a[0]["kind"] == "referral_bonus"
        assert events_a[0]["plan"] == "referral"
        assert events_a[0]["plan_label"] == "Реферальный бонус"
        assert events_a[0]["duration_seconds"] == 7 * DAY

        history_b = await client.get(
            "/api/subscriptions/history", headers=headers_b
        )
        events_b = history_b.json()
        assert {event["kind"] for event in events_b} == {
            "activation",
            "referral_bonus",
        }
        # Бонусное событие создано после активации и идёт первым.
        assert events_b[0]["kind"] == "referral_bonus"

        # Повторная активация не даёт реферальный бонус ещё раз.
        async with AsyncSessionLocal() as db:
            created_again = await create_subscription_codes(
                db, "hour", 1, batch=f"referral-again-{suffix}"
            )
            await db.commit()
            second_code = created_again[0].code

        second = await client.post(
            "/api/subscriptions/activate",
            headers=headers_b,
            json={"code": second_code},
        )
        assert second.status_code == 200, second.text
        assert second.json()["referral_bonus_seconds"] == 0
        assert second.json()["referral_message"] is None

        me_a_second = await client.get("/api/auth/me", headers=headers_a)
        assert (
            me_a_second.json()["subscription_until"]
            == me_a_after.json()["subscription_until"]
        )


@pytest.mark.asyncio(loop_scope="session")
async def test_referral_guards_and_reward_cap():
    from uuid import uuid4

    from app.config import settings
    from app.database import AsyncSessionLocal
    from app.subscription_codes import create_subscription_codes
    from app.subscriptions import DAY

    old_max = settings.referral_max_rewards
    settings.referral_max_rewards = 1
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            suffix = uuid4().hex[:8]
            token_a, _ = await _register(
                client,
                f"cap_a_{suffix}",
                f"cap_a_{suffix}@test.local",
                "Лимит",
            )
            headers_a = {"Authorization": f"Bearer {token_a}"}
            code_a = (
                await client.get("/api/auth/me", headers=headers_a)
            ).json()["referral_code"]

            # Неверный код при регистрации не создаёт аккаунт.
            bad = await client.post(
                "/api/auth/register",
                json={
                    "username": f"cap_bad_{suffix}",
                    "email": f"cap_bad_{suffix}@test.local",
                    "display_name": "Плохой код",
                    "password": "secret_password_123",
                    "referral_code": "REF-NOPE-NOPE",
                },
            )
            assert bad.status_code == 400, bad.text

            # Самореферал запрещён.
            self_apply = await client.post(
                "/api/referrals/apply",
                headers=headers_a,
                json={"code": code_a},
            )
            assert self_apply.status_code == 400, self_apply.text

            token_b, _, _ = await _register_with_referral(
                client,
                f"cap_b_{suffix}",
                f"cap_b_{suffix}@test.local",
                "Первый друг",
                code_a,
            )
            headers_b = {"Authorization": f"Bearer {token_b}"}

            # Повторная привязка невозможна.
            duplicate = await client.post(
                "/api/referrals/apply",
                headers=headers_b,
                json={"code": code_a},
            )
            assert duplicate.status_code == 409, duplicate.text

            async with AsyncSessionLocal() as db:
                created = await create_subscription_codes(
                    db, "day", 1, batch=f"cap-first-{suffix}"
                )
                await db.commit()
                first_code = created[0].code
            first = await client.post(
                "/api/subscriptions/activate",
                headers=headers_b,
                json={"code": first_code},
            )
            assert first.status_code == 200, first.text
            assert first.json()["referral_bonus_seconds"] == 7 * DAY
            until_after_first = (
                await client.get("/api/auth/me", headers=headers_a)
            ).json()["subscription_until"]

            # Второй друг упирается в лимит наград приглашающего: сам бонус
            # получает, пригласивший — уже нет.
            token_c, _, _ = await _register_with_referral(
                client,
                f"cap_c_{suffix}",
                f"cap_c_{suffix}@test.local",
                "Второй друг",
                code_a,
            )
            headers_c = {"Authorization": f"Bearer {token_c}"}
            async with AsyncSessionLocal() as db:
                created = await create_subscription_codes(
                    db, "day", 1, batch=f"cap-second-{suffix}"
                )
                await db.commit()
                second_code = created[0].code
            second = await client.post(
                "/api/subscriptions/activate",
                headers=headers_c,
                json={"code": second_code},
            )
            assert second.status_code == 200, second.text
            assert second.json()["referral_bonus_seconds"] == 7 * DAY
            assert second.json()["referral_message"]

            until_after_second = (
                await client.get("/api/auth/me", headers=headers_a)
            ).json()["subscription_until"]
            assert until_after_second == until_after_first

            info_a = (
                await client.get("/api/referrals/me", headers=headers_a)
            ).json()
            assert info_a["rewarded_count"] == 2
            assert info_a["bonus_days_earned"] == 7
            assert info_a["rewards_left"] == 0
            capped = next(
                item
                for item in info_a["referrals"]
                if item["username"] == f"cap_c_{suffix}"
            )
            assert capped["capped"] is True
            assert capped["bonus_days"] == 0

            # После первой активации применить чужой код уже нельзя.
            token_d, _ = await _register(
                client,
                f"cap_d_{suffix}",
                f"cap_d_{suffix}@test.local",
                "Поздний",
            )
            headers_d = {"Authorization": f"Bearer {token_d}"}
            async with AsyncSessionLocal() as db:
                created = await create_subscription_codes(
                    db, "hour", 1, batch=f"cap-late-{suffix}"
                )
                await db.commit()
                late_code = created[0].code
            activated = await client.post(
                "/api/subscriptions/activate",
                headers=headers_d,
                json={"code": late_code},
            )
            assert activated.status_code == 200, activated.text

            late = await client.post(
                "/api/referrals/apply",
                headers=headers_d,
                json={"code": code_a},
            )
            assert late.status_code == 409, late.text
    finally:
        settings.referral_max_rewards = old_max
