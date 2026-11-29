import { useEffect, useRef, useState } from 'react'
import { Check, Heart, Loader2, Plus, Search, X } from 'lucide-react'
import { api } from '../api'
import type { ActorSearchItem, FavoriteActor } from '../types'
import { ActorAvatar } from './ActorAvatar'

function actorKey(name: string): string {
  return name.trim().toLowerCase().replace(/ё/g, 'е')
}

export function FavoriteActorsCard() {
  const [favorites, setFavorites] = useState<FavoriteActor[]>([])
  const [query, setQuery] = useState('')
  const [results, setResults] = useState<ActorSearchItem[]>([])
  const [loading, setLoading] = useState(true)
  const [photos, setPhotos] = useState<Record<string, string | null>>({})
  const [pending, setPending] = useState<Record<string, boolean>>({})
  const [error, setError] = useState<string | null>(null)
  const requestId = useRef(0)
  const requestedPhotos = useRef<Set<string>>(new Set())

  useEffect(() => {
    api
      .getFavoriteActors()
      .then((list) => {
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
  }, [])

  useEffect(() => {
    const current = ++requestId.current
    const timer = setTimeout(() => {
      setLoading(true)
      api
        .searchActors(query.trim(), 10)
        .then((list) => {
          if (requestId.current !== current) return
          setResults(list)

          const need = list
            .filter((r) => !r.photo_url && !requestedPhotos.current.has(actorKey(r.name)))
            .map((r) => r.name)
            .slice(0, 10)
          need.forEach((n) => requestedPhotos.current.add(actorKey(n)))
          if (need.length === 0) return

          api
            .getActorPhotos(need)
            .then((map) => {
              if (requestId.current === current) {
                setPhotos((prev) => ({ ...prev, ...map }))
              }
            })
            .catch(() => {})
        })
        .catch(() => {
          if (requestId.current === current) setResults([])
        })
        .finally(() => {
          if (requestId.current === current) setLoading(false)
        })
    }, query.trim() ? 350 : 0)

    return () => clearTimeout(timer)
  }, [query])

  const photoFor = (name: string, fallback?: string | null): string | null =>
    photos[name] ?? fallback ?? null

  const favoriteOf = (name: string): FavoriteActor | undefined =>
    favorites.find((f) => actorKey(f.name) === actorKey(name))

  const toggleFavorite = async (name: string) => {
    if (pending[name]) return
    setPending((prev) => ({ ...prev, [name]: true }))
    setError(null)
    try {
      const existing = favoriteOf(name)
      if (existing) {
        await api.removeFavoriteActor(existing.id)
        setFavorites((prev) => prev.filter((f) => f.id !== existing.id))
        setResults((prev) =>
          prev.map((r) => (actorKey(r.name) === actorKey(name) ? { ...r, is_favorite: false } : r))
        )
      } else {
        const created = await api.addFavoriteActor(name)
        setFavorites((prev) => [...prev, created])
        if (created.photo_url) {
          setPhotos((prev) => ({ ...prev, [name]: created.photo_url ?? null }))
        }
        setResults((prev) =>
          prev.map((r) => (actorKey(r.name) === actorKey(name) ? { ...r, is_favorite: true } : r))
        )
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось обновить любимых актеров')
    } finally {
      setPending((prev) => {
        const next = { ...prev }
        delete next[name]
        return next
      })
    }
  }

  return (
    <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-5 space-y-3">
      <div>
        <h3 className="text-sm font-bold text-white flex items-center gap-2">
          <Heart className="w-4 h-4 text-rose-400 fill-rose-400/30" />
          Любимые актеры
        </h3>
        <p className="text-[11px] text-zinc-400 mt-1">
          Фильмы с ними получают приоритет. Если совпадение одинаковое — фильм с любимым
          актером будет выше.
        </p>
      </div>

      {favorites.length > 0 ? (
        <div className="flex gap-2.5 overflow-x-auto pb-1 no-scrollbar">
          {favorites.map((actor) => (
            <div key={actor.id} className="relative shrink-0 w-[72px]">
              <ActorAvatar
                name={actor.name}
                photoUrl={photoFor(actor.name, actor.photo_url)}
                size={72}
                shape="square"
                className="w-[72px] h-[72px]"
              />
              <button
                type="button"
                disabled={pending[actor.name]}
                onClick={() => void toggleFavorite(actor.name)}
                title="Убрать из любимых"
                className="absolute -top-1.5 -right-1.5 w-5 h-5 rounded-full bg-zinc-950 border border-zinc-700 text-zinc-300 hover:text-rose-300 hover:border-rose-500/60 flex items-center justify-center disabled:opacity-50"
              >
                <X className="w-3 h-3" />
              </button>
              <div className="mt-1 text-[10px] leading-tight text-zinc-300 text-center line-clamp-2">
                {actor.name}
              </div>
            </div>
          ))}
        </div>
      ) : (
        <div className="rounded-2xl border border-dashed border-zinc-800 bg-zinc-950/50 px-3 py-3 text-[11px] text-zinc-500">
          Пока никого нет. Найдите актера ниже или нажмите ❤️ на карточке фильма при оценке.
        </div>
      )}

      <div className="relative">
        <Search className="w-3.5 h-3.5 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2" />
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Найти актера по имени..."
          className="w-full rounded-xl bg-zinc-950 border border-zinc-800 pl-8 pr-8 py-2 text-xs text-white placeholder:text-zinc-500 focus:outline-none focus:border-indigo-500"
        />
        {query && (
          <button
            type="button"
            onClick={() => setQuery('')}
            className="absolute right-2.5 top-1/2 -translate-y-1/2 text-zinc-500 hover:text-zinc-200"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        )}
      </div>

      <div className="text-[10px] uppercase tracking-wider text-zinc-500 font-semibold">
        {query.trim() ? 'Результаты поиска' : 'Популярные актеры'}
      </div>

      <div className="space-y-1 max-h-64 overflow-y-auto pr-1">
        {loading && results.length === 0 ? (
          <div className="flex items-center justify-center gap-2 py-6 text-xs text-zinc-500">
            <Loader2 className="w-4 h-4 animate-spin" />
            Ищем актеров...
          </div>
        ) : results.length === 0 ? (
          <p className="text-xs text-zinc-500 text-center py-4">
            Никого не нашли. Попробуйте фамилию или другое написание.
          </p>
        ) : (
          results.map((actor) => {
            const fav = actor.is_favorite || Boolean(favoriteOf(actor.name))
            return (
              <div
                key={actor.name}
                className="flex items-center gap-2.5 rounded-xl bg-zinc-950/60 border border-zinc-800/70 px-2 py-1.5"
              >
                <ActorAvatar
                  name={actor.name}
                  photoUrl={photoFor(actor.name, actor.photo_url)}
                  size={34}
                />
                <div className="min-w-0 flex-1">
                  <div className="text-xs font-semibold text-zinc-100 truncate">{actor.name}</div>
                  <div className="text-[10px] text-zinc-500">
                    {actor.movies_count > 0 ? `${actor.movies_count} фильмов в базе` : 'Актер'}
                  </div>
                </div>
                <button
                  type="button"
                  disabled={pending[actor.name]}
                  onClick={() => void toggleFavorite(actor.name)}
                  title={fav ? 'Убрать из любимых' : 'Добавить в любимые'}
                  className={`shrink-0 px-2 py-1.5 rounded-lg text-[11px] font-semibold flex items-center gap-1 border transition disabled:opacity-50 ${
                    fav
                      ? 'bg-rose-500/15 border-rose-500/40 text-rose-300'
                      : 'bg-zinc-800 border-zinc-700 text-zinc-200 hover:bg-zinc-700'
                  }`}
                >
                  {pending[actor.name] ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : fav ? (
                    <Check className="w-3.5 h-3.5" />
                  ) : (
                    <Plus className="w-3.5 h-3.5" />
                  )}
                  {fav ? 'В любимых' : 'Добавить'}
                </button>
              </div>
            )
          })
        )}
      </div>

      {error && (
        <p className="text-[11px] text-rose-400 bg-rose-500/10 border border-rose-500/30 rounded-xl px-3 py-2">
          {error}
        </p>
      )}
    </div>
  )
}
