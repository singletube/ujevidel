import type { Movie } from '../types'

const GRADIENTS = [
  'from-indigo-950 via-zinc-900 to-slate-950',
  'from-rose-950/70 via-zinc-900 to-zinc-950',
  'from-amber-950/60 via-zinc-900 to-stone-950',
  'from-cyan-950/70 via-zinc-900 to-slate-950',
  'from-emerald-950/60 via-zinc-900 to-zinc-950',
]

export function MoviePosterArt({ movie }: { movie: Movie }) {
  const bg = GRADIENTS[movie.id % GRADIENTS.length]

  return (
    <div className={`relative w-full h-52 sm:h-60 rounded-2xl overflow-hidden bg-gradient-to-br ${bg} border border-zinc-800/80`}>
      {movie.poster_url ? (
        <img
          src={movie.poster_url}
          alt={movie.title_ru}
          className="w-full h-full object-cover"
          loading="lazy"
        />
      ) : (
        <div className="absolute inset-0 flex flex-col justify-between p-4">
          <div className="flex items-center justify-between gap-2">
            <span className="text-[11px] uppercase tracking-widest text-zinc-400/90 font-semibold">
              {movie.release_year} {movie.runtime_minutes ? `• ${movie.runtime_minutes} мин` : ''}
            </span>
            <div className="flex items-center gap-1.5">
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
          </div>

          <div>
            <h2 className="text-2xl font-extrabold text-white leading-tight drop-shadow">
              {movie.title_ru}
            </h2>
            <p className="text-xs text-zinc-400 mt-0.5">{movie.title_orig}</p>
          </div>
        </div>
      )}

      {movie.poster_url && (
        <div className="absolute top-3 right-3 flex items-center gap-1.5">
          {movie.kp_rating != null && (
            <span className="px-2 py-0.5 rounded-md bg-black/75 backdrop-blur border border-orange-500/40 text-orange-300 text-xs font-bold">
              КП {movie.kp_rating.toFixed(1)}
            </span>
          )}
          {movie.imdb_rating != null && (
            <span className="px-2 py-0.5 rounded-md bg-black/75 backdrop-blur border border-amber-400/40 text-amber-200 text-xs font-bold">
              IMDb {movie.imdb_rating.toFixed(1)}
            </span>
          )}
        </div>
      )}
    </div>
  )
}
