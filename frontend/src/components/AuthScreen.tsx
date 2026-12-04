import { useState } from 'react'
import { Film, Sparkles } from 'lucide-react'
import { api, setToken } from '../api'
import type { User } from '../types'

interface AuthModalProps {
  onSuccess: (user: User) => void
}

function readReferralCode(): string {
  const raw = new URLSearchParams(window.location.search).get('ref')
  return raw?.trim().toUpperCase() ?? ''
}

function clearReferralParam(): void {
  const url = new URL(window.location.href)
  if (!url.searchParams.has('ref')) return
  url.searchParams.delete('ref')
  window.history.replaceState(
    {},
    '',
    `${url.pathname}${url.search}${url.hash}`
  )
}

export function AuthScreen({ onSuccess }: AuthModalProps) {
  const [mode, setMode] = useState<'login' | 'register'>('register')
  const [username, setUsername] = useState('')
  const [email, setEmail] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [password, setPassword] = useState('')
  const [referralCode, setReferralCode] = useState(() => readReferralCode())
  const [error, setError] = useState<string | null>(null)
  const [loading, setLoading] = useState(false)

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault()
    setError(null)
    setLoading(true)
    try {
      const res =
        mode === 'register'
          ? await api.register({
              username,
              email,
              display_name: displayName || username,
              password,
              referral_code: referralCode.trim() || undefined,
            })
          : await api.login({
              username_or_email: username,
              password,
            })
      setToken(res.access_token)
      clearReferralParam()
      onSuccess(res.user)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Не удалось войти')
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="min-h-screen flex items-center justify-center p-4 bg-gradient-to-br from-zinc-950 via-zinc-900 to-indigo-950/40">
      <div className="w-full max-w-md rounded-3xl border border-zinc-800 bg-zinc-900/80 backdrop-blur-xl p-6 sm:p-8 shadow-2xl">
        <div className="flex items-center gap-3 mb-6">
          <div className="w-12 h-12 rounded-2xl bg-gradient-to-br from-indigo-500 to-pink-500 flex items-center justify-center shadow-lg shadow-indigo-500/20">
            <Film className="w-6 h-6 text-white" />
          </div>
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-white">УжеВидел</h1>
            <p className="text-xs text-zinc-400 flex items-center gap-1">
              <Sparkles className="w-3.5 h-3.5 text-indigo-400" />
              Твой кинодневник, нейросеть вкуса и тимы
            </p>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2 p-1 rounded-xl bg-zinc-950/70 border border-zinc-800 mb-6">
          <button
            type="button"
            onClick={() => setMode('register')}
            className={`py-2 text-sm font-medium rounded-lg transition ${
              mode === 'register' ? 'bg-indigo-600 text-white' : 'text-zinc-400 hover:text-zinc-200'
            }`}
          >
            Регистрация
          </button>
          <button
            type="button"
            onClick={() => setMode('login')}
            className={`py-2 text-sm font-medium rounded-lg transition ${
              mode === 'login' ? 'bg-indigo-600 text-white' : 'text-zinc-400 hover:text-zinc-200'
            }`}
          >
            Вход
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-zinc-400 mb-1">
              {mode === 'register' ? 'Логин (username)' : 'Логин или Email'}
            </label>
            <input
              type="text"
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="alex_cinema"
              className="w-full rounded-xl bg-zinc-950 border border-zinc-800 px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-indigo-500"
            />
          </div>

          {mode === 'register' && (
            <>
              <div>
                <label className="block text-xs font-medium text-zinc-400 mb-1">Имя в тимах</label>
                <input
                  type="text"
                  value={displayName}
                  onChange={(e) => setDisplayName(e.target.value)}
                  placeholder="Алексей"
                  className="w-full rounded-xl bg-zinc-950 border border-zinc-800 px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-indigo-500"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-400 mb-1">Email</label>
                <input
                  type="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="alex@example.com"
                  className="w-full rounded-xl bg-zinc-950 border border-zinc-800 px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-indigo-500"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-zinc-400 mb-1">
                  Реферальный код пригласившего (необязательно)
                </label>
                <input
                  type="text"
                  value={referralCode}
                  onChange={(e) => setReferralCode(e.target.value.toUpperCase())}
                  placeholder="REF-XXXXXXXX"
                  maxLength={32}
                  className="w-full rounded-xl bg-zinc-950 border border-zinc-800 px-3.5 py-2.5 text-sm text-white font-mono tracking-wide focus:outline-none focus:border-indigo-500"
                />
                <p className="text-[10px] text-zinc-500 mt-1">
                  Бонусные дни начислятся вам и другу после первой активации
                  подписки.
                </p>
              </div>
            </>
          )}

          <div>
            <label className="block text-xs font-medium text-zinc-400 mb-1">Пароль</label>
            <input
              type="password"
              required
              minLength={6}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Минимум 6 символов"
              className="w-full rounded-xl bg-zinc-950 border border-zinc-800 px-3.5 py-2.5 text-sm text-white focus:outline-none focus:border-indigo-500"
            />
          </div>

          {error && (
            <div className="rounded-xl bg-red-500/10 border border-red-500/30 px-3.5 py-2.5 text-xs text-red-300">
              {error}
            </div>
          )}

          <button
            type="submit"
            disabled={loading}
            className="w-full py-3 rounded-xl bg-gradient-to-r from-indigo-600 to-pink-600 hover:from-indigo-500 hover:to-pink-500 text-white font-semibold text-sm transition disabled:opacity-50 shadow-lg shadow-indigo-500/20"
          >
            {loading
              ? 'Загрузка...'
              : mode === 'register'
                ? 'Создать аккаунт и начать'
                : 'Войти'}
          </button>
        </form>
      </div>
    </div>
  )
}
