import { useEffect, useMemo, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  Check,
  EyeOff,
  Film,
  Loader2,
  Sparkles,
  ThumbsDown,
  ThumbsUp,
  X,
} from 'lucide-react'
import { api } from '../api'
import { MoviePosterArt } from './MoviePosterArt'
import type { CalibrationRating, Movie } from '../types'

interface Props {
  displayName?: string
  onDone: () => void
}

/**
 * Быстрая калибровка вкуса сразу после регистрации.
 *
 * Новый пользователь отмечает 10–15 популярных, но разных по жанрам фильмов.
 * Этого достаточно, чтобы Two-Tower построил вектор вкуса, а персональный
 * ранкер получил первые пары «понравилось / не понравилось» — вместо пустого
 * профиля и рекомендаций «как у всех».
 */
export function OnboardingCalibration({ displayName, onDone }: Props) {
  const [movies, setMovies] = useState<Movie[]>([])
  const [index, setIndex] = useState(0)
  const [answers, setAnswers] = useState<CalibrationRating[]>([])
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [finished, setFinished] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    api
      .getCalibration(15)
      .then((items) => {
        if (alive) setMovies(items)
      })
      .catch(() => {
        if (alive) setError('Не удалось загрузить фильмы для калибровки')
      })
      .finally(() => {
        if (alive) setLoading(false)
      })
    return () => {
      alive = false
    }
  }, [])

  const current = movies[index] ?? null
  const total = movies.length
  const progress = total > 0 ? Math.round((index / total) * 100) : 0
  const likes = useMemo(
    () => answers.filter((a) => a.quick_verdict === 'like').length,
    [answers]
  )
  const dislikes = useMemo(
    () => answers.filter((a) => a.quick_verdict === 'dislike').length,
    [answers]
  )

  const finish = async (all: CalibrationRating[]) => {
    if (all.length === 0) {
      onDone()
      return
    }
    setSubmitting(true)
    setError(null)
    try {
      await api.submitCalibration(all)
      setFinished(true)
    } catch (err) {
      setError(
        err instanceof Error ? err.message : 'Не удалось сохранить калибровку'
      )
    } finally {
      setSubmitting(false)
    }
  }

  const answer = (
    status: CalibrationRating['status'],
    verdict?: 'like' | 'dislike'
  ) => {
    if (!current || submitting) return
    const entry: CalibrationRating = {
      movie_id: current.id,
      status,
      quick_verdict: verdict ?? null,
    }
    const next = [...answers, entry]
    setAnswers(next)
    if (index + 1 >= total) {
      void finish(next)
    } else {
      setIndex(index + 1)
    }
  }

  if (loading) {
    return (
      <div className="fixed inset-0 z-50 bg-zinc-950 flex flex-col items-center justify-center gap-3 text-zinc-400 text-sm">
        <Loader2 className="w-6 h-6 animate-spin text-indigo-400" />
        Подбираем фильмы для калибровки...
      </div>
    )
  }

  if (finished) {
    return (
      <div className="fixed inset-0 z-50 bg-zinc-950 overflow-y-auto">
        <div className="min-h-full max-w-lg mx-auto px-5 py-12 flex flex-col items-center justify-center text-center gap-5">
          <div className="w-16 h-16 rounded-2xl bg-emerald-500/15 border border-emerald-500/30 flex items-center justify-center">
            <Check className="w-8 h-8 text-emerald-400" />
          </div>
          <div className="space-y-2">
            <h2 className="text-2xl font-bold text-white">
              Профиль вкуса готов!
            </h2>
            <p className="text-sm text-zinc-400 leading-relaxed">
              Учли {answers.length} ответов: {likes} 👍 и {dislikes} 👎.
              Нейросеть уже подбирает фильмы под вас, а не «как у всех».
            </p>
          </div>
          <button
            type="button"
            onClick={onDone}
            className="w-full max-w-xs py-3 rounded-xl bg-gradient-to-r from-indigo-600 to-pink-600 hover:from-indigo-500 hover:to-pink-500 text-white font-semibold text-sm shadow-lg shadow-indigo-500/20"
          >
            Смотреть рекомендации
          </button>
        </div>
      </div>
    )
  }

  if (!current) {
    return (
      <div className="fixed inset-0 z-50 bg-zinc-950 overflow-y-auto">
        <div className="min-h-full max-w-lg mx-auto px-5 py-12 flex flex-col items-center justify-center text-center gap-4">
          <Film className="w-10 h-10 text-zinc-600" />
          <h2 className="text-lg font-bold text-white">
            Не нашли фильмы для калибровки
          </h2>
          <p className="text-sm text-zinc-400">
            Можно пропустить и оценивать фильмы вручную — рекомендации появятся
            после первых оценок.
          </p>
          <button
            type="button"
            onClick={onDone}
            className="px-5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-semibold"
          >
            Перейти в приложение
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="fixed inset-0 z-50 bg-zinc-950 overflow-y-auto">
      <div className="max-w-lg mx-auto px-4 pb-10 pt-4">
        {/* Шапка */}
        <div className="flex items-center justify-between gap-3 mb-4">
          <div className="flex items-center gap-2 min-w-0">
            <div className="w-8 h-8 rounded-xl bg-gradient-to-br from-indigo-500 to-pink-500 flex items-center justify-center shrink-0">
              <Sparkles className="w-4 h-4 text-white" />
            </div>
            <div className="min-w-0">
              <div className="text-sm font-bold text-white truncate">
                Калибровка вкуса
              </div>
              <div className="text-[11px] text-zinc-500 truncate">
                {displayName ? `${displayName}, ` : ''}
                {index + 1} из {total}
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={onDone}
            className="shrink-0 flex items-center gap-1 text-[11px] text-zinc-500 hover:text-zinc-300 px-2 py-1"
          >
            <X className="w-3.5 h-3.5" />
            Пропустить
          </button>
        </div>

        {/* Прогресс */}
        <div className="h-1.5 rounded-full bg-zinc-800 overflow-hidden mb-4">
          <div
            className="h-full rounded-full bg-gradient-to-r from-indigo-500 to-pink-500 transition-all"
            style={{ width: `${progress}%` }}
          />
        </div>

        {error && (
          <div className="mb-3 rounded-xl bg-red-500/10 border border-red-500/30 px-3.5 py-2.5 text-xs text-red-300">
            {error}
          </div>
        )}

        <AnimatePresence mode="wait">
          <motion.div
            key={current.id}
            initial={{ opacity: 0, y: 12, scale: 0.98 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: -12, scale: 0.98 }}
            transition={{ duration: 0.18 }}
          >
            <MoviePosterArt movie={current} />

            <div className="mt-3 space-y-2.5">
              <div className="flex flex-wrap gap-1.5">
                {current.genres.map((g) => (
                  <span
                    key={g}
                    className="px-2 py-0.5 rounded-md bg-zinc-800 text-zinc-300 text-[11px] font-medium"
                  >
                    {g}
                  </span>
                ))}
              </div>
              <p className="text-xs sm:text-sm text-zinc-300 leading-relaxed line-clamp-4">
                {current.overview}
              </p>
            </div>
          </motion.div>
        </AnimatePresence>

        <p className="mt-4 text-[11px] text-zinc-500 text-center">
          Отвечайте честно: даже «не зашло» помогает точнее понять ваш вкус.
        </p>

        {/* Кнопки ответа */}
        <div className="grid grid-cols-3 gap-2 mt-3">
          <button
            type="button"
            disabled={submitting}
            onClick={() => answer('not_watched')}
            className="py-3 rounded-2xl bg-zinc-800/80 hover:bg-zinc-700 border border-zinc-700 text-zinc-300 flex flex-col items-center gap-1 text-[11px] font-semibold disabled:opacity-50"
          >
            <EyeOff className="w-5 h-5" />
            Не смотрел
          </button>
          <button
            type="button"
            disabled={submitting}
            onClick={() => answer('watched', 'dislike')}
            className="py-3 rounded-2xl bg-rose-500/15 hover:bg-rose-500/25 border border-rose-500/30 text-rose-300 flex flex-col items-center gap-1 text-[11px] font-semibold disabled:opacity-50"
          >
            <ThumbsDown className="w-5 h-5" />
            Не зашло
          </button>
          <button
            type="button"
            disabled={submitting}
            onClick={() => answer('watched', 'like')}
            className="py-3 rounded-2xl bg-emerald-500/15 hover:bg-emerald-500/25 border border-emerald-500/30 text-emerald-300 flex flex-col items-center gap-1 text-[11px] font-semibold disabled:opacity-50"
          >
            <ThumbsUp className="w-5 h-5" />
            Понравилось
          </button>
        </div>

        {submitting && (
          <div className="mt-3 flex items-center justify-center gap-2 text-xs text-zinc-400">
            <Loader2 className="w-4 h-4 animate-spin text-indigo-400" />
            Сохраняем профиль вкуса...
          </div>
        )}
      </div>
    </div>
  )
}
