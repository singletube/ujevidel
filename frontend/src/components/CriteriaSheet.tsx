import { useState } from 'react'
import { motion } from 'framer-motion'
import { Check, X } from 'lucide-react'
import { CRITERIA_GROUPS, CRITERIA_OPTIONS, type Movie } from '../types'

interface CriteriaSheetProps {
  movie: Movie
  score: number
  sentiment: 'positive' | 'negative'
  initialSelected?: string[]
  onSave: (criteriaKeys: string[]) => void
  onSkip: () => void
}

export function CriteriaSheet({
  movie,
  score,
  sentiment,
  initialSelected = [],
  onSave,
  onSkip,
}: CriteriaSheetProps) {
  const [selected, setSelected] = useState<string[]>(initialSelected)

  const toggle = (key: string) => {
    setSelected((prev) =>
      prev.includes(key) ? prev.filter((k) => k !== key) : [...prev, key]
    )
  }

  const isPositive = sentiment === 'positive'

  return (
    <div className="fixed inset-0 z-50 flex items-end sm:items-center justify-center bg-black/75 backdrop-blur-sm p-3">
      <motion.div
        initial={{ y: 40, opacity: 0 }}
        animate={{ y: 0, opacity: 1 }}
        exit={{ y: 40, opacity: 0 }}
        className="w-full max-w-lg rounded-3xl border border-zinc-800 bg-zinc-900 p-5 shadow-2xl"
      >
        <div className="flex items-start justify-between gap-3 mb-3">
          <div>
            <span
              className={`inline-block text-xs font-semibold px-2.5 py-1 rounded-full mb-2 ${
                isPositive
                  ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30'
                  : 'bg-rose-500/15 text-rose-300 border border-rose-500/30'
              }`}
            >
              Оценка {score}/10 — {isPositive ? 'выше нормы!' : 'ниже нормы'}
            </span>
            <h3 className="text-lg font-bold text-white leading-snug">
              {isPositive
                ? `Что особенно зацепило в «${movie.title_ru}»?`
                : `Что именно разочаровало в «${movie.title_ru}»?`}
            </h3>
            <p className="text-xs text-zinc-400 mt-1">
              Отметьте любые пункты — нейросеть точнее поймет ваш вкус (можно пропустить)
            </p>
          </div>
          <button
            type="button"
            onClick={onSkip}
            className="p-1.5 rounded-full text-zinc-400 hover:text-white hover:bg-zinc-800"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="max-h-[54vh] overflow-y-auto pr-1 space-y-3 my-3">
          {movie.cast_members.length > 0 && (
            <div>
              <div className="text-[11px] uppercase tracking-wider text-zinc-500 font-semibold mb-1.5">
                🎭 Актеры главных ролей
              </div>
              <div className="flex flex-wrap gap-1.5">
                {movie.cast_members.slice(0, 3).map((actor) => {
                  const key = `actor:${actor}`
                  const active = selected.includes(key)
                  return (
                    <button
                      key={key}
                      type="button"
                      onClick={() => toggle(key)}
                      className={`px-2.5 py-1.5 rounded-xl text-xs font-medium border transition flex items-center gap-1.5 ${
                        active
                          ? isPositive
                            ? 'bg-emerald-500/20 border-emerald-400 text-emerald-200'
                            : 'bg-rose-500/20 border-rose-400 text-rose-200'
                          : 'bg-zinc-950 border-zinc-800 text-zinc-300 hover:border-zinc-700'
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
                <div className="text-[11px] uppercase tracking-wider text-zinc-500 font-semibold mb-1.5">
                  {group}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {opts.map((opt) => {
                    const active = selected.includes(opt.key)
                    return (
                      <button
                        key={opt.key}
                        type="button"
                        onClick={() => toggle(opt.key)}
                        className={`px-2.5 py-1.5 rounded-xl text-xs font-medium border transition flex items-center gap-1.5 ${
                          active
                            ? isPositive
                              ? 'bg-emerald-500/20 border-emerald-400 text-emerald-200'
                              : 'bg-rose-500/20 border-rose-400 text-rose-200'
                            : 'bg-zinc-950 border-zinc-800 text-zinc-300 hover:border-zinc-700'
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

        <div className="flex items-center gap-2 mt-4">
          <button
            type="button"
            onClick={onSkip}
            className="flex-1 py-2.5 rounded-xl border border-zinc-700 text-zinc-300 hover:bg-zinc-800 text-sm font-medium"
          >
            Пропустить
          </button>
          <button
            type="button"
            onClick={() => onSave(selected)}
            className="flex-1 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-semibold flex items-center justify-center gap-1.5"
          >
            <Check className="w-4 h-4" />
            Сохранить ({selected.length})
          </button>
        </div>
      </motion.div>
    </div>
  )
}
