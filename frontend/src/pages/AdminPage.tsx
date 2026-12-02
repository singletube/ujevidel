import { useEffect, useState } from 'react'
import {
  ArrowLeft,
  CheckCircle2,
  ClipboardCopy,
  Crown,
  KeyRound,
  Loader2,
  LogOut,
  Search,
  Shield,
  Ticket,
  Users,
} from 'lucide-react'
import { api, ApiError, getAdminToken, setAdminToken } from '../api'
import type {
  AdminBatch,
  AdminCode,
  AdminUser,
  AdminUserHistory,
} from '../types'

const PLANS = [
  { key: 'hour', label: '1 час' },
  { key: 'day', label: '1 день' },
  { key: 'month', label: '1 месяц' },
  { key: 'quarter', label: '3 месяца' },
  { key: 'year', label: '1 год' },
]

function formatDate(iso: string | null | undefined): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : 'Неизвестная ошибка'
}

export function AdminPage({ onClose }: { onClose: () => void }) {
  const [authed, setAuthed] = useState(() => Boolean(getAdminToken()))
  const [secret, setSecret] = useState('')
  const [loginError, setLoginError] = useState<string | null>(null)
  const [loggingIn, setLoggingIn] = useState(false)

  const [tab, setTab] = useState<'batches' | 'codes' | 'users'>('batches')
  const [error, setError] = useState<string | null>(null)
  const [copied, setCopied] = useState<string | null>(null)

  const [batches, setBatches] = useState<AdminBatch[]>([])
  const [codes, setCodes] = useState<AdminCode[]>([])
  const [codeState, setCodeState] = useState<'all' | 'free' | 'used'>('all')
  const [batchInput, setBatchInput] = useState('')
  const [appliedBatch, setAppliedBatch] = useState('')
  const [loadingCodes, setLoadingCodes] = useState(false)

  const [plan, setPlan] = useState('month')
  const [count, setCount] = useState('5')
  const [generateBatch, setGenerateBatch] = useState('')
  const [generating, setGenerating] = useState(false)
  const [generatedCodes, setGeneratedCodes] = useState<string[]>([])

  const [userQuery, setUserQuery] = useState('')
  const [users, setUsers] = useState<AdminUser[]>([])
  const [history, setHistory] = useState<AdminUserHistory | null>(null)
  const [loadingUsers, setLoadingUsers] = useState(false)

  const handleAuthError = (err: unknown) => {
    if (err instanceof ApiError && err.status === 401) {
      setAdminToken(null)
      setAuthed(false)
      setLoginError('Сессия админки истекла, войдите заново')
      return true
    }
    return false
  }

  const loadBatches = async () => {
    setError(null)
    try {
      setBatches(await api.adminListBatches())
    } catch (err) {
      if (!handleAuthError(err)) setError(errorText(err))
    }
  }

  const loadCodes = async (nextState = codeState, nextBatch = appliedBatch) => {
    setLoadingCodes(true)
    setError(null)
    try {
      setCodes(
        await api.adminListCodes({
          state: nextState,
          batch: nextBatch || undefined,
          limit: 200,
        })
      )
    } catch (err) {
      if (!handleAuthError(err)) setError(errorText(err))
    } finally {
      setLoadingCodes(false)
    }
  }

  const loadUsers = async (query = userQuery) => {
    setLoadingUsers(true)
    setError(null)
    try {
      setUsers(await api.adminSearchUsers(query.trim()))
    } catch (err) {
      if (!handleAuthError(err)) setError(errorText(err))
    } finally {
      setLoadingUsers(false)
    }
  }

  useEffect(() => {
    if (authed) void loadBatches()
  }, [authed])

  useEffect(() => {
    if (authed && tab === 'codes') void loadCodes()
  }, [authed, tab])

  useEffect(() => {
    if (authed && tab === 'users' && users.length === 0) void loadUsers('')
  }, [authed, tab])

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!secret.trim() || loggingIn) return
    setLoggingIn(true)
    setLoginError(null)
    try {
      const res = await api.adminLogin(secret.trim())
      setAdminToken(res.access_token)
      setAuthed(true)
      setSecret('')
    } catch (err) {
      setLoginError(errorText(err))
    } finally {
      setLoggingIn(false)
    }
  }

  const handleLogout = () => {
    setAdminToken(null)
    setAuthed(false)
    setSecret('')
  }

  const handleGenerate = async (e: React.FormEvent) => {
    e.preventDefault()
    if (generating) return
    setGenerating(true)
    setError(null)
    setGeneratedCodes([])
    try {
      const res = await api.adminGenerateCodes({
        plan,
        count: Math.max(1, Number(count) || 1),
        batch: generateBatch.trim() || null,
      })
      setGeneratedCodes(res.codes)
      await loadBatches()
    } catch (err) {
      if (!handleAuthError(err)) setError(errorText(err))
    } finally {
      setGenerating(false)
    }
  }

  const handleRevoke = async (codeId: number) => {
    setError(null)
    try {
      await api.adminRevokeCode(codeId)
      await loadCodes()
      await loadBatches()
    } catch (err) {
      if (!handleAuthError(err)) setError(errorText(err))
    }
  }

  const copy = async (text: string) => {
    await navigator.clipboard.writeText(text)
    setCopied(text)
    window.setTimeout(() => setCopied(null), 1500)
  }

  const openUser = async (userId: number) => {
    setError(null)
    try {
      setHistory(await api.adminUserHistory(userId))
    } catch (err) {
      if (!handleAuthError(err)) setError(errorText(err))
    }
  }

  if (!authed) {
    return (
      <div className="min-h-screen bg-zinc-950 flex items-center justify-center p-4">
        <div className="w-full max-w-sm rounded-3xl border border-zinc-800 bg-zinc-900/80 p-6 space-y-4">
          <div className="flex items-center gap-3">
            <div className="w-11 h-11 rounded-2xl bg-gradient-to-br from-indigo-500 to-pink-500 flex items-center justify-center">
              <Shield className="w-5 h-5 text-white" />
            </div>
            <div>
              <h1 className="text-lg font-bold text-white">Админ-панель</h1>
              <p className="text-xs text-zinc-400">Коды и подписки</p>
            </div>
          </div>

          <form onSubmit={handleLogin} className="space-y-3">
            <div className="relative">
              <KeyRound className="w-3.5 h-3.5 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2" />
              <input
                type="password"
                value={secret}
                onChange={(e) => setSecret(e.target.value)}
                placeholder="ADMIN_SECRET"
                className="w-full rounded-xl bg-zinc-950 border border-zinc-800 pl-8 pr-3 py-2.5 text-sm text-white focus:outline-none focus:border-indigo-500"
              />
            </div>
            {loginError && (
              <p className="text-xs rounded-xl px-3 py-2 bg-red-500/10 border border-red-500/30 text-red-300">
                {loginError}
              </p>
            )}
            <button
              type="submit"
              disabled={loggingIn}
              className="w-full py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-semibold disabled:opacity-50 flex items-center justify-center gap-2"
            >
              {loggingIn ? <Loader2 className="w-4 h-4 animate-spin" /> : null}
              Войти
            </button>
          </form>

          <button
            type="button"
            onClick={onClose}
            className="w-full text-center text-xs text-zinc-500 hover:text-zinc-300"
          >
            Назад в приложение
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <header className="sticky top-0 z-20 border-b border-zinc-800 bg-zinc-950/90 backdrop-blur-xl">
        <div className="max-w-5xl mx-auto px-4 h-14 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2 font-bold text-sm text-white">
            <Shield className="w-4 h-4 text-indigo-400" />
            Админ-панель
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={handleLogout}
              className="px-2.5 py-2 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-xs flex items-center gap-1.5"
            >
              <LogOut className="w-3.5 h-3.5" />
              Выйти
            </button>
            <button
              type="button"
              onClick={onClose}
              className="px-2.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs flex items-center gap-1.5"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              В приложение
            </button>
          </div>
        </div>
      </header>

      <main className="max-w-5xl mx-auto px-4 py-4 pb-16 space-y-4">
        <div className="grid grid-cols-3 gap-1.5 p-1 rounded-xl bg-zinc-900 border border-zinc-800">
          {[
            { id: 'batches', label: 'Партии', icon: Ticket },
            { id: 'codes', label: 'Коды', icon: KeyRound },
            { id: 'users', label: 'Пользователи', icon: Users },
          ].map((item) => {
            const Icon = item.icon
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id as typeof tab)}
                className={`py-2 rounded-lg text-xs font-semibold flex items-center justify-center gap-1.5 ${
                  tab === item.id
                    ? 'bg-indigo-600 text-white'
                    : 'text-zinc-400 hover:text-zinc-200'
                }`}
              >
                <Icon className="w-3.5 h-3.5" />
                {item.label}
              </button>
            )
          })}
        </div>

        {error && (
          <div className="rounded-xl bg-red-500/10 border border-red-500/30 px-3.5 py-2.5 text-xs text-red-300">
            {error}
          </div>
        )}

        {tab === 'batches' && (
          <div className="space-y-4">
            <form
              onSubmit={handleGenerate}
              className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-4 space-y-3"
            >
              <h2 className="text-sm font-bold text-white flex items-center gap-2">
                <Crown className="w-4 h-4 text-amber-400" />
                Сгенерировать коды
              </h2>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
                <select
                  value={plan}
                  onChange={(e) => setPlan(e.target.value)}
                  className="rounded-xl bg-zinc-950 border border-zinc-800 px-2.5 py-2 text-xs text-white"
                >
                  {PLANS.map((item) => (
                    <option key={item.key} value={item.key}>
                      {item.label}
                    </option>
                  ))}
                </select>
                <input
                  type="number"
                  min="1"
                  max="100"
                  value={count}
                  onChange={(e) => setCount(e.target.value)}
                  className="rounded-xl bg-zinc-950 border border-zinc-800 px-2.5 py-2 text-xs text-white"
                  placeholder="Количество"
                />
                <input
                  type="text"
                  value={generateBatch}
                  onChange={(e) => setGenerateBatch(e.target.value)}
                  maxLength={64}
                  className="rounded-xl bg-zinc-950 border border-zinc-800 px-2.5 py-2 text-xs text-white"
                  placeholder="Партия / заказ"
                />
                <button
                  type="submit"
                  disabled={generating}
                  className="rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold py-2 disabled:opacity-50 flex items-center justify-center gap-1.5"
                >
                  {generating ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : null}
                  Создать
                </button>
              </div>

              {generatedCodes.length > 0 && (
                <div className="rounded-2xl bg-zinc-950 border border-zinc-800 p-3 space-y-2">
                  <div className="flex items-center justify-between">
                    <span className="text-xs text-zinc-400">
                      Создано: {generatedCodes.length}
                    </span>
                    <button
                      type="button"
                      onClick={() => void copy(generatedCodes.join('\n'))}
                      className="text-[11px] text-indigo-300 hover:text-indigo-200 flex items-center gap-1"
                    >
                      <ClipboardCopy className="w-3 h-3" />
                      {copied === generatedCodes.join('\n')
                        ? 'Скопировано'
                        : 'Копировать все'}
                    </button>
                  </div>
                  <pre className="text-[11px] leading-5 text-zinc-200 font-mono whitespace-pre-wrap max-h-44 overflow-y-auto">
                    {generatedCodes.join('\n')}
                  </pre>
                  <p className="text-[10px] text-amber-300/80">
                    Сохраните коды сейчас: после закрытия полный текст
                    восстановить нельзя, в базе останется только маска.
                  </p>
                </div>
              )}
            </form>

            <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-4 space-y-2">
              <div className="flex items-center justify-between">
                <h2 className="text-sm font-bold text-white">Партии</h2>
                <button
                  type="button"
                  onClick={() => void loadBatches()}
                  className="text-[11px] text-zinc-400 hover:text-zinc-200"
                >
                  Обновить
                </button>
              </div>
              {batches.length === 0 ? (
                <p className="text-xs text-zinc-500 py-3">Пока нет ни одной партии</p>
              ) : (
                <div className="space-y-1.5">
                  {batches.map((batch) => (
                    <button
                      key={batch.batch ?? '__none__'}
                      type="button"
                      onClick={() => {
                        setBatchInput(batch.batch ?? '')
                        setAppliedBatch(batch.batch ?? '')
                        setCodeState('all')
                        setTab('codes')
                        void loadCodes('all', batch.batch ?? '')
                      }}
                      className="w-full flex items-center justify-between gap-2 rounded-xl bg-zinc-950/70 hover:bg-zinc-950 border border-zinc-800 px-3 py-2.5 text-left"
                    >
                      <span className="text-xs text-zinc-200 font-mono truncate">
                        {batch.batch || 'Без партии'}
                      </span>
                      <span className="text-[11px] text-zinc-400 shrink-0">
                        всего {batch.total} · свободно{' '}
                        <span className="text-emerald-300">{batch.free}</span> ·
                        погашено {batch.used}
                      </span>
                    </button>
                  ))}
                </div>
              )}
            </div>
          </div>
        )}

        {tab === 'codes' && (
          <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-4 space-y-3">
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex rounded-xl bg-zinc-950 border border-zinc-800 p-1">
                {(['all', 'free', 'used'] as const).map((state) => (
                  <button
                    key={state}
                    type="button"
                    onClick={() => {
                      setCodeState(state)
                      void loadCodes(state, appliedBatch)
                    }}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold ${
                      codeState === state
                        ? 'bg-indigo-600 text-white'
                        : 'text-zinc-400'
                    }`}
                  >
                    {state === 'all' ? 'Все' : state === 'free' ? 'Свободные' : 'Погашенные'}
                  </button>
                ))}
              </div>
              <div className="flex gap-1.5 flex-1 min-w-[180px]">
                <input
                  type="text"
                  value={batchInput}
                  onChange={(e) => setBatchInput(e.target.value)}
                  placeholder="Партия"
                  className="flex-1 rounded-xl bg-zinc-950 border border-zinc-800 px-2.5 py-1.5 text-[11px] text-white"
                />
                <button
                  type="button"
                  onClick={() => {
                    setAppliedBatch(batchInput)
                    void loadCodes(codeState, batchInput)
                  }}
                  className="px-2.5 py-1.5 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-zinc-200 text-[11px]"
                >
                  Фильтр
                </button>
              </div>
              <button
                type="button"
                onClick={() => void loadCodes()}
                className="text-[11px] text-zinc-400 hover:text-zinc-200 flex items-center gap-1"
              >
                {loadingCodes ? (
                  <Loader2 className="w-3 h-3 animate-spin" />
                ) : null}
                Обновить
              </button>
            </div>

            <p className="text-[10px] text-zinc-500">
              В списке хранится только маска: полный код показывается один раз
              при генерации. В БД лежит необратимый HMAC-хеш.
            </p>

            {codes.length === 0 ? (
              <p className="text-xs text-zinc-500 py-3">Кодов не найдено</p>
            ) : (
              <div className="space-y-1.5">
                {codes.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center justify-between gap-2 rounded-xl bg-zinc-950/70 border border-zinc-800 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <div className="text-xs font-mono text-zinc-200 truncate">
                        {item.code_masked}
                      </div>
                      <div className="text-[10px] text-zinc-500">
                        {item.plan_label}
                        {item.batch ? ` · ${item.batch}` : ''}
                        {item.activated_by_username
                          ? ` · @${item.activated_by_username}`
                          : ''}
                        {item.activated_at
                          ? ` · ${formatDate(item.activated_at)}`
                          : ''}
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <span
                        className={`px-2 py-0.5 rounded-lg text-[10px] font-semibold ${
                          item.is_used
                            ? 'bg-zinc-800 text-zinc-400'
                            : 'bg-emerald-500/15 text-emerald-300'
                        }`}
                      >
                        {item.is_used ? 'Погашен' : 'Свободен'}
                      </span>
                      {!item.is_used && (
                        <button
                          type="button"
                          onClick={() => void handleRevoke(item.id)}
                          className="px-2 py-1 rounded-lg bg-red-500/10 hover:bg-red-500/20 border border-red-500/30 text-red-300 text-[10px]"
                        >
                          Отозвать
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {tab === 'users' && (
          <div className="space-y-3">
            <form
              onSubmit={(e) => {
                e.preventDefault()
                void loadUsers()
              }}
              className="flex gap-2"
            >
              <div className="relative flex-1">
                <Search className="w-3.5 h-3.5 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  value={userQuery}
                  onChange={(e) => setUserQuery(e.target.value)}
                  placeholder="id, username, имя или email"
                  className="w-full rounded-xl bg-zinc-950 border border-zinc-800 pl-8 pr-3 py-2.5 text-xs text-white"
                />
              </div>
              <button
                type="submit"
                className="px-3.5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold flex items-center gap-1.5"
              >
                {loadingUsers ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : null}
                Найти
              </button>
            </form>

            <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-4 space-y-2">
              {users.length === 0 ? (
                <p className="text-xs text-zinc-500 py-3">Пользователи не найдены</p>
              ) : (
                users.map((user) => (
                  <div
                    key={user.id}
                    className="flex items-center justify-between gap-2 rounded-xl bg-zinc-950/70 border border-zinc-800 px-3 py-2.5"
                  >
                    <div className="min-w-0">
                      <div className="text-xs text-zinc-200 font-semibold truncate">
                        {user.display_name}{' '}
                        <span className="text-zinc-500 font-normal">
                          @{user.username} · #{user.id}
                        </span>
                      </div>
                      <div className="text-[10px] text-zinc-500 truncate">
                        {user.email} ·{' '}
                        {user.subscription_active
                          ? `подписка до ${formatDate(user.subscription_until)}`
                          : 'без подписки'}
                      </div>
                    </div>
                    <div className="flex items-center gap-1.5 shrink-0">
                      <span
                        className={`px-2 py-0.5 rounded-lg text-[10px] font-semibold ${
                          user.subscription_active
                            ? 'bg-emerald-500/15 text-emerald-300'
                            : 'bg-zinc-800 text-zinc-400'
                        }`}
                      >
                        {user.subscription_active ? 'Активна' : 'Нет'}
                      </span>
                      <button
                        type="button"
                        onClick={() => void openUser(user.id)}
                        className="px-2 py-1 rounded-lg bg-zinc-800 hover:bg-zinc-700 text-zinc-200 text-[10px]"
                      >
                        История
                      </button>
                    </div>
                  </div>
                ))
              )}
            </div>

            {history && (
              <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <h2 className="text-sm font-bold text-white">
                    {history.user.display_name} · история
                  </h2>
                  <button
                    type="button"
                    onClick={() => setHistory(null)}
                    className="text-[11px] text-zinc-400 hover:text-zinc-200"
                  >
                    Закрыть
                  </button>
                </div>
                {history.events.length === 0 ? (
                  <p className="text-xs text-zinc-500 py-2">Продлений ещё не было</p>
                ) : (
                  history.events.map((event) => (
                    <div
                      key={event.id}
                      className="flex items-center justify-between gap-2 rounded-xl bg-zinc-950/70 border border-zinc-800 px-3 py-2"
                    >
                      <div className="min-w-0">
                        <div className="text-xs text-zinc-200">
                          {event.kind === 'activation' ? 'Активация' : 'Продление'} ·{' '}
                          {event.plan_label}
                        </div>
                        <div className="text-[10px] text-zinc-500">
                          {formatDate(event.created_at)} · до{' '}
                          {formatDate(event.new_until)}
                        </div>
                      </div>
                      <span className="text-[10px] font-mono text-zinc-500 shrink-0">
                        {event.code ?? '—'}
                      </span>
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        )}

        <p className="text-[11px] text-zinc-600 flex items-center gap-1.5">
          <CheckCircle2 className="w-3 h-3" />
          Погашенные коды не отзываются: история подписки остаётся неизменной.
        </p>
      </main>
    </div>
  )
}
