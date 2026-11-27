import { useState } from 'react'
import { motion } from 'framer-motion'
import { Check, ThumbsDown, ThumbsUp, Trash2, X } from 'lucide-react'
import { api } from '../api'
import { CRITERIA_GROUPS, CRITERIA_OPTIONS, type Movie, type UserRating } from '../types'
import { getMoviePosterCandidates } from './MoviePosterArt'

interface EditRatingModalProps {
  movie: Movie
  initialRating?: UserRating | null
  onSaved: (rating: UserRating) => void
  onDeleted?: (movieId: number) => void
  onClose: () => void
}

export function EditRatingModal({
  movie,
  initialRating,
  onSaved,
  onDeleted,
  onClose,
}: EditRatingModalProps) {
  const [status, setStatus] = useState<'watched' | 'watchlist' | 'not_watched'>(
    initialRating?.status ?? 'watched'
  )
  const [quickVerdict, setQuickVerdict] = useState<'like' | 'dislike' | null>(
    initialRating?.quick_verdict ?? null
  )
  const [score, setScore] = useState<number | null>(initialRating?.score ?? null)
  const [likedCriteria, setLikedCriteria] = useState<string[]>(
    initialRating?.liked_criteria ?? []
  )
  const [dislikedCriteria, setDislikedCriteria] = useState<string[]>(
    initialRating?.disliked_criteria ?? []
  )
  const [criteriaTab, setCriteriaTab] = useState<'liked' | 'disliked'>(
    (initialRating?.score ?? 10) < 6 || initialRating?.quick_verdict === 'dislike'
      ? 'disliked'
      : 'liked'
  )
  const [saving, setSaving] = useState(false)
  const posterUrl = getMoviePosterCandidates(movie)[0] ?? null

  const toggleCriterion = (key: string) => {
    if (criteriaTab === 'liked') {
      setLikedCriteria((prev) =>
        prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]
      )
      setDislikedCriteria((prev) => prev.filter((k) => k !== key))
    } else {
      setDislikedCriteria((prev) =>
        prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]
      )
      setLikedCriteria((prev) => prev.filter((k) => k !== key))
    }
  }

  const handleSave = async () => {
    setSaving(true)
    try {
      const res = await api.rateMovie(movie.id, {
        status,
        quick_verdict: status === 'watched' ? quickVerdict : null,
        score: status === 'watched' ? score : null,
        clear_score: status === 'watched' && score === null,
        liked_criteria: status === 'watched' ? likedCriteria : [],
        disliked_criteria: status === 'watched' ? dislikedCriteria : [],
      })
      onSaved(res.rating)
    } finally {
      setSaving(false)
    }
  }

  const handleDelete = async () => {
    setSaving(true)
    try {
      await api.deleteRating(movie.id)
      onDeleted?.(movie.id)
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/75 backdrop-blur-sm p-3">
      <motion.div
        initial={{ y: 30, opacity: 0 }}
        animate={{ y: 0, opacity: 1 }}
        exit={{ y: 30, opacity: 0 }}
        className="w-full max-w-lg rounded-3xl border border-zinc-800 bg-zinc-900 p-5 shadow-2xl max-h-[92vh] flex flex-col"
      >
        {/* Заголовок с мини-постером */}
        <div className="flex items-start justify-between gap-3 mb-4">
          <div className="flex items-center gap-3 min-w-0">
            {posterUrl && (
              <img
                src={posterUrl}
                alt={movie.title_ru}
                referrerPolicy="no-referrer"
                className="w-12 h-18 rounded-lg object-cover border border-zinc-700 shrink-0"
              />
            )}
            <div className="min-w-0">
              <h3 className="text-base font-bold text-white truncate">{movie.title_ru}</h3>
              <p className="text-xs text-zinc-400">
                {movie.title_orig} • {movie.release_year}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1.5 rounded-full text-zinc-400 hover:text-white hover:bg-zinc-800"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="overflow-y-auto pr-1 space-y-4 flex-1">
          {/* Статус */}
          <div className="grid grid-cols-3 gap-1.5 p-1 rounded-xl bg-zinc-950 border border-zinc-800">
            {(
              [
                { id: 'watched', label: 'Уже видел' },
                { id: 'watchlist', label: 'Буду смотреть' },
                { id: 'not_watched', label: 'Не смотрел' },
              ] as const
            ).map((s) => (
              <button
                key={s.id}
                type="button"
                onClick={() => setStatus(s.id)}
                className={`py-2 rounded-lg text-xs font-semibold transition ${
                  status === s.id
                    ? 'bg-indigo-600 text-white'
                    : 'text-zinc-400 hover:text-zinc-200'
                }`}
              >
                {s.label}
              </button>
            ))}
          </div>

          {status === 'watched' && (
            <>
              {/* Лайк / Дизлайк + Числовая оценка */}
              <div className="space-y-2.5">
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setQuickVerdict(quickVerdict === 'like' ? null : 'like')}
                    className={`py-2 rounded-xl border text-xs font-semibold flex items-center justify-center gap-1.5 ${
                      quickVerdict === 'like'
                        ? 'bg-emerald-500/20 border-emerald-400 text-emerald-200'
                        : 'bg-zinc-950 border-zinc-800 text-zinc-300'
                    }`}
                  >
                    <ThumbsUp className="w-3.5 h-3.5" />
                    Понравился
                  </button>
                  <button
                    type="button"
                    onClick={() => setQuickVerdict(quickVerdict === 'dislike' ? null : 'dislike')}
                    className={`py-2 rounded-xl border text-xs font-semibold flex items-center justify-center gap-1.5 ${
                      quickVerdict === 'dislike'
                        ? 'bg-rose-500/20 border-rose-400 text-rose-200'
                        : 'bg-zinc-950 border-zinc-800 text-zinc-300'
                    }`}
                  >
                    <ThumbsDown className="w-3.5 h-3.5" />
                    Не зашло
                  </button>
                </div>

                <div>
                  <div className="flex items-center justify-between text-[11px] text-zinc-400 mb-1.5">
                    <span>Оценка по 10-балльной шкале</span>
                    {score != null && (
                      <button
                        type="button"
                        onClick={() => setScore(null)}
                        className="text-zinc-500 hover:text-zinc-300 underline"
                      >
                        Снять балл
                      </button>
                    )}
                  </div>
                  <div className="grid grid-cols-10 gap-1">
                    {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((num) => {
                      const active = score === num
                      return (
                        <button
                          key={num}
                          type="button"
                          onClick={() => {
                            if (active) {
                              setScore(null)
                            } else {
                              setScore(num)
                              setQuickVerdict(num >= 7 ? 'like' : 'dislike')
                            }
                          }}
                          className={`py-2 rounded-lg text-xs font-bold border transition ${
                            active
                              ? 'bg-indigo-600 border-indigo-400 text-white'
                              : 'bg-zinc-950 border-zinc-800 text-zinc-300 hover:bg-zinc-800'
                          }`}
                        >
                          {num}
                        </button>
                      )
                    })}
                  </div>
                </div>
              </div>

              {/* Критерии (Что зацепило / Что разочаровало) */}
              <div className="space-y-2.5 pt-2 border-t border-zinc-800">
                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => setCriteriaTab('liked')}
                    className={`py-1.5 rounded-xl text-xs font-semibold border ${
                      criteriaTab === 'liked'
                        ? 'bg-emerald-500/15 border-emerald-500/50 text-emerald-300'
                        : 'bg-zinc-950 border-zinc-800 text-zinc-400'
                    }`}
                  >
                    💚 Зацепило ({likedCriteria.length})
                  </button>
                  <button
                    type="button"
                    onClick={() => setCriteriaTab('disliked')}
                    className={`py-1.5 rounded-xl text-xs font-semibold border ${
                      criteriaTab === 'disliked'
                        ? 'bg-rose-500/15 border-rose-500/50 text-rose-300'
                        : 'bg-zinc-950 border-zinc-800 text-zinc-400'
                    }`}
                  >
                    💔 Разочаровало ({dislikedCriteria.length})
                  </button>
                </div>

                <div className="space-y-2.5">
                  {movie.cast_members.length > 0 && (
                    <div>
                      <div className="text-[10px] uppercase tracking-wider text-zinc-500 font-semibold mb-1">
                        🎭 Актеры главных ролей
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {movie.cast_members.slice(0, 3).map((actor) => {
                          const key = `actor:${actor}`
                          const active =
                            criteriaTab === 'liked'
                              ? likedCriteria.includes(key)
                              : dislikedCriteria.includes(key)
                          return (
                            <button
                              key={key}
                              type="button"
                              onClick={() => toggleCriterion(key)}
                              className={`px-2 py-1 rounded-lg text-[11px] font-medium border transition flex items-center gap-1 ${
                                active
                                  ? criteriaTab === 'liked'
                                    ? 'bg-emerald-500/20 border-emerald-400 text-emerald-200'
                                    : 'bg-rose-500/20 border-rose-400 text-rose-200'
                                  : 'bg-zinc-950 border-zinc-800 text-zinc-400 hover:text-zinc-200'
                              }`}
                            >
                              <span>🎭</span>
                              <span>{actor}</span>
                            </button>
                          )
                        })}
                      </div>
                    </div>
                  )}

                  {CRITERIA_GROUPS.map((group) => {
                    const opts = CRITERIA_OPTIONS.filter((o) => o.group === group)
                    return (
                      <div key={group}>
                        <div className="text-[10px] uppercase tracking-wider text-zinc-500 font-semibold mb-1">
                          {group}
                        </div>
                        <div className="flex flex-wrap gap-1.5">
                          {opts.map((opt) => {
                            const active =
                              criteriaTab === 'liked'
                                ? likedCriteria.includes(opt.key)
                                : dislikedCriteria.includes(opt.key)
                            return (
                              <button
                                key={opt.key}
                                type="button"
                                onClick={() => toggleCriterion(opt.key)}
                                className={`px-2 py-1 rounded-lg text-[11px] font-medium border transition flex items-center gap-1 ${
                                  active
                                    ? criteriaTab === 'liked'
                                      ? 'bg-emerald-500/20 border-emerald-400 text-emerald-200'
                                      : 'bg-rose-500/20 border-rose-400 text-rose-200'
                                    : 'bg-zinc-950 border-zinc-800 text-zinc-400 hover:text-zinc-200'
                                }`}
                              >
                                <span>{opt.emoji}</span>
                                <span>{opt.label}</span>
                              </button>
                            )
                          })}
                        </div>
                      </div>
                    )
                  })}
                </div>
              </div>
            </>
          )}
        </div>

        {/* Кнопки сохранения / удаления */}
        <div className="flex items-center gap-2 mt-4 pt-3 border-t border-zinc-800">
          {initialRating && onDeleted && (
            <button
              type="button"
              disabled={saving}
              onClick={() => void handleDelete()}
              title="Удалить оценку и вернуть фильм в колоду"
              className="p-2.5 rounded-xl bg-rose-500/10 hover:bg-rose-500/20 border border-rose-500/30 text-rose-300"
            >
              <Trash2 className="w-4 h-4" />
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            className="flex-1 py-2.5 rounded-xl border border-zinc-700 text-zinc-300 hover:bg-zinc-800 text-sm font-medium"
          >
            Отмена
          </button>
          <button
            type="button"
            disabled={saving}
            onClick={() => void handleSave()}
            className="flex-1 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-semibold flex items-center justify-center gap-1.5 disabled:opacity-50"
          >
            <Check className="w-4 h-4" />
            {saving ? 'Сохраняем...' : 'Сохранить'}
          </button>
        </div>
      </motion.div>
    </div>
  )
}
