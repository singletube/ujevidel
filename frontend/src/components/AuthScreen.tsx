import { useState } from 'react'
import { motion } from 'framer-motion'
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
    <div className="relative min-h-screen flex items-center justify-center p-4 overflow-hidden bg-zinc-950">
      <div className="pointer-events-none absolute inset-0" aria-hidden>
        <div className="absolute -top-40 -left-32 w-[34rem] h-[34rem] rounded-full bg-indigo-600/25 blur-[120px] animate-aurora" />
        <div className="absolute -bottom-40 -right-32 w-[32rem] h-[32rem] rounded-full bg-pink-600/20 blur-[130px] animate-aurora-slow" />
        <div className="absolute top-1/3 left-1/2 w-[24rem] h-[24rem] rounded-full bg-cyan-500/10 blur-[120px]" />
      </div>

      <motion.div
        initial={{ opacity: 0, y: 24, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.5, ease: 'easeOut' }}
        className="relative w-full max-w-md rounded-[2rem] glass-card p-6 sm:p-8 shadow-2xl"
      >
        <div className="flex items-center gap-3 mb-6">
          <motion.div
            whileHover={{ rotate: -6, scale: 1.05 }}
            className="w-14 h-14 rounded-2xl bg-gradient-to-br from-indigo-500 to-pink-500 flex items-center justify-center shadow-xl shadow-indigo-500/30"
          >
            <Film className="w-7 h-7 text-white" />
          </motion.div>
          <div>
            <h1 className="text-3xl font-black tracking-tight text-gradient">УжеВидел</h1>
            <p className="text-xs text-zinc-400 flex items-center gap-1">
              <Sparkles className="w-3.5 h-3.5 text-indigo-300" />
              Кинодневник, нейросеть вкуса и тимы
            </p>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-2 p-1 rounded-2xl bg-black/30 border border-white/10 mb-6">
          <button
            type="button"
            onClick={() => setMode('register')}
            className={`py-2.5 text-sm font-bold rounded-xl transition ${
              mode === 'register'
                ? 'bg-gradient-to-r from-indigo-600 to-violet-600 text-white shadow-lg shadow-indigo-600/25'
                : 'text-zinc-400 hover:text-zinc-200'
            }`}
          >
            Регистрация
          </button>
          <button
            type="button"
            onClick={() => setMode('login')}
            className={`py-2.5 text-sm font-bold rounded-xl transition ${
              mode === 'login'
                ? 'bg-gradient-to-r from-indigo-600 to-violet-600 text-white shadow-lg shadow-indigo-600/25'
                : 'text-zinc-400 hover:text-zinc-200'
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
              className="w-full rounded-xl bg-black/30 border border-white/10 px-3.5 py-3 text-sm text-white focus:outline-none focus:border-indigo-400/70 transition"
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
                  className="w-full rounded-xl bg-black/30 border border-white/10 px-3.5 py-3 text-sm text-white focus:outline-none focus:border-indigo-400/70 transition"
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
                  className="w-full rounded-xl bg-black/30 border border-white/10 px-3.5 py-3 text-sm text-white focus:outline-none focus:border-indigo-400/70 transition"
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
                  className="w-full rounded-xl bg-black/30 border border-white/10 px-3.5 py-3 text-sm text-white font-mono tracking-wide focus:outline-none focus:border-indigo-400/70 transition"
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
              className="w-full rounded-xl bg-black/30 border border-white/10 px-3.5 py-3 text-sm text-white focus:outline-none focus:border-indigo-400/70 transition"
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
      </motion.div>
    </div>
  )
}
