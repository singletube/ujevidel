import { useEffect, useState } from 'react'
import { ArrowRight, Crown, Loader2, Users } from 'lucide-react'
import { api, setToken } from '../api'
import type { TeamPreview, User } from '../types'

interface Props {
  code: string
  currentUser: User | null
  onJoined: (user: User, code: string) => void
  onSkip: () => void
}

/**
 * Экран входа в комнату по ссылке-приглашению.
 *
 * Если пользователь уже авторизован — просто добавляем его в комнату.
 * Если нет — создаём гостевой аккаунт по имени, без email и пароля.
 */
export function JoinTeamScreen({ code, currentUser, onJoined, onSkip }: Props) {
  const [preview, setPreview] = useState<TeamPreview | null>(null)
  const [displayName, setDisplayName] = useState('')
  const [loading, setLoading] = useState(true)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    let alive = true
    api
      .getTeamPreview(code)
      .then((data) => {
        if (alive) setPreview(data)
      })
      .catch(() => {
        if (alive) setError('Комната не найдена или ссылка устарела')
      })
      .finally(() => {
        if (alive) setLoading(false)
      })
    return () => {
      alive = false
    }
  }, [code])

  const handleJoin = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!preview || submitting) return
    setSubmitting(true)
    setError(null)
    try {
      if (currentUser) {
        await api.joinTeam(preview.code)
        onJoined(currentUser, preview.code)
      } else {
        const res = await api.joinTeamAsGuest(
          preview.code,
          displayName.trim() || 'Гость'
        )
        setToken(res.access_token)
        onJoined(res.user, preview.code)
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось войти в комнату')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center p-4 bg-gradient-to-br from-zinc-950 via-zinc-900 to-indigo-950/40">
      <div className="w-full max-w-md rounded-3xl border border-zinc-800 bg-zinc-900/80 backdrop-blur-xl p-6 sm:p-8 shadow-2xl space-y-5">
        <div className="flex items-center gap-3">
          <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-indigo-500 to-pink-500 flex items-center justify-center shadow-lg shadow-indigo-500/20">
            <Users className="w-6 h-6 text-white" />
          </div>
          <div className="min-w-0">
            <h1 className="text-xl font-bold tracking-tight text-white">
              Приглашение в киновечер
            </h1>
            <p className="text-xs text-zinc-400">
              Подберём фильм, который понравится всем
            </p>
          </div>
        </div>

        {loading ? (
          <div className="flex items-center gap-2 text-sm text-zinc-400 py-6 justify-center">
            <Loader2 className="w-4 h-4 animate-spin text-indigo-400" />
            Загружаем комнату...
          </div>
        ) : preview ? (
          <div className="rounded-2xl bg-zinc-950/70 border border-zinc-800 p-4 space-y-2">
            <div className="text-base font-bold text-white">{preview.name}</div>
            <div className="text-xs text-zinc-400 flex items-center gap-1.5">
              <Crown className="w-3.5 h-3.5 text-amber-400" />
              Организатор: {preview.host_display_name}
            </div>
            <div className="text-xs text-zinc-400 flex items-center gap-1.5">
              <Users className="w-3.5 h-3.5 text-indigo-400" />
              Участников: {preview.member_count}
            </div>
            {preview.vibe_prompt && (
              <div className="text-xs text-zinc-300 pt-1">
                Пожелание: «{preview.vibe_prompt}»
              </div>
            )}
            <div className="text-[11px] text-zinc-500 font-mono pt-1">
              Код комнаты: {preview.code}
            </div>
          </div>
        ) : null}

        {error && (
          <div className="rounded-xl bg-red-500/10 border border-red-500/30 px-3.5 py-2.5 text-xs text-red-300">
            {error}
          </div>
        )}

        {preview && (
          <form onSubmit={handleJoin} className="space-y-3">
            {currentUser ? (
              <p className="text-xs text-zinc-400">
                Вы вошли как{' '}
                <span className="text-zinc-200 font-semibold">
                  {currentUser.display_name}
                </span>
                . Присоединимся к комнате?
              </p>
            ) : (
              <div>
                <label className="block text-xs font-medium text-zinc-400 mb-1">
                  Как вас показать участникам?
                </label>
                <input
                  type="text"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  maxLength={60}
                  placeholder="Например, Аня"
                  className="w-full rounded-xl bg-zinc-950 border border-zinc-800 px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-indigo-500"
                />
                <p className="text-[11px] text-zinc-500 mt-1.5">
                  Регистрация не нужна — создадим гостевой профиль.
                </p>
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="w-full py-3 rounded-xl bg-gradient-to-r from-indigo-600 to-pink-600 hover:from-indigo-500 hover:to-pink-500 text-white font-semibold text-sm transition disabled:opacity-50 shadow-lg shadow-indigo-500/20 flex items-center justify-center gap-2"
            >
              {submitting ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  Входим...
                </>
              ) : (
                <>
                  Присоединиться
                  <ArrowRight className="w-4 h-4" />
                </>
              )}
            </button>
          </form>
        )}

        <button
          type="button"
          onClick={onSkip}
          className="w-full text-center text-[11px] text-zinc-500 hover:text-zinc-300 py-1"
        >
          Продолжить без комнаты
        </button>
      </div>
    </div>
  )
}
