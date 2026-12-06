import { useEffect, useRef, useState } from 'react'
import {
  Copy,
  Heart,
  Loader2,
  LogOut,
  PartyPopper,
  Play,
  Share2,
  ThumbsDown,
  ThumbsUp,
} from 'lucide-react'
import { api, getToken } from '../api'
import { MoviePosterArt } from '../components/MoviePosterArt'
import type { PairState, User } from '../types'

interface PairPageProps {
  currentUser: User
  initialCode?: string | null
  onCodeConsumed?: () => void
}

/**
 * Постоянный режим «Пара»: двое участников, общая колода и голоса.
 *
 * В отличие от комнаты «Братва», пара сохраняется между вечерами: код и
 * участники не меняются, а колода пересобирается под настроение.
 */
export function PairPage({ currentUser, initialCode, onCodeConsumed }: PairPageProps) {
  const [pair, setPair] = useState<PairState | null>(null)
  const [loading, setLoading] = useState(true)
  const [name, setName] = useState('Наша пара')
  const [vibePrompt, setVibePrompt] = useState('')
  const [allowRewatch, setAllowRewatch] = useState(false)
  const [joinCode, setJoinCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const [inviteCopied, setInviteCopied] = useState(false)
  const wsRef = useRef<WebSocket | null>(null)

  // Первичная загрузка: либо входим по ссылке, либо показываем свою пару.
  useEffect(() => {
    let alive = true
    setLoading(true)
    setError(null)

    const load = async () => {
      try {
        if (initialCode) {
          const joined = await api.joinPair(initialCode.trim().toUpperCase())
          if (!alive) return
          setPair(joined)
          setVibePrompt(joined.vibe_prompt)
          onCodeConsumed?.()
        } else {
          const mine = await api.getMyPair()
          if (!alive) return
          setPair(mine)
          if (mine) setVibePrompt(mine.vibe_prompt)
        }
      } catch (err) {
        if (!alive) return
        setError(err instanceof Error ? err.message : 'Не удалось загрузить пару')
        onCodeConsumed?.()
      } finally {
        if (alive) setLoading(false)
      }
    }

    void load()
    return () => {
      alive = false
    }
  }, [initialCode])

  // Живые обновления: партнёр сгенерировал колоду или проголосовал.
  useEffect(() => {
    if (!pair?.code) return
    const token = getToken()
    if (!token) return

    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const ws = new WebSocket(
      `${proto}//${window.location.host}/ws/pairs/${pair.code}?token=${encodeURIComponent(token)}`
    )
    wsRef.current = ws

    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data)
        if (msg.type === 'pair_updated' && msg.state) {
          const next = msg.state as PairState
          setPair(next)
          setVibePrompt(next.vibe_prompt)
        } else if (msg.type === 'pair_dissolved') {
          setPair(null)
          setError('Партнёр покинул пару')
        }
      } catch {
        // ignore
      }
    }

    return () => {
      ws.close()
      wsRef.current = null
    }
  }, [pair?.code])

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    try {
      const created = await api.createPair({
        name: name.trim() || 'Наша пара',
        vibe_prompt: vibePrompt,
        allow_rewatch: allowRewatch,
      })
      setPair(created)
      setVibePrompt(created.vibe_prompt)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось создать пару')
    }
  }

  const handleJoin = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    try {
      const joined = await api.joinPair(joinCode.trim().toUpperCase())
      setPair(joined)
      setVibePrompt(joined.vibe_prompt)
      setJoinCode('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Пара не найдена')
    }
  }

  const handleGenerate = async () => {
    if (!pair) return
    setError(null)
    try {
      const updated = await api.generatePairDeck(pair.code, {
        vibe_prompt: vibePrompt,
        allow_rewatch: allowRewatch,
        limit: 10,
      })
      setPair(updated)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось собрать колоду')
    }
  }

  const handleVote = async (movieId: number, vote: 'like' | 'dislike') => {
    if (!pair) return
    setError(null)
    try {
      const updated = await api.votePairMovie(pair.code, { movie_id: movieId, vote })
      setPair(updated)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось сохранить голос')
    }
  }

  const handleLeave = async () => {
    if (!pair) return
    const confirmed = window.confirm(
      pair.members.length > 1
        ? 'Покинуть пару? Партнёр останется один, а колода сбросится.'
        : 'Распустить пару?'
    )
    if (!confirmed) return
    setError(null)
    try {
      await api.leavePair(pair.code)
      setPair(null)
      setVibePrompt('')
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось покинуть пару')
    }
  }

  const copyCode = async () => {
    if (!pair) return
    await navigator.clipboard.writeText(pair.code)
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }

  const shareInvite = async () => {
    if (!pair) return
    const url = `${window.location.origin}/?pair=${pair.code}`
    if (navigator.share) {
      try {
        await navigator.share({
          title: 'Пара в УжеВидел',
          text: `Присоединяйся к паре «${pair.name}» — подберём фильм, который понравится нам обоим`,
          url,
        })
        return
      } catch {
        // Пользователь отменил шаринг — копируем ссылку.
      }
    }
    await navigator.clipboard.writeText(url)
    setInviteCopied(true)
    setTimeout(() => setInviteCopied(false), 1800)
  }

  if (loading) {
    return (
      <div className="max-w-lg mx-auto px-3 pb-24 pt-10 flex items-center justify-center gap-2 text-sm text-zinc-400">
        <Loader2 className="w-4 h-4 animate-spin text-pink-400" />
        Загружаем вашу пару...
      </div>
    )
  }

  if (!pair) {
    return (
      <div className="max-w-lg mx-auto px-3 pb-24 pt-3 space-y-4">
        <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-5 space-y-4">
          <div className="flex items-center gap-2.5">
            <Heart className="w-5 h-5 text-pink-400" />
            <h2 className="text-lg font-bold text-white">Фильм на двоих</h2>
          </div>
          <p className="text-xs text-zinc-400">
            Постоянная пара: пригласите близкого человека один раз, а дальше
            подбирайте кино под настроение. Алгоритм <b>Least Misery</b> не даст
            выбрать фильм, который будет скучен одному из вас.
          </p>

          <form onSubmit={handleCreate} className="space-y-3">
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Название пары"
              className="w-full rounded-xl bg-zinc-950 border border-zinc-800 px-3.5 py-2.5 text-sm text-white"
            />
            <input
              type="text"
              value={vibePrompt}
              onChange={(e) => setVibePrompt(e.target.value)}
              placeholder="Настроение (напр. тёплая комедия)"
              className="w-full rounded-xl bg-zinc-950 border border-zinc-800 px-3.5 py-2.5 text-sm text-white"
            />
            <label className="flex items-center gap-2 text-xs text-zinc-300">
              <input
                type="checkbox"
                checked={allowRewatch}
                onChange={(e) => setAllowRewatch(e.target.checked)}
                className="rounded border-zinc-700 bg-zinc-950"
              />
              Разрешить фильмы, которые вы уже видели
            </label>
            <button
              type="submit"
              className="w-full py-2.5 rounded-xl bg-gradient-to-r from-pink-600 to-indigo-600 text-white text-sm font-semibold"
            >
              Создать пару
            </button>
          </form>
        </div>

        <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-5 space-y-3">
          <h3 className="text-sm font-bold text-white">Или войти по коду партнёра</h3>
          <form onSubmit={handleJoin} className="flex gap-2">
            <input
              type="text"
              required
              value={joinCode}
              onChange={(e) => setJoinCode(e.target.value.toUpperCase())}
              placeholder="Код, напр. AB12CD34"
              className="flex-1 rounded-xl bg-zinc-950 border border-zinc-800 px-3.5 py-2.5 text-sm text-white uppercase tracking-widest"
            />
            <button
              type="submit"
              className="px-4 py-2.5 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-white text-sm font-semibold"
            >
              Войти
            </button>
          </form>
          {error && <p className="text-xs text-rose-400">{error}</p>}
        </div>
      </div>
    )
  }

  const waitingForPartner = pair.members.length < 2

  return (
    <div className="max-w-2xl mx-auto px-3 pb-24 pt-3 space-y-4">
      <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <h2 className="text-lg font-bold text-white flex items-center gap-2">
              <Heart className="w-4 h-4 text-pink-400" />
              {pair.name}
            </h2>
            <p className="text-xs text-zinc-400">
              {waitingForPartner ? 'Ждём второго участника' : 'Пара собрана'}
            </p>
          </div>
          <button
            type="button"
            onClick={() => void copyCode()}
            className="px-3 py-1.5 rounded-xl bg-zinc-950 border border-zinc-700 text-pink-300 text-sm font-mono font-bold flex items-center gap-1.5"
          >
            {pair.code}
            <Copy className="w-3.5 h-3.5" />
            {copied && <span className="text-[10px] text-emerald-400">Ок</span>}
          </button>
        </div>

        <div className="flex flex-wrap gap-2">
          {pair.members.map((m) => (
            <div
              key={m.user_id}
              className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-zinc-950 border border-zinc-800 text-xs text-zinc-200"
            >
              <span
                className="w-2.5 h-2.5 rounded-full"
                style={{ backgroundColor: m.avatar_color }}
              />
              <span>{m.display_name}</span>
              {m.user_id === currentUser.id && (
                <span className="text-[10px] text-zinc-500">это вы</span>
              )}
            </div>
          ))}
        </div>

        {waitingForPartner ? (
          <div className="rounded-2xl border border-pink-500/30 bg-pink-500/5 p-3 space-y-2">
            <p className="text-xs text-zinc-300">
              Отправьте партнёру ссылку или код. Как только он войдёт, здесь
              появится общая колода.
            </p>
            <button
              type="button"
              onClick={() => void shareInvite()}
              className="w-full py-2 rounded-xl bg-pink-500/10 hover:bg-pink-500/20 border border-pink-500/30 text-pink-300 text-xs font-semibold flex items-center justify-center gap-1.5"
            >
              <Share2 className="w-3.5 h-3.5" />
              {inviteCopied ? 'Ссылка скопирована' : 'Пригласить партнёра'}
            </button>
          </div>
        ) : (
          <div className="flex gap-2 pt-1">
            <input
              type="text"
              value={vibePrompt}
              onChange={(e) => setVibePrompt(e.target.value)}
              placeholder="Настроение (напр. мрачный триллер)"
              className="flex-1 rounded-xl bg-zinc-950 border border-zinc-800 px-3 py-2 text-xs text-white"
            />
            <button
              type="button"
              onClick={() => void handleGenerate()}
              className="px-3.5 py-2 rounded-xl bg-pink-600 hover:bg-pink-500 text-white text-xs font-semibold flex items-center gap-1.5"
            >
              <Play className="w-3.5 h-3.5" />
              Подобрать
            </button>
          </div>
        )}

        {!waitingForPartner && (
          <label className="flex items-center gap-2 text-xs text-zinc-300">
            <input
              type="checkbox"
              checked={allowRewatch}
              onChange={(e) => setAllowRewatch(e.target.checked)}
              className="rounded border-zinc-700 bg-zinc-950"
            />
            Разрешить фильмы, которые вы уже видели
          </label>
        )}

        {error && (
          <div className="rounded-xl bg-red-500/10 border border-red-500/30 px-3.5 py-2.5 text-xs text-red-300">
            {error}
          </div>
        )}
      </div>

      {pair.status === 'matched' && pair.matched_movie && (
        <div className="rounded-3xl border-2 border-pink-500/60 bg-pink-950/20 p-5 space-y-3">
          <div className="flex items-center gap-2 text-pink-300 font-bold text-base">
            <PartyPopper className="w-5 h-5" />
            Мэтч! Вы оба выбрали:
          </div>
          <MoviePosterArt movie={pair.matched_movie} />
          <p className="text-xs text-zinc-300">{pair.matched_movie.overview}</p>
        </div>
      )}

      {pair.candidates.length > 0 && (
        <div className="space-y-3">
          {pair.candidates.map((cand) => {
            const myLike = cand.liked_by_user_ids.includes(currentUser.id)
            const myDislike = cand.disliked_by_user_ids.includes(currentUser.id)

            return (
              <div
                key={cand.movie.id}
                className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-3.5 space-y-3"
              >
                <MoviePosterArt movie={cand.movie} />
                <div className="flex items-center justify-between gap-2 text-xs flex-wrap">
                  <span className="text-pink-300 font-bold">
                    Для двоих: {Math.round(cand.team_score * 100)}% (мин.{' '}
                    {Math.round(cand.min_user_score * 100)}%)
                  </span>
                  <span className="flex items-center gap-1.5">
                    {cand.favorite_actor_hits > 0 && (
                      <span className="px-2 py-0.5 rounded-full bg-rose-500/15 border border-rose-500/30 text-rose-300 text-[10px] font-bold">
                        ❤️ Любимый актёр
                      </span>
                    )}
                    <span className="text-zinc-400">
                      Лайков: {cand.liked_by_user_ids.length}/{pair.members.length}
                    </span>
                  </span>
                </div>

                <div className="flex flex-wrap gap-1.5">
                  {cand.reasons.map((r) => (
                    <span
                      key={r}
                      className="px-2 py-0.5 rounded-md bg-zinc-800 text-zinc-300 text-[11px]"
                    >
                      {r}
                    </span>
                  ))}
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <button
                    type="button"
                    onClick={() => void handleVote(cand.movie.id, 'dislike')}
                    className={`py-2 rounded-xl border text-xs font-semibold flex items-center justify-center gap-1.5 transition ${
                      myDislike
                        ? 'bg-rose-500/30 border-rose-400 text-rose-200'
                        : 'bg-zinc-950 border-zinc-800 text-zinc-300 hover:bg-zinc-800'
                    }`}
                  >
                    <ThumbsDown className="w-3.5 h-3.5" />
                    Пас
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleVote(cand.movie.id, 'like')}
                    className={`py-2 rounded-xl border text-xs font-semibold flex items-center justify-center gap-1.5 transition ${
                      myLike
                        ? 'bg-emerald-500/30 border-emerald-400 text-emerald-200'
                        : 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300 hover:bg-emerald-500/20'
                    }`}
                  >
                    <ThumbsUp className="w-3.5 h-3.5" />
                    Хочу смотреть
                  </button>
                </div>
              </div>
            )
          })}
        </div>
      )}

      <button
        type="button"
        onClick={() => void handleLeave()}
        className="w-full py-2.5 rounded-xl border border-zinc-800 text-zinc-500 hover:text-rose-300 hover:border-rose-500/30 text-xs font-medium flex items-center justify-center gap-1.5"
      >
        <LogOut className="w-3.5 h-3.5" />
        {waitingForPartner ? 'Распустить пару' : 'Покинуть пару'}
      </button>
    </div>
  )
}
