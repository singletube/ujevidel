import { useEffect, useState } from 'react'
import { Film } from 'lucide-react'
import type { Movie } from '../types'

const GRADIENTS = [
  'from-indigo-950 via-zinc-900 to-slate-950',
  'from-rose-950/70 via-zinc-900 to-zinc-950',
  'from-amber-950/60 via-zinc-900 to-stone-950',
  'from-cyan-950/70 via-zinc-900 to-slate-950',
  'from-emerald-950/60 via-zinc-900 to-zinc-950',
]

export function getMoviePosterCandidates(movie: Movie): string[] {
  const urls: string[] = []
  if (movie.poster_url) urls.push(movie.poster_url)
  if (movie.kp_id) {
    const fallbackKp = `https://kinopoiskapiunofficial.tech/images/posters/kp/${movie.kp_id}.jpg`
    if (!urls.includes(fallbackKp)) urls.push(fallbackKp)
  }
  return urls
}

export function MoviePosterArt({ movie }: { movie: Movie }) {
  const bg = GRADIENTS[movie.id % GRADIENTS.length]
  const candidates = getMoviePosterCandidates(movie)
  const [urlIdx, setUrlIdx] = useState(0)

  useEffect(() => {
    setUrlIdx(0)
  }, [movie.id, movie.poster_url, movie.kp_id])

  const activeUrl = candidates[urlIdx] ?? null

  return (
    <div
      className={`relative w-full rounded-2xl overflow-hidden bg-gradient-to-br ${bg} border border-zinc-800/80 p-3.5`}
    >
      {/* Размытый фон из того же постера для атмосферы */}
      {activeUrl && (
        <img
          src={activeUrl}
          alt=""
          referrerPolicy="no-referrer"
          className="absolute inset-0 w-full h-full object-cover blur-2xl scale-110 opacity-25 pointer-events-none select-none"
        />
      )}

      <div className="relative z-10 flex gap-3 items-stretch">
        {/* Постер 2:3 с Кинопоиска */}
        <div className="w-24 sm:w-28 aspect-[2/3] shrink-0 rounded-xl overflow-hidden bg-zinc-950/90 border border-zinc-700/60 shadow-xl flex items-center justify-center">
          {activeUrl ? (
            <img
              src={activeUrl}
              alt={movie.title_ru}
              referrerPolicy="no-referrer"
              loading="lazy"
              onError={() => setUrlIdx((i) => i + 1)}
              className="w-full h-full object-cover"
            />
          ) : (
            <Film className="w-8 h-8 text-zinc-600" />
          )}
        </div>

        {/* Информация и рейтинги */}
        <div className="flex-1 min-w-0 flex flex-col justify-between py-0.5">
          <div>
            <div className="flex flex-wrap items-center gap-1.5 mb-2">
              {movie.kp_rating != null && (
                <span className="px-2 py-0.5 rounded-md bg-orange-500/20 border border-orange-500/40 text-orange-300 text-xs font-bold">
                  КП {movie.kp_rating.toFixed(1)}
                </span>
              )}
              {movie.imdb_rating != null && (
                <span className="px-2 py-0.5 rounded-md bg-amber-400/20 border border-amber-400/40 text-amber-200 text-xs font-bold">
                  IMDb {movie.imdb_rating.toFixed(1)}
                </span>
              )}
            </div>

            <h2 className="text-base sm:text-lg font-extrabold text-white leading-tight break-words line-clamp-3 drop-shadow">
              {movie.title_ru}
            </h2>
            <p className="text-xs text-zinc-400 mt-0.5 truncate">{movie.title_orig}</p>
          </div>

          <div className="text-[11px] text-zinc-400 space-y-0.5 pt-2">
            <div>
              {movie.release_year}
              {movie.runtime_minutes ? ` • ${movie.runtime_minutes} мин` : ''}
            </div>
            {movie.countries.length > 0 && (
              <div className="truncate text-zinc-500">{movie.countries.join(', ')}</div>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
