import { useEffect, useState } from 'react'
import {
  AnimatePresence,
  motion,
  useMotionValue,
  useTransform,
  type PanInfo,
} from 'framer-motion'
import {
  Bookmark,
  EyeOff,
  KeyRound,
  Pencil,
  RotateCcw,
  Search,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  X,
} from 'lucide-react'
import { api } from '../api'
import { EditRatingModal } from '../components/EditRatingModal'
import { MoviePosterArt } from '../components/MoviePosterArt'
import type { Movie, UserRating } from '../types'

interface DeckCardProps {
  movie: Movie
  onAction: (
    status: 'watched' | 'watchlist' | 'not_watched',
    quickVerdict?: 'like' | 'dislike',
    score?: number
  ) => void
}

function DeckCard({ movie, onAction }: DeckCardProps) {
  const x = useMotionValue(0)
  const rotate = useTransform(x, [-260, 260], [-13, 13])
  const likeOpacity = useTransform(x, [40, 170], [0, 1])
  const nopeOpacity = useTransform(x, [-170, -40], [1, 0])

  const handleDragEnd = (_: unknown, info: PanInfo) => {
    if (info.offset.x > 110) {
      onAction('watched', 'like')
    } else if (info.offset.x < -110) {
      onAction('watched', 'dislike')
    } else if (info.offset.y < -110) {
      onAction('watchlist')
    }
  }

  return (
    <motion.div
      key={movie.id}
      drag
      dragConstraints={{ left: 0, right: 0, top: 0, bottom: 0 }}
      dragElastic={0.5}
      style={{ x, rotate }}
      onDragEnd={handleDragEnd}
      initial={{ scale: 0.94, opacity: 0, y: 24 }}
      animate={{ scale: 1, opacity: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.9, transition: { duration: 0.18 } }}
      transition={{ type: 'spring', stiffness: 260, damping: 26 }}
      className="relative rounded-[2rem] border border-white/10 bg-zinc-900/70 backdrop-blur-xl p-4 sm:p-6 shadow-2xl shadow-indigo-950/40 cursor-grab active:cursor-grabbing select-none"
    >
      {/* Подсказки при свайпе */}
      <motion.div
        style={{ opacity: likeOpacity }}
        className="pointer-events-none absolute top-8 left-6 z-20 rotate-[-14deg] px-5 py-2 rounded-xl border-2 border-emerald-400 text-emerald-300 font-black tracking-widest text-2xl"
      >
        ЛАЙК
      </motion.div>
      <motion.div
        style={{ opacity: nopeOpacity }}
        className="pointer-events-none absolute top-8 right-6 z-20 rotate-[14deg] px-5 py-2 rounded-xl border-2 border-rose-400 text-rose-300 font-black tracking-widest text-2xl"
      >
        НЕ ЗАШЛО
      </motion.div>

      {movie.recommended && (
        <motion.div
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          className="mb-4 inline-flex items-center gap-2 px-4 py-2 rounded-full bg-gradient-to-r from-indigo-500/25 to-pink-500/25 border border-indigo-400/40 text-indigo-200 text-sm sm:text-base font-bold"
        >
          <Sparkles className="w-4 h-4 sm:w-5 sm:h-5 text-pink-300" />
          Рекомендация нейросети для вас
        </motion.div>
      )}

      <MoviePosterArt movie={movie} large />

      <div className="mt-5 space-y-4">
        <div className="flex flex-wrap gap-2">
          {movie.genres.map((g) => (
            <span
              key={g}
              className="px-3 py-1.5 rounded-lg bg-white/[0.06] border border-white/10 text-zinc-200 text-xs sm:text-sm font-semibold"
            >
              {g}
            </span>
          ))}
        </div>

        <p className="text-base sm:text-lg text-zinc-300 leading-relaxed line-clamp-4">
          {movie.overview}
        </p>

        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
          {movie.directors.length > 0 && (
            <div className="rounded-xl bg-black/30 border border-white/5 px-4 py-3">
              <span className="text-[11px] sm:text-xs uppercase tracking-wide text-zinc-500 font-semibold block mb-1">
                Режиссёр
              </span>
              <span className="text-base sm:text-lg text-zinc-100 font-semibold break-words block">
                {movie.directors.join(', ')}
              </span>
            </div>
          )}
          {movie.cinematographers.length > 0 && (
            <div className="rounded-xl bg-black/30 border border-white/5 px-4 py-3">
              <span className="text-[11px] sm:text-xs uppercase tracking-wide text-zinc-500 font-semibold block mb-1">
                Оператор
              </span>
              <span className="text-base sm:text-lg text-zinc-100 font-semibold break-words block">
                {movie.cinematographers.join(', ')}
              </span>
            </div>
          )}
        </div>

        {movie.cast_members.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <span className="text-sm sm:text-base text-zinc-500 font-medium">В ролях:</span>
            {movie.cast_members.slice(0, 3).map((actor) => (
              <span
                key={actor}
                className="px-3 py-1 rounded-md bg-black/30 border border-white/5 text-sm sm:text-base text-zinc-300"
              >
                {actor}
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Шкала 1-10 прямо на карточке */}
      <div className="mt-5 pt-4 border-t border-white/10">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs sm:text-sm text-zinc-400 mb-2.5">
          <span className="font-semibold text-zinc-200">Точная оценка</span>
          <span className="text-zinc-500">Свайп: ← не зашло · → лайк</span>
        </div>
        <div className="grid grid-cols-5 sm:grid-cols-10 gap-1.5">
          {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((num) => (
            <motion.button
              key={num}
              type="button"
              whileTap={{ scale: 0.88 }}
              whileHover={{ y: -2 }}
              onClick={() =>
                onAction('watched', num >= 7 ? 'like' : 'dislike', num)
              }
              className={`py-3.5 rounded-xl text-base sm:text-lg font-black border transition ${
                num >= 8
                  ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/25'
                  : num <= 4
                    ? 'bg-rose-500/10 border-rose-500/30 text-rose-300 hover:bg-rose-500/25'
                    : 'bg-black/30 border-white/10 text-zinc-200 hover:bg-white/10'
              }`}
            >
              {num}
            </motion.button>
          ))}
        </div>
      </div>

      {/* Быстрые действия */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 mt-4">
        {[
          {
            label: 'Не зашло',
            icon: ThumbsDown,
            onClick: () => onAction('watched', 'dislike'),
            className:
              'bg-rose-500/15 hover:bg-rose-500/25 border-rose-500/30 text-rose-300',
          },
          {
            label: 'Не видел',
            icon: EyeOff,
            onClick: () => onAction('not_watched'),
            className:
              'bg-white/5 hover:bg-white/10 border-white/10 text-zinc-300',
          },
          {
            label: 'Позже',
            icon: Bookmark,
            onClick: () => onAction('watchlist'),
            className:
              'bg-amber-500/15 hover:bg-amber-500/25 border-amber-500/30 text-amber-300',
          },
          {
            label: 'Лайк',
            icon: ThumbsUp,
            onClick: () => onAction('watched', 'like'),
            className:
              'bg-emerald-500/15 hover:bg-emerald-500/25 border-emerald-500/30 text-emerald-300',
          },
        ].map((action) => {
          const Icon = action.icon
          return (
            <motion.button
              key={action.label}
              type="button"
              whileTap={{ scale: 0.92 }}
              onClick={action.onClick}
              className={`py-3.5 rounded-2xl border flex flex-col items-center gap-1.5 text-xs sm:text-sm font-bold ${action.className}`}
            >
              <Icon className="w-5 h-5" />
              {action.label}
            </motion.button>
          )
        })}
      </div>
    </motion.div>
  )
}

export function SwipeDeckPage() {
  const [deck, setDeck] = useState<Movie[]>([])
  const [loading, setLoading] = useState(true)
  const [search, setSearch] = useState('')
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

      if (status === 'watchlist') {
        showToast(`«${movie.title_ru}» добавлен в «Буду смотреть»`)
      } else if (status === 'not_watched') {
        showToast(`Отмечено: ещё не смотрел «${movie.title_ru}»`)
      } else if (score != null) {
        showToast(`Оценка ${score}/10 для «${movie.title_ru}» сохранена`)
      } else {
        showToast(
          quickVerdict === 'like'
            ? `👍 «${movie.title_ru}» понравился`
            : `👎 «${movie.title_ru}» не зашёл`
        )
      }
    } catch {
      setDeck((prev) => [movie, ...prev])
      showToast('Не удалось сохранить оценку')
    }

    if (deck.length <= 3) {
      void loadDeck(search)
    }
  }

  return (
    <div className="max-w-2xl mx-auto px-3 sm:px-4 pb-24 pt-4">
      <motion.div
        initial={{ opacity: 0, y: -10 }}
        animate={{ opacity: 1, y: 0 }}
        className="mb-4"
      >
        <h1 className="text-3xl sm:text-4xl font-black tracking-tight text-gradient">
          Что уже видел?
        </h1>
        <p className="text-sm sm:text-base text-zinc-400 mt-1.5">
          Свайпайте, ставьте оценки — и нейросеть начнёт понимать ваш вкус.
        </p>
      </motion.div>

      {/* Быстрый поиск конкретного фильма */}
      <form
        onSubmit={(e) => {
          e.preventDefault()
          void loadDeck(search)
        }}
        className="flex items-center gap-2 mb-4"
      >
        <div className="relative flex-1 group">
          <Search className="w-5 h-5 text-zinc-500 absolute left-3.5 top-1/2 -translate-y-1/2 group-focus-within:text-indigo-300 transition" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Фильм, актёр, режиссёр или «советские комедии»..."
            className="w-full rounded-2xl bg-white/[0.04] border border-white/10 pl-11 pr-10 py-3.5 text-base text-white placeholder:text-zinc-500 focus:outline-none focus:border-indigo-400/70 focus:bg-white/[0.07] transition"
          />
          {search && (
            <button
              type="button"
              onClick={() => {
                setSearch('')
                void loadDeck('')
              }}
              className="absolute right-3 top-1/2 -translate-y-1/2 text-zinc-500 hover:text-zinc-200"
              title="Очистить"
            >
              <X className="w-5 h-5" />
            </button>
          )}
        </div>
        <motion.button
          whileTap={{ scale: 0.95 }}
          type="submit"
          className="px-5 py-3.5 rounded-2xl bg-gradient-to-r from-indigo-600 to-violet-600 hover:from-indigo-500 hover:to-violet-500 text-white text-sm font-bold shadow-lg shadow-indigo-600/25"
        >
          Найти
        </motion.button>
      </form>

      <AnimatePresence>
        {toast && (
          <motion.div
            initial={{ opacity: 0, y: -8 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -8 }}
            className="mb-3 px-4 py-3 rounded-2xl bg-indigo-500/15 border border-indigo-400/30 text-indigo-100 text-sm text-center font-medium backdrop-blur"
          >
            {toast}
          </motion.div>
        )}
      </AnimatePresence>

      {lastRated && (
        <div className="mb-3 flex items-center justify-between gap-3 px-4 py-2.5 rounded-2xl bg-white/[0.04] border border-white/10 text-sm">
          <span className="text-zinc-400 truncate">
            Последний: <span className="text-zinc-100 font-semibold">{lastRated.movie.title_ru}</span>
          </span>
          <button
            type="button"
            onClick={() => setEditingLast(true)}
            className="shrink-0 px-3 py-1.5 rounded-lg bg-white/10 hover:bg-white/15 text-indigo-200 font-semibold flex items-center gap-1.5"
          >
            <Pencil className="w-4 h-4" />
            Изменить
          </button>
        </div>
      )}

      {loading && !currentMovie ? (
        <div className="h-[560px] rounded-[2rem] border border-white/10 bg-white/[0.03] animate-pulse flex items-center justify-center text-zinc-500 text-base">
          Загружаем фильмы...
        </div>
      ) : !currentMovie ? (
        <motion.div
          initial={{ opacity: 0, scale: 0.97 }}
          animate={{ opacity: 1, scale: 1 }}
          className="glass-card p-7 flex flex-col items-center justify-center text-center space-y-4"
        >
          <div className="w-16 h-16 rounded-3xl bg-gradient-to-br from-indigo-500/30 to-pink-500/30 border border-white/10 flex items-center justify-center">
            <Sparkles className="w-7 h-7 text-indigo-300" />
          </div>
          <p className="text-xl sm:text-2xl font-extrabold text-white">
            {search.trim()
              ? `По запросу «${search}» ничего не найдено`
              : 'В этой колоде все фильмы размечены!'}
          </p>
          <p className="text-sm sm:text-base text-zinc-400 max-w-md">
            {search.trim()
              ? 'Возможно, фильм уже есть в вашей коллекции, либо его пока нет в локальной базе.'
              : 'Сбросьте поиск или загляните в «Подобрать» — нейросеть уже готова советовать.'}
          </p>

          {search.trim() && !kpConfigured && (
            <div className="w-full max-w-md rounded-2xl bg-black/30 border border-white/10 p-4 text-left space-y-2">
              <div className="text-sm font-semibold text-indigo-300 flex items-center gap-1.5">
                <KeyRound className="w-4 h-4" />
                Подключить авто-поиск по Кинопоиску
              </div>
              <p className="text-xs text-zinc-400">
                Вставьте бесплатный ключ с kinopoiskapiunofficial.tech, чтобы
                находить редкие фильмы автоматически.
              </p>
              <div className="flex gap-1.5">
                <input
                  type="text"
                  value={kpKeyInput}
                  onChange={(e) => setKpKeyInput(e.target.value)}
                  placeholder="API ключ..."
                  className="flex-1 rounded-xl bg-white/5 border border-white/10 px-3 py-2.5 text-sm text-white"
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
                  className="px-4 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-semibold"
                >
                  Сохранить
                </button>
              </div>
              {kpKeyError && <p className="text-xs text-rose-400">{kpKeyError}</p>}
            </div>
          )}

          <button
            type="button"
            onClick={() => {
              setSearch('')
              void loadDeck('')
            }}
            className="px-6 py-3.5 rounded-2xl bg-gradient-to-r from-indigo-600 to-violet-600 hover:from-indigo-500 hover:to-violet-500 text-white text-base font-bold flex items-center gap-2 shadow-lg shadow-indigo-600/25"
          >
            <RotateCcw className="w-4 h-4" />
            Обновить колоду
          </button>
        </motion.div>
      ) : (
        <AnimatePresence mode="popLayout">
          <DeckCard
            key={currentMovie.id}
            movie={currentMovie}
            onAction={handleAction}
          />
        </AnimatePresence>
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
            showToast(`«${restored.title_ru}» возвращён в колоду`)
          }}
          onClose={() => setEditingLast(false)}
        />
      )}
    </div>
  )
}
