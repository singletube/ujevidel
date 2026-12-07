import { useEffect, useState } from 'react'
import { Film, Star } from 'lucide-react'
import type { Movie } from '../types'

const GRADIENTS = [
  'from-indigo-950 via-zinc-900 to-slate-950',
  'from-rose-950/80 via-zinc-900 to-zinc-950',
  'from-amber-950/70 via-zinc-900 to-stone-950',
  'from-cyan-950/80 via-zinc-900 to-slate-950',
  'from-emerald-950/70 via-zinc-900 to-zinc-950',
  'from-violet-950/80 via-zinc-900 to-zinc-950',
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

export function MoviePosterArt({
  movie,
  large = false,
  posterOnly = false,
}: {
  movie: Movie
  large?: boolean
  posterOnly?: boolean
}) {
  const bg = GRADIENTS[movie.id % GRADIENTS.length]
  const candidates = getMoviePosterCandidates(movie)
  const [urlIdx, setUrlIdx] = useState(0)

  useEffect(() => {
    setUrlIdx(0)
  }, [movie.id, movie.poster_url, movie.kp_id])

  const activeUrl = candidates[urlIdx] ?? null
  const rating = movie.kp_rating ?? movie.imdb_rating

  if (posterOnly) {
    return (
      <div
        className={`relative w-full max-w-[260px] mx-auto rounded-2xl overflow-hidden bg-gradient-to-br ${bg} border border-white/10 shadow-2xl shadow-black/50 aspect-[2/3] flex items-center justify-center`}
      >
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
          <Film className="w-14 h-14 text-zinc-500" />
        )}
      </div>
    )
  }

  return (
    <div
      className={`relative w-full rounded-2xl overflow-hidden bg-gradient-to-br ${bg} border border-white/10 ${
        large ? 'p-4 sm:p-5' : 'p-3.5'
      }`}
    >
      {/* Размытый фон из постера для атмосферы */}
      {activeUrl && (
        <img
          src={activeUrl}
          alt=""
          referrerPolicy="no-referrer"
          className="absolute inset-0 w-full h-full object-cover blur-2xl scale-125 opacity-30 pointer-events-none select-none"
        />
      )}
      <div className="absolute inset-0 bg-gradient-to-t from-black/50 via-transparent to-black/20 pointer-events-none" />

      <div className={`relative z-10 flex items-stretch ${large ? 'gap-4 sm:gap-5' : 'gap-3.5'}`}>
        <div
          className={`shrink-0 rounded-xl overflow-hidden bg-zinc-950/90 border border-white/15 shadow-2xl shadow-black/50 flex items-center justify-center group ${
            large ? 'w-36 sm:w-44' : 'w-24 sm:w-28'
          } aspect-[2/3]`}
        >
          {activeUrl ? (
            <img
              src={activeUrl}
              alt={movie.title_ru}
              referrerPolicy="no-referrer"
              loading="lazy"
              onError={() => setUrlIdx((i) => i + 1)}
              className="w-full h-full object-cover transition duration-500 group-hover:scale-105"
            />
          ) : (
            <Film className={large ? 'w-12 h-12 text-zinc-500' : 'w-8 h-8'} />
          )}
        </div>

        <div className="flex-1 min-w-0 flex flex-col justify-between py-0.5">
          <div>
            {!large && (
              <div className="flex flex-wrap items-center gap-1.5 mb-2">
                {movie.kp_rating != null && (
                  <span className="px-2 py-0.5 rounded-md bg-orange-500/20 border border-orange-500/40 text-orange-200 text-xs font-bold">
                    КП {movie.kp_rating.toFixed(1)}
                  </span>
                )}
                {movie.imdb_rating != null && (
                  <span className="px-2 py-0.5 rounded-md bg-amber-400/20 border border-amber-400/40 text-amber-200 text-xs font-bold">
                    IMDb {movie.imdb_rating.toFixed(1)}
                  </span>
                )}
                {rating != null && (
                  <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded-md bg-white/10 text-amber-200 text-[11px] font-bold">
                    <Star className="w-3 h-3 fill-amber-300 text-amber-300" />
                    {rating.toFixed(1)}
                  </span>
                )}
              </div>
            )}

            <h2
              className={`font-extrabold text-white leading-tight break-words line-clamp-3 drop-shadow ${
                large ? 'text-2xl sm:text-3xl' : 'text-base sm:text-lg'
              }`}
            >
              {movie.title_ru}
            </h2>
            <p
              className={`text-zinc-400 mt-1.5 truncate ${
                large ? 'text-sm sm:text-base' : 'text-xs'
              }`}
            >
              {movie.title_orig}
            </p>
          </div>

          <div
            className={`text-zinc-400 space-y-1.5 pt-3 ${
              large ? 'text-sm sm:text-base' : 'text-[11px]'
            }`}
          >
            <div className="font-semibold text-zinc-200">
              {movie.release_year}
              {movie.runtime_minutes ? ` • ${movie.runtime_minutes} мин` : ''}
            </div>
            {movie.countries.length > 0 && (
              <div className="text-zinc-400 leading-snug">{movie.countries.join(', ')}</div>
            )}
          </div>
        </div>
      </div>

      {/* Крупные рейтинги под постером — только на большой карточке */}
      {large && (movie.kp_rating != null || movie.imdb_rating != null) && (
        <div className="relative z-10 mt-3 grid grid-cols-2 gap-2.5">
          {movie.kp_rating != null && (
            <div className="rounded-xl bg-orange-500/10 border border-orange-500/30 px-3.5 py-2.5">
              <div className="text-[11px] sm:text-xs uppercase tracking-wide text-orange-300/80 font-bold">
                Кинопоиск
              </div>
              <div className="text-2xl sm:text-3xl font-black text-orange-200 leading-none mt-1">
                {movie.kp_rating.toFixed(1)}
              </div>
            </div>
          )}
          {movie.imdb_rating != null && (
            <div className="rounded-xl bg-amber-400/10 border border-amber-400/30 px-3.5 py-2.5">
              <div className="text-[11px] sm:text-xs uppercase tracking-wide text-amber-300/80 font-bold">
                IMDb
              </div>
              <div className="text-2xl sm:text-3xl font-black text-amber-200 leading-none mt-1">
                {movie.imdb_rating.toFixed(1)}
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  )
}
