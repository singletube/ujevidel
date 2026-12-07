import { useEffect, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  Bookmark,
  EyeOff,
  KeyRound,
  Pencil,
  RefreshCw,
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

// Сколько держим вспышку оценки, прежде чем убрать карточку.
const BURST_MS = 950

interface DeckCardProps {
  movie: Movie
  onAction: (
    status: 'watched' | 'watchlist' | 'not_watched',
    quickVerdict?: 'like' | 'dislike',
    score?: number
  ) => void
}

/** Яркая вспышка с крупной цифрой после оценки. */
function ScoreBurst({ score }: { score: number }) {
  const isPair = score === 6 || score === 7
  const label = isPair ? '67' : String(score)
  const theme =
    score === 10
      ? {
          text: 'from-amber-100 via-yellow-300 to-orange-500',
          ring: 'border-amber-300/70',
          glow: 'bg-amber-400/30',
          caption: 'Шедевр!',
        }
      : score >= 8
        ? {
            text: 'from-lime-100 via-emerald-300 to-teal-400',
            ring: 'border-emerald-300/70',
            glow: 'bg-emerald-400/25',
            caption: 'Отлично!',
          }
        : isPair
          ? {
              text: 'from-emerald-100 via-teal-300 to-sky-400',
              ring: 'border-sky-300/70',
              glow: 'bg-sky-400/25',
              caption: 'Крепкое кино',
            }
          : score >= 4
            ? {
                text: 'from-amber-100 via-orange-300 to-amber-500',
                ring: 'border-amber-400/70',
                glow: 'bg-amber-500/25',
                caption: 'Ниже среднего',
              }
            : score === 1
              ? {
                  text: 'from-rose-200 via-red-400 to-rose-600',
                  ring: 'border-rose-400/70',
                  glow: 'bg-rose-500/30',
                  caption: 'Совсем не то',
                }
              : {
                  text: 'from-rose-200 via-pink-400 to-rose-600',
                  ring: 'border-rose-400/70',
                  glow: 'bg-rose-500/25',
                  caption: 'Не зашло',
                }

  return (
    <motion.div
      initial={{ opacity: 0 }}
      animate={{ opacity: 1 }}
      exit={{ opacity: 0 }}
      transition={{ duration: 0.18 }}
      className="absolute inset-0 z-30 flex items-center justify-center overflow-hidden rounded-[2rem] bg-zinc-950/80 backdrop-blur-md"
    >
      {(score === 10 || isPair) && (
        <motion.div
          aria-hidden
          animate={{ rotate: 360 }}
          transition={{ duration: 1.1, repeat: Infinity, ease: 'linear' }}
          className="absolute h-[26rem] w-[26rem] rounded-full opacity-70"
          style={{
            background: isPair
              ? 'conic-gradient(from 0deg, transparent 0 14deg, rgba(52,211,153,0.28) 14deg 20deg, transparent 20deg 34deg, transparent 34deg 48deg, rgba(56,189,248,0.28) 48deg 54deg, transparent 54deg 68deg)'
              : 'conic-gradient(from 0deg, transparent 0 12deg, rgba(251,191,36,0.35) 12deg 18deg, transparent 18deg 30deg)',
          }}
        />
      )}

      <motion.div
        initial={{ scale: 0.25, opacity: 0.9 }}
        animate={{ scale: 2.4, opacity: 0 }}
        transition={{ duration: 0.9, ease: 'easeOut' }}
        className={`absolute h-40 w-40 rounded-full blur-2xl ${theme.glow}`}
      />
      <motion.div
        initial={{ scale: 0.35, opacity: 1 }}
        animate={{ scale: 1.9, opacity: 0 }}
        transition={{ duration: 0.85, ease: 'easeOut' }}
        className={`absolute h-48 w-48 rounded-full border-2 ${theme.ring}`}
      />

      <div className="relative flex flex-col items-center gap-1">
        <motion.div
          initial={{ scale: 0.2, rotate: -18, y: 28 }}
          animate={
            score === 1
              ? {
                  scale: [0.4, 1.05, 0.98, 1],
                  rotate: [0, -5, 5, -3, 0],
                  y: 0,
                }
              : { scale: [0.2, 1.14, 1], rotate: 0, y: 0 }
          }
          transition={
            score === 1
              ? { duration: 0.7, times: [0, 0.35, 0.55, 0.75, 1] }
              : { type: 'spring', stiffness: 320, damping: 15 }
          }
          className={`text-[8.5rem] font-black leading-none sm:text-[10rem] bg-gradient-to-br ${theme.text} bg-clip-text text-transparent drop-shadow-[0_0_38px_rgba(255,255,255,0.35)]`}
        >
          {label}
        </motion.div>

        <motion.div
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ delay: 0.2 }}
          className="text-xs font-bold uppercase tracking-[0.4em] text-white/80 sm:text-sm"
        >
          {theme.caption}
        </motion.div>
      </div>

      {score === 10 && (
        <>
          {[0, 60, 120, 180, 240, 300].map((angle) => (
            <motion.span
              key={angle}
              initial={{ opacity: 0, scale: 0 }}
              animate={{ opacity: [0, 1, 0], scale: [0, 1, 0.4] }}
              transition={{ duration: 0.9, delay: 0.1 + angle / 900 }}
              className="absolute"
              style={{ rotate: angle }}
            >
              <span
                className="block text-2xl"
                style={{ transform: 'translateY(-8.5rem)' }}
              >
                ✨
              </span>
            </motion.span>
          ))}
        </>
      )}
    </motion.div>
  )
}

function DeckCard({ movie, onAction }: DeckCardProps) {
  const [burst, setBurst] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const timerRef = useRef<number | null>(null)

  useEffect(
    () => () => {
      if (timerRef.current !== null) window.clearTimeout(timerRef.current)
    },
    []
  )

  const triggerScore = (score: number) => {
    if (busy) return
    setBusy(true)
    setBurst(score)
    timerRef.current = window.setTimeout(() => {
      onAction('watched', score >= 7 ? 'like' : 'dislike', score)
    }, BURST_MS)
  }

  const triggerAction = (
    status: 'watched' | 'watchlist' | 'not_watched',
    verdict?: 'like' | 'dislike'
  ) => {
    if (busy) return
    setBusy(true)
    onAction(status, verdict)
  }

  return (
    <motion.div
      key={movie.id}
      initial={{ scale: 0.94, opacity: 0, y: 24 }}
      animate={{ scale: 1, opacity: 1, y: 0 }}
      exit={{ opacity: 0, scale: 0.9, transition: { duration: 0.18 } }}
      transition={{ type: 'spring', stiffness: 260, damping: 26 }}
      className="relative flex flex-col min-h-0 max-h-[calc(100dvh-21rem)] sm:max-h-[calc(100dvh-18rem)] rounded-[2rem] border border-white/10 bg-zinc-900/70 backdrop-blur-xl p-4 sm:p-5 shadow-2xl shadow-indigo-950/40 select-none overflow-hidden"
    >
      {movie.recommended && (
        <motion.div
          initial={{ opacity: 0, y: -8 }}
          animate={{ opacity: 1, y: 0 }}
          className="shrink-0 mb-3 inline-flex items-center gap-2 px-4 py-2 rounded-full bg-gradient-to-r from-indigo-500/25 to-pink-500/25 border border-indigo-400/40 text-indigo-200 text-sm sm:text-base font-bold"
        >
          <Sparkles className="w-4 h-4 sm:w-5 sm:h-5 text-pink-300" />
          Рекомендация нейросети для вас
        </motion.div>
      )}

      {/* Прокручиваемая содержательная часть: не даёт карточке вылезти за экран */}
      <div className="flex-1 min-h-0 overflow-y-auto overscroll-contain pr-1 -mr-1">
        <div className="grid gap-4 lg:grid-cols-[260px_minmax(0,1fr)] lg:gap-6">
          <div className="lg:self-start">
            <div className="lg:hidden">
              <MoviePosterArt movie={movie} large />
            </div>
            <div className="hidden lg:block">
              <MoviePosterArt movie={movie} posterOnly />
            </div>
          </div>

          <div className="space-y-4 min-w-0">
            {/* На широком экране заголовок и рейтинги уходят в правую колонку */}
            <div className="hidden lg:block">
              <h2 className="text-3xl font-extrabold text-white leading-tight break-words drop-shadow">
                {movie.title_ru}
              </h2>
              <p className="text-base text-zinc-400 mt-1 truncate">
                {movie.title_orig}
              </p>
              <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-base text-zinc-400 mt-2">
                <span className="font-semibold text-zinc-200">
                  {movie.release_year}
                  {movie.runtime_minutes ? ` • ${movie.runtime_minutes} мин` : ''}
                </span>
                {movie.countries.length > 0 && (
                  <span>{movie.countries.join(', ')}</span>
                )}
              </div>
              {(movie.kp_rating != null || movie.imdb_rating != null) && (
                <div className="mt-3 grid grid-cols-2 gap-2.5 max-w-sm">
                  {movie.kp_rating != null && (
                    <div className="rounded-xl bg-orange-500/10 border border-orange-500/30 px-3.5 py-2.5">
                      <div className="text-xs uppercase tracking-wide text-orange-300/80 font-bold">
                        Кинопоиск
                      </div>
                      <div className="text-3xl font-black text-orange-200 leading-none mt-1">
                        {movie.kp_rating.toFixed(1)}
                      </div>
                    </div>
                  )}
                  {movie.imdb_rating != null && (
                    <div className="rounded-xl bg-amber-400/10 border border-amber-400/30 px-3.5 py-2.5">
                      <div className="text-xs uppercase tracking-wide text-amber-300/80 font-bold">
                        IMDb
                      </div>
                      <div className="text-3xl font-black text-amber-200 leading-none mt-1">
                        {movie.imdb_rating.toFixed(1)}
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>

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

            <p className="text-base sm:text-lg text-zinc-300 leading-relaxed line-clamp-4 lg:line-clamp-5">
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
                {movie.cast_members.slice(0, 4).map((actor) => (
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
        </div>
      </div>

      {/* Нижний блок всегда на виду: оценка и быстрые действия */}
      <div className="shrink-0 mt-3 pt-3 border-t border-white/10">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs sm:text-sm text-zinc-400 mb-2.5">
          <span className="font-semibold text-zinc-200">Точная оценка</span>
          <span className="text-zinc-500">
            {burst !== null ? 'Записываем…' : '1–10 · 6 и 7 покажут «67»'}
          </span>
        </div>
        <div className="grid grid-cols-5 sm:grid-cols-10 gap-1.5">
          {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((num) => (
            <motion.button
              key={num}
              type="button"
              disabled={busy}
              whileTap={{ scale: 0.88 }}
              whileHover={{ y: -2 }}
              onClick={() => triggerScore(num)}
              className={`py-2.5 sm:py-3.5 rounded-xl text-base sm:text-lg font-black border transition disabled:opacity-50 ${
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

        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 sm:gap-2.5 mt-3">
          {[
            {
              label: 'Не зашло',
              icon: ThumbsDown,
              onClick: () => triggerAction('watched', 'dislike'),
              className:
                'bg-rose-500/15 hover:bg-rose-500/25 border-rose-500/30 text-rose-300',
            },
            {
              label: 'Не видел',
              icon: EyeOff,
              onClick: () => triggerAction('not_watched'),
              className:
                'bg-white/5 hover:bg-white/10 border-white/10 text-zinc-300',
            },
            {
              label: 'Позже',
              icon: Bookmark,
              onClick: () => triggerAction('watchlist'),
              className:
                'bg-amber-500/15 hover:bg-amber-500/25 border-amber-500/30 text-amber-300',
            },
            {
              label: 'Лайк',
              icon: ThumbsUp,
              onClick: () => triggerAction('watched', 'like'),
              className:
                'bg-emerald-500/15 hover:bg-emerald-500/25 border-emerald-500/30 text-emerald-300',
            },
          ].map((action) => {
            const Icon = action.icon
            return (
              <motion.button
                key={action.label}
                type="button"
                disabled={busy}
                whileTap={{ scale: 0.92 }}
                onClick={action.onClick}
                className={`py-2.5 sm:py-3 rounded-2xl border flex flex-row sm:flex-col items-center justify-center gap-2 sm:gap-1.5 text-xs sm:text-sm font-bold disabled:opacity-50 ${action.className}`}
              >
                <Icon className="w-4 h-4 sm:w-5 sm:h-5" />
                {action.label}
              </motion.button>
            )
          })}
        </div>
      </div>

      <AnimatePresence>
        {burst !== null && <ScoreBurst score={burst} />}
      </AnimatePresence>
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
  const toastTimerRef = useRef<number | null>(null)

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
    return () => {
      if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current)
    }
  }, [])

  const currentMovie = deck[0] ?? null

  const showToast = (msg: string) => {
    setToast(msg)
    if (toastTimerRef.current !== null) window.clearTimeout(toastTimerRef.current)
    toastTimerRef.current = window.setTimeout(() => setToast(null), 2200)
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
    <div className="max-w-5xl mx-auto px-3 sm:px-4 pb-24 pt-3">
      <div className="flex flex-col lg:flex-row lg:items-end lg:justify-between gap-3 lg:gap-6 mb-3">
        <motion.div
          initial={{ opacity: 0, y: -10 }}
          animate={{ opacity: 1, y: 0 }}
          className="min-w-0"
        >
          <h1 className="text-3xl sm:text-4xl font-black tracking-tight text-gradient">
            Что уже видел?
          </h1>
          <p className="text-sm sm:text-base text-zinc-400 mt-1.5">
            Ставьте оценки — и нейросеть начнёт понимать ваш вкус.
          </p>
        </motion.div>

        {/* Поиск, обновление колоды и однорукий бандит */}
        <div className="flex items-center gap-2 w-full lg:w-auto shrink-0">
          <form
            onSubmit={(e) => {
              e.preventDefault()
              void loadDeck(search)
            }}
            className="flex items-center gap-2 flex-1 lg:w-[22rem]"
          >
            <div className="relative flex-1 group">
              <Search className="w-5 h-5 text-zinc-500 absolute left-3.5 top-1/2 -translate-y-1/2 group-focus-within:text-indigo-300 transition" />
              <input
                type="text"
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Фильм, актёр, «советские комедии»..."
                className="w-full rounded-2xl bg-white/[0.04] border border-white/10 pl-11 pr-10 py-3 text-base text-white placeholder:text-zinc-500 focus:outline-none focus:border-indigo-400/70 focus:bg-white/[0.07] transition"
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
              className="px-4 py-3 rounded-2xl bg-gradient-to-r from-indigo-600 to-violet-600 hover:from-indigo-500 hover:to-violet-500 text-white text-sm font-bold shadow-lg shadow-indigo-600/25"
            >
              Найти
            </motion.button>
          </form>

          <motion.button
            whileTap={{ scale: 0.92 }}
            type="button"
            onClick={() => void loadDeck(search)}
            disabled={loading}
            title="Обновить колоду"
            className="shrink-0 w-11 h-11 rounded-2xl border border-white/10 bg-white/[0.04] hover:bg-white/10 text-zinc-300 flex items-center justify-center disabled:opacity-50"
          >
            <RefreshCw className={`w-5 h-5 ${loading ? 'animate-spin' : ''}`} />
          </motion.button>
        </div>
      </div>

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
        <AnimatePresence>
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
