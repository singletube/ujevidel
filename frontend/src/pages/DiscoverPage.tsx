import { useEffect, useState } from 'react'
import { motion } from 'framer-motion'
import { Bookmark, Check, Crown, Sparkles, SlidersHorizontal } from 'lucide-react'
import { api, ApiError } from '../api'
import { EditRatingModal } from '../components/EditRatingModal'
import { MoviePosterArt } from '../components/MoviePosterArt'
import type { Movie, RecommendationItem } from '../types'

const VIBE_PRESETS = [
  'новогодний и уютный',
  'осенний, мрачный детектив',
  'неонуар и саундтрек',
  'космос и философия',
  'психологический триллер с твистом',
  'советская комедия',
  'российское кино',
]

interface DiscoverPageProps {
  onOpenSubscription?: () => void
}

export function DiscoverPage({ onOpenSubscription }: DiscoverPageProps) {
  const [query, setQuery] = useState('')
  const [minKp, setMinKp] = useState('')
  const [minImdb, setMinImdb] = useState('')
  const [genre, setGenre] = useState('')
  const [showFilters, setShowFilters] = useState(false)
  const [items, setItems] = useState<RecommendationItem[]>([])
  const [loading, setLoading] = useState(true)
  const [needsSubscription, setNeedsSubscription] = useState(false)
  const [actionedIds, setActionedIds] = useState<Record<number, string>>({})
  const [ratingMovie, setRatingMovie] = useState<Movie | null>(null)

  const fetchRecs = async (customQuery = query) => {
    setLoading(true)
    try {
      const res = await api.getPersonalRecommendations({
        q: customQuery,
        min_kp: minKp,
        min_imdb: minImdb,
        genre,
        limit: 15,
      })
      setItems(res)
      setNeedsSubscription(false)
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setNeedsSubscription(true)
        setItems([])
      }
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    void fetchRecs('')
  }, [])

  const quickMark = async (movieId: number, status: 'watchlist' | 'watched') => {
    await api.rateMovie(movieId, {
      status,
      quick_verdict: status === 'watched' ? 'like' : null,
    })
    setActionedIds((prev) => ({
      ...prev,
      [movieId]: status === 'watchlist' ? 'В «Буду смотреть»' : 'Отмечено просмотренным',
    }))
  }

  if (needsSubscription) {
    return (
      <div className="max-w-2xl mx-auto px-3 pb-24 pt-3">
        <div className="rounded-3xl border border-amber-500/30 bg-gradient-to-br from-amber-500/10 via-zinc-900 to-indigo-950/30 p-6 text-center space-y-3">
          <div className="w-14 h-14 mx-auto rounded-2xl bg-gradient-to-br from-amber-400 to-pink-500 flex items-center justify-center shadow-lg shadow-amber-500/20">
            <Crown className="w-7 h-7 text-white" />
          </div>
          <h2 className="text-lg font-bold text-white">
            Умный подбор — по подписке
          </h2>
          <p className="text-sm text-zinc-400 max-w-md mx-auto">
            Вайб-поиск и персональные рекомендации открываются с активной
            подпиской. Оценки, колода и «Братва» остаются бесплатными.
          </p>
          <button
            type="button"
            onClick={onOpenSubscription}
            className="px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-semibold"
          >
            Открыть подписку
          </button>
          <p className="text-[11px] text-zinc-500">
            Код активации вводится в профиле — на час, день, неделю, месяц,
            3 месяца или год.
          </p>
        </div>
      </div>
    )
  }

  return (
    <motion.div
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.4, ease: 'easeOut' }}
      className="max-w-3xl mx-auto px-3 pb-24 pt-4 space-y-4"
    >
      <div className="glass-card p-4 sm:p-5 space-y-3">
        <div className="flex items-center justify-between">
          <div>
            <h2 className="text-xl sm:text-2xl font-black tracking-tight text-gradient flex items-center gap-2">
              <Sparkles className="w-5 h-5 text-indigo-300" />
              Подбор по вайбу и вкусу
            </h2>
            <p className="text-xs text-zinc-400 mt-0.5">
              Опишите настроение или попросите «советскую комедию».
            </p>
          </div>
          <button
            type="button"
            onClick={() => setShowFilters((v) => !v)}
            className="p-2.5 rounded-xl bg-white/5 hover:bg-white/10 border border-white/10 text-zinc-300"
            title="Фильтры"
          >
            <SlidersHorizontal className="w-4 h-4" />
          </button>
        </div>

        <form
          onSubmit={(e) => {
            e.preventDefault()
            void fetchRecs(query)
          }}
          className="flex gap-2"
        >
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Например: осенний, мрачный, дождь..."
            className="flex-1 rounded-xl bg-black/30 border border-white/10 px-3.5 py-3 text-sm text-white placeholder:text-zinc-500 focus:outline-none focus:border-indigo-400/70 transition"
          />
          <motion.button
            whileTap={{ scale: 0.95 }}
            type="submit"
            className="px-4 py-3 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 hover:from-indigo-500 hover:to-violet-500 text-white text-sm font-bold shadow-lg shadow-indigo-600/25"
          >
            Подобрать
          </motion.button>
        </form>

        <div className="flex gap-1.5 overflow-x-auto no-scrollbar pb-1">
          {VIBE_PRESETS.map((preset) => (
            <button
              key={preset}
              type="button"
              onClick={() => {
                setQuery(preset)
                void fetchRecs(preset)
              }}
              className="shrink-0 px-3 py-1.5 rounded-full bg-white/[0.04] border border-white/10 hover:border-indigo-400/60 hover:bg-white/[0.08] text-xs text-zinc-300 transition"
            >
              {preset}
            </button>
          ))}
        </div>

        {showFilters && (
          <div className="grid grid-cols-3 gap-2 pt-2 border-t border-zinc-800">
            <input
              type="number"
              step="0.1"
              min="0"
              max="10"
              value={minKp}
              onChange={(e) => setMinKp(e.target.value)}
              placeholder="КП от (напр. 7.5)"
              className="rounded-xl bg-zinc-950 border border-zinc-800 px-2.5 py-2 text-xs text-white"
            />
            <input
              type="number"
              step="0.1"
              min="0"
              max="10"
              value={minImdb}
              onChange={(e) => setMinImdb(e.target.value)}
              placeholder="IMDb от (напр. 7.5)"
              className="rounded-xl bg-zinc-950 border border-zinc-800 px-2.5 py-2 text-xs text-white"
            />
            <input
              type="text"
              value={genre}
              onChange={(e) => setGenre(e.target.value)}
              placeholder="Жанр (Детектив)"
              className="rounded-xl bg-zinc-950 border border-zinc-800 px-2.5 py-2 text-xs text-white"
            />
          </div>
        )}
      </div>

      {loading ? (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-52 rounded-3xl bg-zinc-900/50 border border-zinc-800 animate-pulse" />
          ))}
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-3xl border border-zinc-800 bg-zinc-900/60 p-8 text-center text-zinc-400 text-sm">
          Подходящих непросмотренных фильмов не найдено. Попробуйте ослабить фильтры.
        </div>
      ) : (
        <div className="space-y-4">
          {/* Самый рекомендуемый фильм (Hero-карточка) */}
          {(() => {
            const top = items[0]
            const topPct = Math.min(99, Math.max(45, Math.round(top.match_score * 100)))
            const topStatus = actionedIds[top.movie.id]
            return (
              <motion.div
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.5, ease: 'easeOut' }}
                className="relative overflow-hidden rounded-[2rem] border border-indigo-400/30 bg-gradient-to-br from-indigo-950/70 via-zinc-900 to-zinc-900 p-4 sm:p-5 space-y-3 shadow-2xl shadow-indigo-950/40"
              >
                <div className="absolute -top-24 -right-20 w-64 h-64 rounded-full bg-indigo-500/25 blur-3xl pointer-events-none" />
                <div className="flex items-center justify-between gap-2 relative">
                  <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-indigo-500/20 border border-indigo-400/40 text-indigo-200 text-xs font-bold">
                    🏆 Самый рекомендуемый фильм для вас
                  </span>
                  <div className="flex items-center gap-2">
                    <span className="px-2.5 py-1 rounded-full bg-emerald-500/15 border border-emerald-500/30 text-emerald-300 text-xs font-bold">
                      Совпадение {topPct}%
                    </span>
                    {top.favorite_actor_hits > 0 && (
                      <span className="px-2 py-1 rounded-full bg-rose-500/15 border border-rose-500/30 text-rose-300 text-[11px] font-bold">
                        ❤️ Любимый актер
                      </span>
                    )}
                    <span className="text-[11px] text-zinc-400 hidden sm:inline">
                      Нейросеть {Math.round(top.neural_score * 100)}%
                    </span>
                  </div>
                </div>

                <MoviePosterArt movie={top.movie} />

                <div className="flex flex-wrap gap-1.5">
                  {top.reasons.map((r) => (
                    <span
                      key={r}
                      className="px-2.5 py-1 rounded-lg bg-emerald-500/10 border border-emerald-500/25 text-emerald-300 text-xs font-medium"
                    >
                      {r}
                    </span>
                  ))}
                </div>

                {top.movie.cast_members.length > 0 && (
                  <div className="flex flex-wrap items-center gap-1.5">
                    <span className="text-xs text-zinc-500">В главных ролях:</span>
                    {top.movie.cast_members.slice(0, 3).map((actor) => (
                      <span
                        key={actor}
                        className="px-2 py-0.5 rounded-md bg-zinc-950 border border-zinc-800 text-xs text-zinc-200"
                      >
                        🎭 {actor}
                      </span>
                    ))}
                  </div>
                )}

                {top.movie.overview && (
                  <p className="text-xs sm:text-sm text-zinc-300 leading-relaxed">
                    {top.movie.overview}
                  </p>
                )}

                {topStatus ? (
                  <div className="py-2.5 rounded-xl bg-zinc-800/80 text-center text-xs font-medium text-emerald-300">
                    {topStatus}
                  </div>
                ) : (
                  <div className="grid grid-cols-2 gap-2.5 pt-1">
                    <button
                      type="button"
                      onClick={() => void quickMark(top.movie.id, 'watchlist')}
                      className="py-2.5 rounded-xl bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-300 text-xs sm:text-sm font-semibold flex items-center justify-center gap-1.5"
                    >
                      <Bookmark className="w-4 h-4" />
                      Хочу глянуть
                    </button>
                    <button
                      type="button"
                      onClick={() => setRatingMovie(top.movie)}
                      className="py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs sm:text-sm font-semibold flex items-center justify-center gap-1.5"
                    >
                      <Check className="w-4 h-4" />
                      Оценить
                    </button>
                  </div>
                )}
              </motion.div>
            )
          })()}

          {items.length > 1 && (
            <div className="grid sm:grid-cols-2 gap-4">
              {items.slice(1).map((item, idx) => {
                const pct = Math.min(99, Math.max(45, Math.round(item.match_score * 100)))
                const statusText = actionedIds[item.movie.id]

                return (
                  <motion.div
                    key={item.movie.id}
                    initial={{ opacity: 0, y: 18 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: Math.min(idx * 0.06, 0.4), duration: 0.4 }}
                    whileHover={{ y: -4 }}
                    className="glass-card p-3.5 flex flex-col justify-between gap-3"
                  >
                    <div className="space-y-3">
                      <MoviePosterArt movie={item.movie} />

                      <div className="flex items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="px-2.5 py-1 rounded-full bg-indigo-500/15 border border-indigo-500/30 text-indigo-300 text-xs font-bold">
                            Совпадение {pct}%
                          </span>
                          {item.favorite_actor_hits > 0 && (
                            <span className="px-2 py-1 rounded-full bg-rose-500/15 border border-rose-500/30 text-rose-300 text-[10px] font-bold">
                              ❤️ Любимый актер
                            </span>
                          )}
                        </div>
                        <span className="text-[11px] text-zinc-500">
                          Нейросеть {Math.round(item.neural_score * 100)}%
                        </span>
                      </div>

                      <div className="flex flex-wrap gap-1.5">
                        {item.reasons.map((r) => (
                          <span
                            key={r}
                            className="px-2 py-0.5 rounded-md bg-emerald-500/10 border border-emerald-500/20 text-emerald-300 text-[11px]"
                          >
                            {r}
                          </span>
                        ))}
                      </div>

                      {item.movie.cast_members.length > 0 && (
                        <p className="text-[11px] text-zinc-400 truncate">
                          🎭 {item.movie.cast_members.slice(0, 3).join(', ')}
                        </p>
                      )}

                      <p className="text-xs text-zinc-400 line-clamp-3">{item.movie.overview}</p>
                    </div>

                    {statusText ? (
                      <div className="py-2 rounded-xl bg-zinc-800/80 text-center text-xs font-medium text-emerald-300">
                        {statusText}
                      </div>
                    ) : (
                      <div className="grid grid-cols-2 gap-2 pt-1">
                        <button
                          type="button"
                          onClick={() => void quickMark(item.movie.id, 'watchlist')}
                          className="py-2 rounded-xl bg-amber-500/15 hover:bg-amber-500/25 border border-amber-500/30 text-amber-300 text-xs font-semibold flex items-center justify-center gap-1"
                        >
                          <Bookmark className="w-3.5 h-3.5" />
                          Хочу глянуть
                        </button>
                        <button
                          type="button"
                          onClick={() => setRatingMovie(item.movie)}
                          className="py-2 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-zinc-200 text-xs font-semibold flex items-center justify-center gap-1"
                        >
                          <Check className="w-3.5 h-3.5" />
                          Оценить
                        </button>
                      </div>
                    )}
                  </motion.div>
                )
              })}
            </div>
          )}
        </div>
      )}

      {ratingMovie && (
        <EditRatingModal
          movie={ratingMovie}
          onSaved={(rating) => {
            setActionedIds((prev) => ({
              ...prev,
              [ratingMovie.id]:
                rating.score != null
                  ? `Оценено: ${rating.score}/10`
                  : 'Оценка сохранена',
            }))
            setRatingMovie(null)
          }}
          onClose={() => setRatingMovie(null)}
        />
      )}
    </motion.div>
  )
}
