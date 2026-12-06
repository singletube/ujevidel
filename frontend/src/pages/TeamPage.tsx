import { useEffect, useRef, useState } from 'react'
import { Copy, Crown, PartyPopper, Play, Share2, ThumbsDown, ThumbsUp, Users } from 'lucide-react'
import { api, getToken } from '../api'
import { MoviePosterArt } from '../components/MoviePosterArt'
import type { TeamState, User } from '../types'

interface TeamPageProps {
  currentUser: User
  initialCode?: string | null
  onCodeConsumed?: () => void
}

export function TeamPage({ currentUser, initialCode, onCodeConsumed }: TeamPageProps) {
  const [team, setTeam] = useState<TeamState | null>(null)
  const [teamName, setTeamName] = useState('Киновечер')
  const [vibePrompt, setVibePrompt] = useState('')
  const [allowRewatch, setAllowRewatch] = useState(false)
  const [joinCode, setJoinCode] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [copied, setCopied] = useState(false)
  const [inviteCopied, setInviteCopied] = useState(false)
  const wsRef = useRef<WebSocket | null>(null)

  // Автовход в комнату по ссылке-приглашению (?join=CODE).
  useEffect(() => {
    if (!initialCode) return
    let alive = true
    setError(null)
    api
      .joinTeam(initialCode.trim().toUpperCase())
      .then((joined) => {
        if (!alive) return
        setTeam(joined)
        setVibePrompt(joined.vibe_prompt)
        onCodeConsumed?.()
      })
      .catch((err) => {
        if (!alive) return
        setError(err instanceof Error ? err.message : 'Комната не найдена')
        onCodeConsumed?.()
      })
    return () => {
      alive = false
    }
  }, [initialCode])

  useEffect(() => {
    if (!team?.code) return
    const token = getToken()
    if (!token) return

    const proto = window.location.protocol === 'https:' ? 'wss:' : 'ws:'
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/teams/${team.code}?token=${encodeURIComponent(token)}`)
    wsRef.current = ws

    ws.onmessage = (evt) => {
      try {
        const msg = JSON.parse(evt.data)
        if (msg.type === 'team_updated' && msg.state) {
          setTeam(msg.state as TeamState)
        }
      } catch {
        // ignore
      }
    }

    return () => {
      ws.close()
      wsRef.current = null
    }
  }, [team?.code])

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    try {
      const created = await api.createTeam({
        name: teamName,
        vibe_prompt: vibePrompt,
        allow_rewatch: allowRewatch,
      })
      setTeam(created)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Ошибка создания комнаты')
    }
  }

  const handleJoin = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    try {
      const joined = await api.joinTeam(joinCode.trim().toUpperCase())
      setTeam(joined)
      setVibePrompt(joined.vibe_prompt)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Комната не найдена')
    }
  }

  const handleGenerate = async () => {
    if (!team) return
    setError(null)
    const updated = await api.generateTeamDeck(team.code, {
      vibe_prompt: vibePrompt,
      allow_rewatch: allowRewatch,
      limit: 10,
    })
    setTeam(updated)
  }

  const handleVote = async (movieId: number, vote: 'like' | 'dislike') => {
    if (!team) return
    const updated = await api.voteTeamMovie(team.code, { movie_id: movieId, vote })
    setTeam(updated)
  }

  const copyCode = async () => {
    if (!team) return
    await navigator.clipboard.writeText(team.code)
    setCopied(true)
    setTimeout(() => setCopied(false), 1800)
  }

  const shareInvite = async () => {
    if (!team) return
    const url = `${window.location.origin}/?join=${team.code}`
    if (navigator.share) {
      try {
        await navigator.share({
          title: 'Киновечер в УжеВидел',
          text: `Присоединяйся к комнате «${team.name}» и выбери фильм вместе`,
          url,
        })
        return
      } catch {
        // Пользователь отменил системный шаринг — просто копируем ссылку.
      }
    }
    await navigator.clipboard.writeText(url)
    setInviteCopied(true)
    setTimeout(() => setInviteCopied(false), 1800)
  }

  if (!team) {
    return (
      <div className="max-w-lg mx-auto px-3 pb-24 pt-3 space-y-4">
        <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-5 space-y-4">
          <div className="flex items-center gap-2.5">
            <Users className="w-5 h-5 text-pink-400" />
            <h2 className="text-lg font-bold text-white">Собрать братву на фильм</h2>
          </div>
          <p className="text-xs text-zinc-400">
            Создайте комнату и скиньте код друзьям. Алгоритм <b>Least Misery</b> подберет фильмы,
            которые никто из вас еще не видел и которые понравятся каждому.
          </p>

          <form onSubmit={handleCreate} className="space-y-3">
            <input
              type="text"
              required
              value={teamName}
              onChange={(e) => setTeamName(e.target.value)}
              placeholder="Название комнаты"
              className="w-full rounded-xl bg-zinc-950 border border-zinc-800 px-3.5 py-2.5 text-sm text-white"
            />
            <input
              type="text"
              value={vibePrompt}
              onChange={(e) => setVibePrompt(e.target.value)}
              placeholder="Пожелание на вечер (напр. осенний триллер)"
              className="w-full rounded-xl bg-zinc-950 border border-zinc-800 px-3.5 py-2.5 text-sm text-white"
            />
            <label className="flex items-center gap-2 text-xs text-zinc-300">
              <input
                type="checkbox"
                checked={allowRewatch}
                onChange={(e) => setAllowRewatch(e.target.checked)}
                className="rounded border-zinc-700 bg-zinc-950"
              />
              Разрешить пересмотр фильмов, если их все лайкнули
            </label>
            <button
              type="submit"
              className="w-full py-2.5 rounded-xl bg-gradient-to-r from-indigo-600 to-pink-600 text-white text-sm font-semibold"
            >
              Создать комнату
            </button>
          </form>
        </div>

        <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-5 space-y-3">
          <h3 className="text-sm font-bold text-white">Или войти по коду друга</h3>
          <form onSubmit={handleJoin} className="flex gap-2">
            <input
              type="text"
              required
              value={joinCode}
              onChange={(e) => setJoinCode(e.target.value.toUpperCase())}
              placeholder="Код, напр. KINO42"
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

  return (
    <div className="max-w-2xl mx-auto px-3 pb-24 pt-3 space-y-4">
      <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h2 className="text-lg font-bold text-white">{team.name}</h2>
            <p className="text-xs text-zinc-400">Участников: {team.members.length}</p>
          </div>
          <button
            type="button"
            onClick={() => void copyCode()}
            className="px-3 py-1.5 rounded-xl bg-zinc-950 border border-zinc-700 text-indigo-300 text-sm font-mono font-bold flex items-center gap-1.5"
          >
            {team.code}
            <Copy className="w-3.5 h-3.5" />
            {copied && <span className="text-[10px] text-emerald-400">Ок</span>}
          </button>
        </div>

        <div className="flex flex-wrap gap-2">
          {team.members.map((m) => (
            <div
              key={m.user_id}
              className="flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-zinc-950 border border-zinc-800 text-xs text-zinc-200"
            >
              <span
                className="w-2.5 h-2.5 rounded-full"
                style={{ backgroundColor: m.avatar_color }}
              />
              <span>{m.display_name}</span>
              {m.user_id === team.host_user_id && <Crown className="w-3 h-3 text-amber-400" />}
            </div>
          ))}
        </div>

        <button
          type="button"
          onClick={() => void shareInvite()}
          className="w-full py-2 rounded-xl bg-indigo-500/10 hover:bg-indigo-500/20 border border-indigo-500/30 text-indigo-300 text-xs font-semibold flex items-center justify-center gap-1.5"
        >
          <Share2 className="w-3.5 h-3.5" />
          {inviteCopied ? 'Ссылка скопирована' : 'Пригласить по ссылке'}
        </button>

        <div className="flex gap-2 pt-1">
          <input
            type="text"
            value={vibePrompt}
            onChange={(e) => setVibePrompt(e.target.value)}
            placeholder="Вайб для команды (напр. мрачный триллер)"
            className="flex-1 rounded-xl bg-zinc-950 border border-zinc-800 px-3 py-2 text-xs text-white"
          />
          <button
            type="button"
            onClick={() => void handleGenerate()}
            className="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold flex items-center gap-1.5"
          >
            <Play className="w-3.5 h-3.5" />
            Подобрать колоду
          </button>
        </div>
      </div>

      {team.status === 'matched' && team.matched_movie && (
        <div className="rounded-3xl border-2 border-emerald-500/60 bg-emerald-950/20 p-5 space-y-3">
          <div className="flex items-center gap-2 text-emerald-300 font-bold text-base">
            <PartyPopper className="w-5 h-5" />
            Мэтч! Вся братва выбрала фильм на вечер:
          </div>
          <MoviePosterArt movie={team.matched_movie} />
          <p className="text-xs text-zinc-300">{team.matched_movie.overview}</p>
        </div>
      )}

      {team.candidates.length > 0 && (
        <div className="space-y-3">
          {team.candidates.map((cand) => {
            const myLike = cand.liked_by_user_ids.includes(currentUser.id)
            const myDislike = cand.disliked_by_user_ids.includes(currentUser.id)

            return (
              <div
                key={cand.movie.id}
                className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-3.5 space-y-3"
              >
                <MoviePosterArt movie={cand.movie} />
                <div className="flex items-center justify-between gap-2 text-xs flex-wrap">
                  <span className="text-indigo-300 font-bold">
                    TeamScore: {Math.round(cand.team_score * 100)}% (мин. {Math.round(cand.min_user_score * 100)}%)
                  </span>
                  <span className="flex items-center gap-1.5">
                    {cand.favorite_actor_hits > 0 && (
                      <span className="px-2 py-0.5 rounded-full bg-rose-500/15 border border-rose-500/30 text-rose-300 text-[10px] font-bold">
                        ❤️ Любимый актер
                      </span>
                    )}
                    <span className="text-zinc-400">
                      Лайков: {cand.liked_by_user_ids.length}/{team.members.length}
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
                    Буду смотреть!
                  </button>
                </div>
              </div>
            )
          })}
        </div>
      )}
    </div>
  )
}
