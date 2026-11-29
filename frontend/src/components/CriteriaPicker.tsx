import { useEffect, useMemo, useRef, useState } from 'react'
import { ChevronDown, Heart, Info } from 'lucide-react'
import { api } from '../api'
import {
  CRITERIA_OPTIONS,
  MAIN_CRITERIA_KEYS,
  type FavoriteActor,
} from '../types'
import { ActorAvatar } from './ActorAvatar'

type CriteriaTab = 'liked' | 'disliked'

interface CriteriaPickerProps {
  liked: string[]
  disliked: string[]
  active: CriteriaTab
  /** Если не передан — вкладки «Зацепило / Разочаровало» скрываются (режим одной шторки). */
  onActiveChange?: (tab: CriteriaTab) => void
  onToggle: (key: string) => void
  actors?: string[]
}

const CRITERIA_MAP = Object.fromEntries(CRITERIA_OPTIONS.map((c) => [c.key, c]))
const MAIN_OPTIONS = MAIN_CRITERIA_KEYS.map((key) => CRITERIA_MAP[key]).filter(Boolean)
const EXTRA_OPTIONS = CRITERIA_OPTIONS.filter((c) => !MAIN_CRITERIA_KEYS.includes(c.key))

function actorKey(name: string): string {
  return name.trim().toLowerCase().replace(/ё/g, 'е')
}

export function CriteriaPicker({
  liked,
  disliked,
  active,
  onActiveChange,
  onToggle,
  actors = [],
}: CriteriaPickerProps) {
  const [expanded, setExpanded] = useState(false)
  const [favorites, setFavorites] = useState<FavoriteActor[]>([])
  const [photos, setPhotos] = useState<Record<string, string | null>>({})
  const [pending, setPending] = useState<Record<string, boolean>>({})
  const requestedPhotos = useRef<Set<string>>(new Set())

  const actorsKey = actors.join('|')
  const favoriteKeys = useMemo(
    () => new Set(favorites.map((f) => actorKey(f.name))),
    [favorites]
  )
  const selected = active === 'liked' ? liked : disliked
  const isPositive = active === 'liked'

  useEffect(() => {
    let alive = true
    api
      .getFavoriteActors()
      .then((list) => {
        if (!alive) return
        setFavorites(list)
        setPhotos((prev) => {
          const next = { ...prev }
          list.forEach((f) => {
            if (f.photo_url) next[f.name] = f.photo_url
          })
          return next
        })
      })
      .catch(() => {})
    return () => {
      alive = false
    }
  }, [])

  useEffect(() => {
    const need = actors.filter(
      (a) =>
        !photos[a] &&
        !requestedPhotos.current.has(actorKey(a)) &&
        !favorites.some((f) => actorKey(f.name) === actorKey(a))
    )
    if (need.length === 0) return
    need.forEach((a) => requestedPhotos.current.add(actorKey(a)))
    let alive = true
    api
      .getActorPhotos(need)
      .then((map) => {
        if (alive) setPhotos((prev) => ({ ...prev, ...map }))
      })
      .catch(() => {})
    return () => {
      alive = false
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [actorsKey, favorites])

  const photoFor = (name: string): string | null => {
    const direct = photos[name]
    if (direct) return direct
    const fav = favorites.find((f) => actorKey(f.name) === actorKey(name))
    return fav?.photo_url ?? null
  }

  const toggleFavorite = async (name: string) => {
    if (pending[name]) return
    setPending((prev) => ({ ...prev, [name]: true }))
    try {
      const existing = favorites.find((f) => actorKey(f.name) === actorKey(name))
      if (existing) {
        await api.removeFavoriteActor(existing.id)
        setFavorites((prev) => prev.filter((f) => f.id !== existing.id))
      } else {
        const created = await api.addFavoriteActor(name)
        setFavorites((prev) => [...prev, created])
        if (created.photo_url) {
          setPhotos((prev) => ({ ...prev, [name]: created.photo_url ?? null }))
        }
      }
    } catch {
      // тихо игнорируем — не блокируем выставление оценки
    } finally {
      setPending((prev) => {
        const next = { ...prev }
        delete next[name]
        return next
      })
    }
  }

  const renderChip = (opt: { key: string; label: string; emoji: string }) => {
    const isActive = selected.includes(opt.key)
    return (
      <button
        key={opt.key}
        type="button"
        onClick={() => onToggle(opt.key)}
        className={`flex items-center gap-1.5 min-w-0 px-2 py-1.5 rounded-xl border text-[11px] font-medium text-left transition ${
          isActive
            ? isPositive
              ? 'bg-emerald-500/20 border-emerald-400 text-emerald-200'
              : 'bg-rose-500/20 border-rose-400 text-rose-200'
            : 'bg-zinc-950/80 border-zinc-800 text-zinc-300 hover:border-zinc-700'
        }`}
      >
        <span className="text-sm leading-none shrink-0">{opt.emoji}</span>
        <span className="truncate">{opt.label}</span>
      </button>
    )
  }

  return (
    <div className="space-y-2.5">
      {onActiveChange && (
        <div className="grid grid-cols-2 gap-1.5">
          <button
            type="button"
            onClick={() => onActiveChange('liked')}
            className={`py-1.5 rounded-xl text-xs font-semibold border transition ${
              active === 'liked'
                ? 'bg-emerald-500/15 border-emerald-500/50 text-emerald-300'
                : 'bg-zinc-950 border-zinc-800 text-zinc-400'
            }`}
          >
            💚 Зацепило ({liked.length})
          </button>
          <button
            type="button"
            onClick={() => onActiveChange('disliked')}
            className={`py-1.5 rounded-xl text-xs font-semibold border transition ${
              active === 'disliked'
                ? 'bg-rose-500/15 border-rose-500/50 text-rose-300'
                : 'bg-zinc-950 border-zinc-800 text-zinc-400'
            }`}
          >
            💔 Разочаровало ({disliked.length})
          </button>
        </div>
      )}

      <div className="grid grid-cols-2 gap-1.5">
        {MAIN_OPTIONS.map(renderChip)}
        {expanded && EXTRA_OPTIONS.map(renderChip)}
      </div>

      <button
        type="button"
        onClick={() => setExpanded((v) => !v)}
        className="w-full py-1.5 rounded-xl border border-dashed border-zinc-800 text-[11px] font-medium text-zinc-400 hover:text-zinc-200 hover:border-zinc-700 flex items-center justify-center gap-1"
      >
        <ChevronDown
          className={`w-3.5 h-3.5 transition-transform ${expanded ? 'rotate-180' : ''}`}
        />
        {expanded ? 'Свернуть аспекты' : 'Ещё аспекты'}
      </button>

      {actors.length > 0 && (
        <div>
          <div className="text-[10px] uppercase tracking-wider text-zinc-500 font-semibold mb-1">
            🎭 Актеры главных ролей
          </div>
          <div className="grid grid-cols-2 gap-1.5">
            {actors.slice(0, 4).map((actor) => {
              const key = `actor:${actor}`
              const isActive = selected.includes(key)
              const isFav = favoriteKeys.has(actorKey(actor))
              return (
                <div
                  key={key}
                  className={`flex items-center rounded-xl border transition ${
                    isActive
                      ? isPositive
                        ? 'bg-emerald-500/20 border-emerald-400'
                        : 'bg-rose-500/20 border-rose-400'
                      : 'bg-zinc-950/80 border-zinc-800'
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => onToggle(key)}
                    className="flex items-center gap-1.5 min-w-0 flex-1 pl-1.5 pr-1 py-1"
                  >
                    <ActorAvatar name={actor} photoUrl={photoFor(actor)} size={22} />
                    <span
                      className={`truncate text-[11px] font-medium ${
                        isActive
                          ? isPositive
                            ? 'text-emerald-200'
                            : 'text-rose-200'
                          : 'text-zinc-300'
                      }`}
                    >
                      {actor}
                    </span>
                  </button>
                  <button
                    type="button"
                    disabled={pending[actor]}
                    onClick={() => void toggleFavorite(actor)}
                    title={isFav ? 'Убрать из любимых' : 'Добавить в любимые актеры'}
                    className="p-1.5 disabled:opacity-50"
                  >
                    <Heart
                      className={`w-3.5 h-3.5 transition ${
                        isFav ? 'fill-rose-400 text-rose-400' : 'text-zinc-500 hover:text-rose-300'
                      }`}
                    />
                  </button>
                </div>
              )
            })}
          </div>
        </div>
      )}

      <details className="group rounded-xl border border-zinc-800 bg-zinc-950/60 px-2.5 py-2">
        <summary className="flex items-center gap-1.5 text-[11px] font-medium text-zinc-400 cursor-pointer list-none [&::-webkit-details-marker]:hidden">
          <Info className="w-3.5 h-3.5 text-indigo-400 shrink-0" />
          Как это влияет на подбор
          <ChevronDown className="w-3 h-3 ml-auto transition-transform group-open:rotate-180" />
        </summary>
        <div className="mt-2 space-y-1 text-[11px] text-zinc-400 leading-relaxed">
          <p>
            Каждый тег — сигнал для нейросети: она запоминает, какие аспекты вам важны, и
            выше оценивает фильмы с такими же сильными сторонами.
          </p>
          <p>
            Каждый отмеченный аспект добавляет до +5% к совпадению, если у фильма он сильный;
            аспекты суммируются (но не больше +35%). Тег актера дополнительно усиливает его
            в графе персон и аспект «Актерская игра».
          </p>
        </div>
      </details>
    </div>
  )
}
