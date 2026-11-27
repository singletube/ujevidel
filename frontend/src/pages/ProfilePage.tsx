import { useEffect, useState } from 'react'
import { Brain, LogOut, RefreshCw } from 'lucide-react'
import { api } from '../api'
import type { CollectionItem, TasteProfile, User } from '../types'

interface ProfilePageProps {
  user: User
  onLogout: () => void
}

export function ProfilePage({ user, onLogout }: ProfilePageProps) {
  const [profile, setProfile] = useState<TasteProfile | null>(null)
  const [collection, setCollection] = useState<CollectionItem[]>([])
  const [tab, setTab] = useState<'watched' | 'watchlist'>('watched')
  const [retrainMsg, setRetrainMsg] = useState<string | null>(null)
  const [training, setTraining] = useState(false)

  const loadData = async () => {
    const [p, col] = await Promise.all([api.getTasteProfile(), api.getCollection()])
    setProfile(p)
    setCollection(col)
  }

  useEffect(() => {
    void loadData()
  }, [])

  const handleRetrain = async () => {
    setTraining(true)
    setRetrainMsg(null)
    try {
      const res = await api.retrainModel()
      setRetrainMsg(
        `Модель обновлена (${res.device}), loss=${res.final_loss}, фильмов: ${res.movies_updated}`
      )
      await loadData()
    } finally {
      setTraining(false)
    }
  }

  const filtered = collection.filter((c) => c.rating.status === tab)

  return (
    <div className="max-w-2xl mx-auto px-3 pb-24 pt-3 space-y-4">
      <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-5 flex items-center justify-between gap-3">
        <div className="flex items-center gap-3">
          <div
            className="w-12 h-12 rounded-2xl flex items-center justify-center text-white font-bold text-lg"
            style={{ backgroundColor: user.avatar_color }}
          >
            {user.display_name.slice(0, 1).toUpperCase()}
          </div>
          <div>
            <h2 className="text-lg font-bold text-white">{user.display_name}</h2>
            <p className="text-xs text-zinc-400">@{user.username}</p>
          </div>
        </div>
        <button
          type="button"
          onClick={onLogout}
          className="px-3 py-2 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-xs font-medium flex items-center gap-1.5"
        >
          <LogOut className="w-3.5 h-3.5" />
          Выйти
        </button>
      </div>

      {profile && (
        <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-5 space-y-4">
          <div className="flex items-center justify-between gap-2">
            <h3 className="text-sm font-bold text-white flex items-center gap-2">
              <Brain className="w-4 h-4 text-indigo-400" />
              Нейросеть вкуса (PyTorch Two-Tower)
            </h3>
            <button
              type="button"
              disabled={training}
              onClick={() => void handleRetrain()}
              className="px-3 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold flex items-center gap-1.5 disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${training ? 'animate-spin' : ''}`} />
              {training ? 'Обучаем...' : 'Дообучить'}
            </button>
          </div>

          {retrainMsg && (
            <p className="text-xs text-emerald-300 bg-emerald-500/10 border border-emerald-500/30 rounded-xl px-3 py-2">
              {retrainMsg}
            </p>
          )}

          <div className="grid grid-cols-3 gap-2 text-center">
            <div className="rounded-2xl bg-zinc-950 border border-zinc-800 p-3">
              <div className="text-xl font-extrabold text-white">{profile.total_watched}</div>
              <div className="text-[11px] text-zinc-400">Просмотрено</div>
            </div>
            <div className="rounded-2xl bg-zinc-950 border border-zinc-800 p-3">
              <div className="text-xl font-extrabold text-amber-300">{profile.total_watchlist}</div>
              <div className="text-[11px] text-zinc-400">Буду смотреть</div>
            </div>
            <div className="rounded-2xl bg-zinc-950 border border-zinc-800 p-3">
              <div className="text-xl font-extrabold text-indigo-300">
                {profile.avg_score ?? '—'}
              </div>
              <div className="text-[11px] text-zinc-400">Средний балл</div>
            </div>
          </div>

          <div className="text-[11px] text-zinc-500">
            Статус модели: {profile.neural_model_ready ? 'Обучена' : 'Базовый режим'} • Устройство: {profile.device}
          </div>

          {profile.top_criteria.length > 0 && (
            <div>
              <div className="text-xs font-semibold text-zinc-300 mb-1.5">Что вы цените в кино</div>
              <div className="flex flex-wrap gap-1.5">
                {profile.top_criteria.map((c) => (
                  <span key={c.name} className="px-2.5 py-1 rounded-lg bg-indigo-500/15 text-indigo-300 text-xs">
                    {c.name}
                  </span>
                ))}
              </div>
            </div>
          )}

          {profile.top_directors.length > 0 && (
            <div>
              <div className="text-xs font-semibold text-zinc-300 mb-1.5">Любимые режиссеры</div>
              <div className="flex flex-wrap gap-1.5">
                {profile.top_directors.map((d) => (
                  <span key={d.name} className="px-2.5 py-1 rounded-lg bg-zinc-800 text-zinc-200 text-xs">
                    {d.name}
                  </span>
                ))}
              </div>
            </div>
          )}

          {profile.top_cinematographers.length > 0 && (
            <div>
              <div className="text-xs font-semibold text-zinc-300 mb-1.5">Любимые операторы</div>
              <div className="flex flex-wrap gap-1.5">
                {profile.top_cinematographers.map((c) => (
                  <span key={c.name} className="px-2.5 py-1 rounded-lg bg-zinc-800 text-zinc-200 text-xs">
                    {c.name}
                  </span>
                ))}
              </div>
            </div>
          )}
        </div>
      )}

      <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-4 space-y-3">
        <div className="grid grid-cols-2 gap-2 p-1 rounded-xl bg-zinc-950 border border-zinc-800">
          <button
            type="button"
            onClick={() => setTab('watched')}
            className={`py-2 rounded-lg text-xs font-semibold ${
              tab === 'watched' ? 'bg-indigo-600 text-white' : 'text-zinc-400'
            }`}
          >
            Уже видел
          </button>
          <button
            type="button"
            onClick={() => setTab('watchlist')}
            className={`py-2 rounded-lg text-xs font-semibold ${
              tab === 'watchlist' ? 'bg-amber-600 text-white' : 'text-zinc-400'
            }`}
          >
            Буду смотреть
          </button>
        </div>

        {filtered.length === 0 ? (
          <p className="text-xs text-zinc-500 text-center py-4">Список пока пуст</p>
        ) : (
          <div className="space-y-2">
            {filtered.map((item) => (
              <div
                key={item.rating.id}
                className="flex items-center justify-between gap-3 rounded-2xl bg-zinc-950/70 border border-zinc-800/80 px-3.5 py-2.5"
              >
                <div className="min-w-0">
                  <div className="text-sm font-semibold text-white truncate">
                    {item.movie.title_ru} ({item.movie.release_year})
                  </div>
                  <div className="text-[11px] text-zinc-400 truncate">
                    {item.movie.directors.join(', ')} • КП {item.movie.kp_rating ?? '—'} / IMDb{' '}
                    {item.movie.imdb_rating ?? '—'}
                  </div>
                </div>
                <div className="shrink-0 text-right">
                  {item.rating.score != null ? (
                    <span className="px-2.5 py-1 rounded-lg bg-indigo-500/20 text-indigo-300 text-xs font-bold">
                      {item.rating.score}/10
                    </span>
                  ) : (
                    <span className="text-xs text-zinc-400">
                      {item.rating.quick_verdict === 'like'
                        ? '👍'
                        : item.rating.quick_verdict === 'dislike'
                          ? '👎'
                          : '🔖'}
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
