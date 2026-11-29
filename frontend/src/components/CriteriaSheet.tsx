import { useState } from 'react'
import { motion } from 'framer-motion'
import { Check, X } from 'lucide-react'
import { type Movie } from '../types'
import { CriteriaPicker } from './CriteriaPicker'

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
        className="w-full max-w-md rounded-3xl border border-zinc-800 bg-zinc-900 p-4 shadow-2xl max-h-[92vh] flex flex-col"
      >
        <div className="flex items-start justify-between gap-3 mb-2.5">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-1.5 mb-1.5">
              <span
                className={`inline-block text-[11px] font-semibold px-2 py-0.5 rounded-full ${
                  isPositive
                    ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30'
                    : 'bg-rose-500/15 text-rose-300 border border-rose-500/30'
                }`}
              >
                {score}/10 — {isPositive ? 'зашло' : 'не зашло'}
              </span>
              <span className="text-[11px] text-zinc-500">необязательно</span>
            </div>
            <h3 className="text-base font-bold text-white leading-snug">
              {isPositive ? 'Что зацепило' : 'Что разочаровало'} в «{movie.title_ru}»?
            </h3>
          </div>
          <button
            type="button"
            onClick={onSkip}
            className="p-1.5 rounded-full text-zinc-400 hover:text-white hover:bg-zinc-800 shrink-0"
            title="Пропустить"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        <div className="flex-1 min-h-0 overflow-y-auto pr-1 py-1">
          <CriteriaPicker
            liked={isPositive ? selected : []}
            disliked={isPositive ? [] : selected}
            active={isPositive ? 'liked' : 'disliked'}
            onToggle={toggle}
            actors={movie.cast_members}
          />
        </div>

        <div className="flex items-center gap-2 mt-3 pt-3 border-t border-zinc-800">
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
            Сохранить{selected.length > 0 ? ` (${selected.length})` : ''}
          </button>
        </div>
      </motion.div>
    </div>
  )
}
