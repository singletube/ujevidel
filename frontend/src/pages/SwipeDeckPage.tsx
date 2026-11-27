import { useEffect, useState } from 'react'
import { AnimatePresence, motion, type PanInfo } from 'framer-motion'
import { Bookmark, EyeOff, KeyRound, Pencil, RotateCcw, Search, ThumbsDown, ThumbsUp, X } from 'lucide-react'
import { api } from '../api'
import { CriteriaSheet } from '../components/CriteriaSheet'
import { EditRatingModal } from '../components/EditRatingModal'
import { MoviePosterArt } from '../components/MoviePosterArt'
import type { Movie, UserRating } from '../types'

export function SwipeDeckPage() {
  const [deck, setDeck] = useState<Movie[]>([])
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState('')
  const [criteriaPrompt, setCriteriaPrompt] = useState<{
    movie: Movie
    score: number
    sentiment: 'positive' | 'negative'
  } | null>(null)
  const [lastRated, setLastRated] = useState<{ movie: Movie; rating: UserRating } | null>(null)
  const [editingLast, setEditingLast] = useState(false)
  const [kpConfigured, setKpConfigured] = useState<boolean>(true)
  const [kpKeyInput, setKpKeyInput] = useState('')
  const [kpKeyError, setKpKeyError] = useState<string | null>(null)
  const [toast, setToast] = useState<string | null>(null)

  const loadDeck = async (q = search) => {
    setLoading(true)
    try {
      const items = await api.getDeck(25, q)
      setDeck(items)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void loadDeck('')
    api.getKpStatus().then((r) => setKpConfigured(r.configured)).catch(() => {})
  }, [])

  const currentMovie = deck[0] ?? null

  const showToast = (msg: string) => {
    setToast(msg)
    setTimeout(() => setToast(null), 2200)
  }

  const handleAction = async (
    status: 'watched' | 'watchlist' | 'not_watched',
    quickVerdict?: 'like' | 'dislike',
    score?: number
  ) => {
    if (!currentMovie) return
    const movie = currentMovie
    setDeck((prev) => prev.slice(1))

    try {
      const res = await api.rateMovie(movie.id, {
        status,
        quick_verdict: quickVerdict ?? null,
        score: score ?? null,
      })
      setLastRated({ movie, rating: res.rating })

      if (res.ask_criteria_feedback && score != null) {
        setCriteriaPrompt({
          movie,
          score,
          sentiment: res.ask_criteria_feedback,
        })
      } else if (status === 'watchlist') {
        showToast(`«${movie.title_ru}» добавлен в Буду смотреть`)
      } else if (status === 'not_watched') {
        showToast(`Отмечено: еще не смотрел «${movie.title_ru}»`)
      } else if (score != null) {
        showToast(`Оценка ${score}/10 для «${movie.title_ru}» сохранена`)
      } else {
        showToast(
          quickVerdict === 'like'
            ? `👍 «${movie.title_ru}» понравился`
            : `👎 «${movie.title_ru}» не зашел`
        )
      }
    } catch {
      showToast('Не удалось сохранить оценку')
    }

    if (deck.length <= 3) {
      void loadDeck(search)
    }
  }

  const handleDragEnd = (_: unknown, info: PanInfo) => {
    if (info.offset.x > 110) {
      void handleAction('watched', 'like')
    } else if (info.offset.x < -110) {
      void handleAction('watched', 'dislike')
    } else if (info.offset.y < -110) {
      void handleAction('watchlist')
    }
  }

  const handleSaveCriteria = async (keys: string[]) => {
    if (!criteriaPrompt) return
    const { movie, score, sentiment } = criteriaPrompt
    setCriteriaPrompt(null)
    if (keys.length === 0) return

    const res = await api.rateMovie(movie.id, {
      status: 'watched',
      score,
      liked_criteria: sentiment === 'positive' ? keys : [],
      disliked_criteria: sentiment === 'negative' ? keys : [],
    })
    setLastRated({ movie, rating: res.rating })
    showToast(`Критерии для «${movie.title_ru}» учтены в нейросети!`)
  }

  return (
    <div className="max-w-lg mx-auto px-3 pb-24 pt-3">
      {/* Быстрый поиск конкретного фильма для оценки */}
      <form
        onSubmit={(e) => {
          e.preventDefault()
          void loadDeck(search)
        }}
        className="flex items-center gap-2 mb-4"
      >
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Найти фильм (название, актер, режиссер)..."
            className="w-full rounded-xl bg-zinc-900 border border-zinc-800 pl-9 pr-8 py-2 text-sm text-white placeholder:text-zinc-500 focus:outline-none focus:border-indigo-500"
          />
          {search && (
            <button
              type="button"
              onClick={() => {
                setSearch('')
                void loadDeck('')
              }}
              className="absolute right-2.5 top-1/2 -translate-y-1/2 text-zinc-500 hover:text-zinc-200"
              title="Очистить"
            >
              <X className="w-4 h-4" />
            </button>
          )}
        </div>
        <button
          type="submit"
          className="px-3.5 py-2 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-xs font-medium text-zinc-200"
        >
          Найти
        </button>
      </form>

      {toast && (
        <div className="mb-3 px-3.5 py-2 rounded-xl bg-indigo-500/15 border border-indigo-500/30 text-indigo-200 text-xs text-center font-medium">
          {toast}
        </div>
      )}

      {lastRated && (
        <div className="mb-3 flex items-center justify-between gap-2 px-3 py-1.5 rounded-xl bg-zinc-900/90 border border-zinc-800 text-xs">
          <span className="text-zinc-400 truncate">
            Последний: <span className="text-zinc-200 font-medium">{lastRated.movie.title_ru}</span>
          </span>
          <button
            type="button"
            onClick={() => setEditingLast(true)}
            className="shrink-0 px-2.5 py-1 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-indigo-300 font-medium flex items-center gap-1"
          >
            <Pencil className="w-3 h-3" />
            Изменить
          </button>
        </div>
      )}

      {loading && !currentMovie ? (
        <div className="h-[440px] rounded-3xl border border-zinc-800 bg-zinc-900/50 animate-pulse flex items-center justify-center text-zinc-500 text-sm">
          Загружаем фильмы...
        </div>
      ) : !currentMovie ? (
        <div className="rounded-3xl border border-zinc-800 bg-zinc-900/60 p-6 flex flex-col items-center justify-center text-center space-y-4">
          <p className="text-lg font-bold text-white">
            {search.trim()
              ? `По запросу «${search}» ничего не найдено среди неоцененных`
              : 'В этой колоде все фильмы размечены!'}
          </p>
          <p className="text-sm text-zinc-400">
            {search.trim()
              ? 'Возможно, фильм уже есть в вашей коллекции в Профиле, либо его еще нет в локальной базе.'
              : 'Сбросьте поиск или перейдите во вкладку «Подобрать» — нейросеть уже готова советовать.'}
          </p>

          {search.trim() && !kpConfigured && (
            <div className="w-full max-w-sm rounded-2xl bg-zinc-950 border border-zinc-800 p-3.5 text-left space-y-2">
              <div className="text-xs font-semibold text-indigo-300 flex items-center gap-1.5">
                <KeyRound className="w-3.5 h-3.5" />
                Подключить авто-поиск по всему Кинопоиску
              </div>
              <p className="text-[11px] text-zinc-400">
                Вставьте бесплатный ключ с kinopoiskapiunofficial.tech, чтобы искать любые редкие фильмы автоматически:
              </p>
              <div className="flex gap-1.5">
                <input
                  type="text"
                  value={kpKeyInput}
                  onChange={(e) => setKpKeyInput(e.target.value)}
                  placeholder="API ключ..."
                  className="flex-1 rounded-lg bg-zinc-900 border border-zinc-800 px-2.5 py-1.5 text-xs text-white"
                />
                <button
                  type="button"
                  onClick={async () => {
                    setKpKeyError(null)
                    try {
                      await api.saveKpKey(kpKeyInput, 'unofficial')
                      setKpConfigured(true)
                      await loadDeck(search)
                    } catch (err) {
                      setKpKeyError(err instanceof Error ? err.message : 'Ошибка ключа')
                    }
                  }}
                  className="px-3 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold"
                >
                  Сохранить
                </button>
              </div>
              {kpKeyError && <p className="text-[11px] text-rose-400">{kpKeyError}</p>}
            </div>
          )}

          <button
            type="button"
            onClick={() => {
              setSearch('')
              void loadDeck('')
            }}
            className="px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-semibold flex items-center gap-2"
          >
            <RotateCcw className="w-4 h-4" />
            Обновить колоду
          </button>
        </div>
      ) : (
        <AnimatePresence mode="wait">
          <motion.div
            key={currentMovie.id}
            drag="x"
            dragConstraints={{ left: 0, right: 0 }}
            dragElastic={0.45}
            onDragEnd={handleDragEnd}
            initial={{ scale: 0.96, opacity: 0 }}
            animate={{ scale: 1, opacity: 1 }}
            exit={{ opacity: 0, scale: 0.94 }}
            className="rounded-3xl border border-zinc-800 bg-zinc-900/90 p-4 shadow-2xl cursor-grab active:cursor-grabbing"
          >
            <MoviePosterArt movie={currentMovie} />

            <div className="mt-3.5 space-y-2.5">
              <div className="flex flex-wrap gap-1.5">
                {currentMovie.genres.map((g) => (
                  <span
                    key={g}
                    className="px-2 py-0.5 rounded-md bg-zinc-800 text-zinc-300 text-[11px] font-medium"
                  >
                    {g}
                  </span>
                ))}
              </div>

              <p className="text-xs sm:text-sm text-zinc-300 leading-relaxed line-clamp-3">
                {currentMovie.overview}
              </p>

              <div className="grid grid-cols-2 gap-2 pt-1 text-[11px] text-zinc-400">
                {currentMovie.directors.length > 0 && (
                  <div className="rounded-xl bg-zinc-950/70 border border-zinc-800/70 px-2.5 py-1.5">
                    <span className="text-zinc-500 block">Режиссер</span>
                    <span className="text-zinc-200 font-medium truncate block">
                      {currentMovie.directors.join(', ')}
                    </span>
                  </div>
                )}
                {currentMovie.cinematographers.length > 0 && (
                  <div className="rounded-xl bg-zinc-950/70 border border-zinc-800/70 px-2.5 py-1.5">
                    <span className="text-zinc-500 block">Оператор</span>
                    <span className="text-zinc-200 font-medium truncate block">
                      {currentMovie.cinematographers.join(', ')}
                    </span>
                  </div>
                )}
              </div>

              {currentMovie.cast_members.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                  <span className="text-[11px] text-zinc-500">В главных ролях:</span>
                  {currentMovie.cast_members.slice(0, 3).map((actor) => (
                    <span
                      key={actor}
                      className="px-2 py-0.5 rounded-md bg-zinc-950 border border-zinc-800 text-[11px] text-zinc-300"
                    >
                      🎭 {actor}
                    </span>
                  ))}
                </div>
              )}
            </div>

            {/* Шкала 1-10 прямо на том же экране */}
            <div className="mt-4 pt-3 border-t border-zinc-800">
              <div className="flex items-center justify-between text-[11px] text-zinc-400 mb-2">
                <span>Точная оценка (1–10)</span>
                <span className="text-zinc-500">Свайп: ← не зашло | → лайк</span>
              </div>
              <div className="grid grid-cols-10 gap-1">
                {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((num) => (
                  <button
                    key={num}
                    type="button"
                    onClick={() => void handleAction('watched', num >= 7 ? 'like' : 'dislike', num)}
                    className={`py-2 rounded-lg text-xs font-bold border transition ${
                      num >= 8
                        ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/25'
                        : num <= 4
                          ? 'bg-rose-500/10 border-rose-500/30 text-rose-300 hover:bg-rose-500/25'
                          : 'bg-zinc-950 border-zinc-800 text-zinc-200 hover:bg-zinc-800'
                    }`}
                  >
                    {num}
                  </button>
                ))}
              </div>
            </div>

            {/* Быстрые кнопки действий */}
            <div className="grid grid-cols-4 gap-2 mt-3">
              <button
                type="button"
                onClick={() => void handleAction('watched', 'dislike')}
                className="py-2.5 rounded-2xl bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/30 text-rose-300 flex flex-col items-center gap-1 text-[11px] font-semibold"
              >
                <ThumbsDown className="w-4 h-4" />
                Не зашло
              </button>
              <button
                type="button"
                onClick={() => void handleAction('not_watched')}
                className="py-2.5 rounded-2xl bg-zinc-800/80 hover:bg-zinc-700 border border-zinc-700 text-zinc-300 flex flex-col items-center gap-1 text-[11px] font-semibold"
              >
                <EyeOff className="w-4 h-4" />
                Не видел
              </button>
              <button
                type="button"
                onClick={() => void handleAction('watchlist')}
                className="py-2.5 rounded-2xl bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-300 flex flex-col items-center gap-1 text-[11px] font-semibold"
              >
                <Bookmark className="w-4 h-4" />
                Позже
              </button>
              <button
                type="button"
                onClick={() => void handleAction('watched', 'like')}
                className="py-2.5 rounded-2xl bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-300 flex flex-col items-center gap-1 text-[11px] font-semibold"
              >
                <ThumbsUp className="w-4 h-4" />
                Лайк
              </button>
            </div>
          </motion.div>
        </AnimatePresence>
      )}

      {criteriaPrompt && (
        <CriteriaSheet
          movie={criteriaPrompt.movie}
          score={criteriaPrompt.score}
          sentiment={criteriaPrompt.sentiment}
          onSave={(keys) => void handleSaveCriteria(keys)}
          onSkip={() => setCriteriaPrompt(null)}
        />
      )}

      {editingLast && lastRated && (
        <EditRatingModal
          movie={lastRated.movie}
          initialRating={lastRated.rating}
          onSaved={(updated) => {
            setLastRated({ movie: lastRated.movie, rating: updated })
            setEditingLast(false)
            showToast(`Оценка для «${lastRated.movie.title_ru}» обновлена`)
          }}
          onDeleted={() => {
            const restored = lastRated.movie
            setLastRated(null)
            setEditingLast(false)
            setDeck((prev) => [restored, ...prev])
            showToast(`«${restored.title_ru}» возвращен в колоду`)
          }}
          onClose={() => setEditingLast(false)}
        />
      )}
    </div>
  )
}
