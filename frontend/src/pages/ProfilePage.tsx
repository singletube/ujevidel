import { useEffect, useState } from 'react'
import {
  Brain,
  CheckCircle2,
  Copy,
  Crown,
  ExternalLink,
  Gift,
  KeyRound,
  LogOut,
  Pencil,
  RefreshCw,
  Search,
  Send,
  Shield,
  Unlink,
} from 'lucide-react'
import { api, ApiError } from '../api'
import { EditRatingModal } from '../components/EditRatingModal'
import { FavoriteActorsCard } from '../components/FavoriteActorsCard'
import { HistoryImportCard } from '../components/HistoryImportCard'
import { getMoviePosterCandidates } from '../components/MoviePosterArt'
import {
  CRITERIA_OPTIONS,
  type CollectionItem,
  type ReferralInfo,
  type SubscriptionEvent,
  type SubscriptionStatus,
  type TasteProfile,
  type TelegramLink,
  type TelegramStatus,
  type User,
} from '../types'

interface ProfilePageProps {
  user: User
  onLogout: () => void
  onOpenAdmin?: () => void
}

const CRITERIA_MAP = Object.fromEntries(CRITERIA_OPTIONS.map((c) => [c.key, c]))

function formatUntil(iso: string | null | undefined): string {
  if (!iso) return '—'
  return new Date(iso).toLocaleString('ru-RU', {
    day: '2-digit',
    month: 'long',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function formatRemaining(seconds: number): string {
  if (seconds <= 0) return '—'
  const days = Math.floor(seconds / 86400)
  const hours = Math.floor((seconds % 86400) / 3600)
  const minutes = Math.floor((seconds % 3600) / 60)
  if (days > 0) return `${days} д ${hours} ч`
  if (hours > 0) return `${hours} ч ${minutes} мин`
  return `${Math.max(1, minutes)} мин`
}

export function ProfilePage({ user, onLogout, onOpenAdmin }: ProfilePageProps) {
  const [profile, setProfile] = useState<TasteProfile | null>(null)
  const [collection, setCollection] = useState<CollectionItem[]>([])
  const [subscription, setSubscription] = useState<SubscriptionStatus | null>(null)
  const [subscriptionHistory, setSubscriptionHistory] = useState<SubscriptionEvent[]>([])
  const [codeInput, setCodeInput] = useState('')
  const [activating, setActivating] = useState(false)
  const [subscriptionMsg, setSubscriptionMsg] = useState<{
    ok: boolean
    text: string
  } | null>(null)
  const [tab, setTab] = useState<'watched' | 'watchlist' | 'not_watched'>('watched')
  const [filterText, setFilterText] = useState('')
  const [editingItem, setEditingItem] = useState<CollectionItem | null>(null)
  const [retrainMsg, setRetrainMsg] = useState<string | null>(null)
  const [training, setTraining] = useState(false)
  const [telegram, setTelegram] = useState<TelegramStatus | null>(null)
  const [telegramLink, setTelegramLink] = useState<TelegramLink | null>(null)
  const [telegramBusy, setTelegramBusy] = useState(false)
  const [telegramMsg, setTelegramMsg] = useState<{
    ok: boolean
    text: string
  } | null>(null)
  const [referral, setReferral] = useState<ReferralInfo | null>(null)
  const [referralInput, setReferralInput] = useState('')
  const [referralBusy, setReferralBusy] = useState(false)
  const [referralMsg, setReferralMsg] = useState<{
    ok: boolean
    text: string
  } | null>(null)

  const loadData = async () => {
    const [p, col, sub, hist, tg, ref] = await Promise.all([
      api.getTasteProfile(),
      api.getCollection(),
      api.getSubscriptionStatus(),
      api.getSubscriptionHistory(),
      api.getTelegramStatus(),
      api.getReferralInfo(),
    ])
    setProfile(p)
    setCollection(col)
    setSubscription(sub)
    setSubscriptionHistory(hist)
    setTelegram(tg)
    setReferral(ref)
  }

  useEffect(() => {
    void loadData()
  }, [])

  // Пользователь уходит в Telegram по ссылке и возвращается на вкладку.
  // Обновляем статус, чтобы карточка не показывала «Не привязан» до reload.
  useEffect(() => {
    const onFocus = () => {
      void api.getTelegramStatus().then(setTelegram).catch(() => undefined)
    }
    window.addEventListener('focus', onFocus)
    return () => window.removeEventListener('focus', onFocus)
  }, [])

  const handleActivate = async (e: React.FormEvent) => {
    e.preventDefault()
    const code = codeInput.trim()
    if (!code || activating) return
    setActivating(true)
    setSubscriptionMsg(null)
    try {
      const res = await api.activateSubscription(code)
      const [sub, hist] = await Promise.all([
        api.getSubscriptionStatus(),
        api.getSubscriptionHistory(),
      ])
      setSubscription(sub)
      setSubscriptionHistory(hist)
      // Реферальная статистика не должна ломать сообщение об успешной
      // активации, если её запрос временно не удался.
      void api.getReferralInfo().then(setReferral).catch(() => undefined)
      setCodeInput('')
      setSubscriptionMsg({
        ok: true,
        text: res.referral_message
          ? `${res.message}. ${res.referral_message}`
          : res.message,
      })
    } catch (err) {
      setSubscriptionMsg({
        ok: false,
        text: err instanceof Error ? err.message : 'Не удалось активировать код',
      })
    } finally {
      setActivating(false)
    }
  }

  const handleRetrain = async () => {
    setTraining(true)
    setRetrainMsg(null)
    try {
      const res = await api.retrainModel()
      setRetrainMsg(
        `Модель обновлена (${res.device}), loss=${res.final_loss}, фильмов: ${res.movies_updated}`
      )
      await loadData()
    } catch (err) {
      if (err instanceof ApiError && err.status === 403) {
        setRetrainMsg('Дообучение модели доступно по активной подписке')
      } else {
        setRetrainMsg(
          err instanceof Error ? err.message : 'Не удалось обучить модель'
        )
      }
    } finally {
      setTraining(false)
    }
  }

  const handleTelegramLink = async () => {
    setTelegramBusy(true)
    setTelegramMsg(null)
    try {
      const link = await api.createTelegramLink()
      setTelegramLink(link)
      setTelegramMsg({
        ok: true,
        text: 'Ссылка готова. Откройте бота и нажмите Start.',
      })
    } catch (err) {
      setTelegramMsg({
        ok: false,
        text:
          err instanceof Error ? err.message : 'Не удалось создать ссылку',
      })
    } finally {
      setTelegramBusy(false)
    }
  }

  const handleTelegramUnlink = async () => {
    setTelegramBusy(true)
    setTelegramMsg(null)
    try {
      const res = await api.unlinkTelegram()
      setTelegram(res)
      setTelegramLink(null)
      setTelegramMsg({ ok: true, text: 'Telegram отвязан' })
    } catch (err) {
      setTelegramMsg({
        ok: false,
        text: err instanceof Error ? err.message : 'Не удалось отвязать Telegram',
      })
    } finally {
      setTelegramBusy(false)
    }
  }

  const handleTelegramNotifications = async (enabled: boolean) => {
    setTelegramBusy(true)
    setTelegramMsg(null)
    try {
      const res = await api.updateTelegramSettings(enabled)
      setTelegram(res)
      setTelegramMsg({
        ok: true,
        text: enabled
          ? 'Уведомления включены'
          : 'Уведомления выключены',
      })
    } catch (err) {
      setTelegramMsg({
        ok: false,
        text:
          err instanceof Error
            ? err.message
            : 'Не удалось изменить настройки уведомлений',
      })
    } finally {
      setTelegramBusy(false)
    }
  }

  const copyTelegramLink = async () => {
    if (!telegramLink) return
    try {
      await navigator.clipboard.writeText(telegramLink.deep_link)
      setTelegramMsg({ ok: true, text: 'Ссылка скопирована' })
    } catch {
      setTelegramMsg({ ok: false, text: 'Не удалось скопировать ссылку' })
    }
  }

  const copyReferralLink = async () => {
    if (!referral) return
    const link = `${window.location.origin}${referral.link_path}`
    try {
      await navigator.clipboard.writeText(link)
      setReferralMsg({ ok: true, text: 'Реферальная ссылка скопирована' })
    } catch {
      setReferralMsg({ ok: false, text: 'Не удалось скопировать ссылку' })
    }
  }

  const handleApplyReferral = async (e: React.FormEvent) => {
    e.preventDefault()
    const code = referralInput.trim()
    if (!code || referralBusy) return
    setReferralBusy(true)
    setReferralMsg(null)
    try {
      const res = await api.applyReferral(code)
      const info = await api.getReferralInfo()
      setReferral(info)
      setReferralInput('')
      setReferralMsg({ ok: true, text: res.message })
    } catch (err) {
      setReferralMsg({
        ok: false,
        text:
          err instanceof Error ? err.message : 'Не удалось применить код',
      })
    } finally {
      setReferralBusy(false)
    }
  }

  const filtered = collection.filter((c) => {
    if (c.rating.status !== tab) return false
    if (!filterText.trim()) return true
    const q = filterText.trim().toLowerCase()
    return (
      c.movie.title_ru.toLowerCase().includes(q) ||
      c.movie.title_orig.toLowerCase().includes(q)
    )
  })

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
        <div className="flex items-center gap-2">
          {onOpenAdmin && (
            <button
              type="button"
              onClick={onOpenAdmin}
              title="Админ-панель"
              className="p-2 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-zinc-400 hover:text-zinc-200"
            >
              <Shield className="w-3.5 h-3.5" />
            </button>
          )}
          <button
            type="button"
            onClick={onLogout}
            className="px-3 py-2 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-xs font-medium flex items-center gap-1.5"
          >
            <LogOut className="w-3.5 h-3.5" />
            Выйти
          </button>
        </div>
      </div>

      <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-5 space-y-4">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <Crown className="w-4 h-4 text-amber-400" />
            Подписка
          </h3>
          <span
            className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold ${
              subscription?.active
                ? 'bg-emerald-500/15 text-emerald-300'
                : 'bg-zinc-800 text-zinc-400'
            }`}
          >
            {subscription?.active ? 'Активна' : 'Не активна'}
          </span>
        </div>

        {subscription?.active ? (
          <div className="text-xs text-zinc-400 space-y-1">
            <div>
              Действует до{' '}
              <span className="text-zinc-200 font-semibold">
                {formatUntil(subscription.subscription_until)}
              </span>
            </div>
            <div>Осталось: {formatRemaining(subscription.remaining_seconds)}</div>
          </div>
        ) : (
          <p className="text-xs text-zinc-400">
            Введите код активации, чтобы открыть подписку на час, день, месяц,
            3 месяца или год.
          </p>
        )}

        {subscription && subscription.plans.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {subscription.plans.map((plan) => (
              <span
                key={plan.key}
                className="px-2 py-1 rounded-lg bg-zinc-950 border border-zinc-800 text-[11px] text-zinc-300"
              >
                {plan.label}
              </span>
            ))}
          </div>
        )}

        <form onSubmit={handleActivate} className="flex gap-2">
          <div className="relative flex-1">
            <KeyRound className="w-3.5 h-3.5 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              value={codeInput}
              onChange={(e) => setCodeInput(e.target.value.toUpperCase())}
              maxLength={64}
              placeholder="UJ-XXXX-XXXX-XXXX"
              className="w-full rounded-xl bg-zinc-950 border border-zinc-800 pl-8 pr-3 py-2.5 text-xs text-white font-mono tracking-wide placeholder:text-zinc-600 focus:outline-none focus:border-indigo-500"
            />
          </div>
          <button
            type="submit"
            disabled={activating || !codeInput.trim()}
            className="px-3.5 py-2.5 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-semibold disabled:opacity-50 shrink-0"
          >
            {activating ? 'Проверяем...' : 'Активировать'}
          </button>
        </form>

        {subscriptionMsg && (
          <p
            className={`text-xs rounded-xl px-3 py-2 border flex items-center gap-1.5 ${
              subscriptionMsg.ok
                ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
                : 'bg-red-500/10 border-red-500/30 text-red-300'
            }`}
          >
            {subscriptionMsg.ok && <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />}
            {subscriptionMsg.text}
          </p>
        )}

        {subscriptionHistory.length > 0 && (
          <div className="space-y-1.5">
            <div className="text-xs font-semibold text-zinc-300">История продлений</div>
            {subscriptionHistory.slice(0, 5).map((event) => (
              <div
                key={event.id}
                className="flex items-center justify-between gap-2 rounded-xl bg-zinc-950/70 border border-zinc-800 px-3 py-2"
              >
                <div className="min-w-0">
                  <div className="text-xs text-zinc-200 font-medium truncate">
                    {event.kind === 'activation' ? 'Активация' : 'Продление'} ·{' '}
                    {event.plan_label}
                  </div>
                  <div className="text-[10px] text-zinc-500">
                    {formatUntil(event.created_at)} · до {formatUntil(event.new_until)}
                  </div>
                </div>
                <span className="text-[10px] text-zinc-500 font-mono shrink-0">
                  {event.code ?? '—'}
                </span>
              </div>
            ))}
          </div>
        )}
      </div>

      <HistoryImportCard onImported={() => void loadData()} />

      <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-5 space-y-4">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <Gift className="w-4 h-4 text-pink-400" />
            Приглашайте друзей
          </h3>
          {referral && (
            <span className="px-2.5 py-1 rounded-lg text-[11px] font-semibold bg-pink-500/15 text-pink-300">
              +{referral.bonus_days} дн. каждому
            </span>
          )}
        </div>

        {!referral ? (
          <p className="text-xs text-zinc-500">Загружаем реферальную программу…</p>
        ) : (
          <>
            <p className="text-xs text-zinc-400">
              Делитесь ссылкой. Когда друг впервые активирует код подписки, вы
              оба получите по {referral.bonus_days} дн.
            </p>

            <div className="rounded-xl bg-zinc-950 border border-zinc-800 px-3 py-2 space-y-1">
              <div className="flex items-center justify-between gap-2">
                <span className="text-[10px] text-zinc-500">Ваш код</span>
                <span className="text-xs font-mono font-semibold text-pink-300">
                  {referral.code}
                </span>
              </div>
              <div className="text-[10px] font-mono text-zinc-400 break-all">
                {window.location.origin}
                {referral.link_path}
              </div>
            </div>

            <button
              type="button"
              onClick={() => void copyReferralLink()}
              className="px-3 py-1.5 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-[11px] font-medium flex items-center gap-1.5"
            >
              <Copy className="w-3 h-3" />
              Скопировать ссылку
            </button>

            <div className="grid grid-cols-3 gap-2 text-center">
              <div className="rounded-2xl bg-zinc-950 border border-zinc-800 p-3">
                <div className="text-lg font-extrabold text-white">
                  {referral.invited_count}
                </div>
                <div className="text-[10px] text-zinc-400">Пришли</div>
              </div>
              <div className="rounded-2xl bg-zinc-950 border border-zinc-800 p-3">
                <div className="text-lg font-extrabold text-emerald-300">
                  {referral.rewarded_count}
                </div>
                <div className="text-[10px] text-zinc-400">Награждены</div>
              </div>
              <div className="rounded-2xl bg-zinc-950 border border-zinc-800 p-3">
                <div className="text-lg font-extrabold text-pink-300">
                  {referral.bonus_days_earned}
                </div>
                <div className="text-[10px] text-zinc-400">Бонусные дни</div>
              </div>
            </div>

            {referral.max_rewards > 0 && (
              <p className="text-[10px] text-zinc-500">
                Осталось наград: {referral.rewards_left ?? 0} из{' '}
                {referral.max_rewards}
              </p>
            )}

            {referral.applied ? (
              <div className="rounded-xl bg-emerald-500/10 border border-emerald-500/30 px-3 py-2 text-xs text-emerald-300">
                Вас пригласил @{referral.applied.referrer_username}
                {referral.applied.status === 'rewarded'
                  ? ` · бонус +${referral.applied.bonus_days} дн. начислен`
                  : ' · бонус начислится после первой активации подписки'}
              </div>
            ) : referral.can_apply ? (
              <form onSubmit={handleApplyReferral} className="flex gap-2">
                <input
                  type="text"
                  value={referralInput}
                  onChange={(e) =>
                    setReferralInput(e.target.value.toUpperCase())
                  }
                  maxLength={32}
                  placeholder="REF-XXXXXXXX"
                  className="flex-1 rounded-xl bg-zinc-950 border border-zinc-800 px-3 py-2 text-xs text-white font-mono tracking-wide placeholder:text-zinc-600 focus:outline-none focus:border-pink-500"
                />
                <button
                  type="submit"
                  disabled={referralBusy || !referralInput.trim()}
                  className="px-3.5 py-2 rounded-xl bg-pink-600 hover:bg-pink-500 text-white text-xs font-semibold disabled:opacity-50 shrink-0"
                >
                  {referralBusy ? 'Проверяем...' : 'Применить'}
                </button>
              </form>
            ) : null}

            {referral.referrals.length > 0 && (
              <div className="space-y-1.5">
                <div className="text-xs font-semibold text-zinc-300">
                  Приглашённые
                </div>
                {referral.referrals.slice(0, 5).map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center justify-between gap-2 rounded-xl bg-zinc-950/70 border border-zinc-800 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <div className="text-xs text-zinc-200 font-medium truncate">
                        {item.display_name}{' '}
                        <span className="text-zinc-500">@{item.username}</span>
                      </div>
                      <div className="text-[10px] text-zinc-500">
                        {formatUntil(item.created_at)}
                      </div>
                    </div>
                    <span
                      className={`text-[10px] font-semibold shrink-0 ${
                        item.status === 'rewarded'
                          ? item.capped
                            ? 'text-amber-300'
                            : 'text-emerald-300'
                          : item.status === 'rejected'
                            ? 'text-rose-300'
                            : 'text-zinc-400'
                      }`}
                    >
                      {item.status === 'rewarded'
                        ? item.capped
                          ? 'Лимит'
                          : `+${item.bonus_days} дн.`
                        : item.status === 'rejected'
                          ? 'Отклонён'
                          : 'Ждём активацию'}
                    </span>
                  </div>
                ))}
              </div>
            )}

            {referralMsg && (
              <p
                className={`text-xs rounded-xl px-3 py-2 border flex items-center gap-1.5 ${
                  referralMsg.ok
                    ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
                    : 'bg-red-500/10 border-red-500/30 text-red-300'
                }`}
              >
                {referralMsg.ok && (
                  <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
                )}
                {referralMsg.text}
              </p>
            )}
          </>
        )}
      </div>

      <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-5 space-y-4">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-bold text-white flex items-center gap-2">
            <Send className="w-4 h-4 text-sky-400" />
            Telegram
          </h3>
          <span
            className={`px-2.5 py-1 rounded-lg text-[11px] font-semibold ${
              telegram?.linked
                ? 'bg-emerald-500/15 text-emerald-300'
                : telegram?.configured
                  ? 'bg-zinc-800 text-zinc-400'
                  : 'bg-zinc-800 text-zinc-500'
            }`}
          >
            {telegram === null
              ? '…'
              : telegram.linked
                ? 'Привязан'
                : telegram.configured
                  ? 'Не привязан'
                  : 'Выключен'}
          </span>
        </div>

        {telegram === null ? (
          <p className="text-xs text-zinc-500">Проверяем статус…</p>
        ) : !telegram.configured ? (
          <p className="text-xs text-zinc-400">
            Бот не настроен на сервере. Нужны переменные{' '}
            <code className="text-zinc-300">TELEGRAM_BOT_TOKEN</code> и{' '}
            <code className="text-zinc-300">TELEGRAM_BOT_USERNAME</code>.
          </p>
        ) : telegram.linked ? (
          <div className="space-y-3">
            <p className="text-xs text-zinc-400">
              Аккаунт привязан
              {telegram.telegram_username
                ? `: @${telegram.telegram_username}`
                : ` (id ${telegram.telegram_id})`}
              . В боте доступны <code className="text-zinc-300">/recommend</code>,{' '}
              <code className="text-zinc-300">/random</code> и{' '}
              <code className="text-zinc-300">/status</code>.
            </p>

            <div className="rounded-xl bg-zinc-950 border border-zinc-800 px-3 py-2.5 flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="text-xs font-semibold text-zinc-200">
                  Уведомления
                </div>
                <div className="text-[10px] text-zinc-500">
                  Мэтч в паре, бонус за друга и окончание подписки
                </div>
              </div>
              <button
                type="button"
                role="switch"
                aria-checked={telegram.notifications_enabled}
                aria-label="Уведомления в Telegram"
                disabled={telegramBusy}
                onClick={() =>
                  void handleTelegramNotifications(
                    !telegram.notifications_enabled
                  )
                }
                className={`relative w-11 h-6 rounded-full shrink-0 transition-colors disabled:opacity-50 ${
                  telegram.notifications_enabled
                    ? 'bg-sky-500'
                    : 'bg-zinc-700'
                }`}
              >
                <span
                  className={`absolute top-0.5 left-0.5 w-5 h-5 rounded-full bg-white shadow transition-transform ${
                    telegram.notifications_enabled
                      ? 'translate-x-5'
                      : 'translate-x-0'
                  }`}
                />
              </button>
            </div>

            <button
              type="button"
              disabled={telegramBusy}
              onClick={() => void handleTelegramUnlink()}
              className="px-3 py-2 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-xs font-medium flex items-center gap-1.5 disabled:opacity-50"
            >
              <Unlink className="w-3.5 h-3.5" />
              {telegramBusy ? 'Отвязываем...' : 'Отвязать Telegram'}
            </button>
          </div>
        ) : (
          <div className="space-y-3">
            <p className="text-xs text-zinc-400">
              Привяжите Telegram, чтобы получать персональные рекомендации прямо
              в чате: подбор по вайбу, случайный фильм и статус подписки. После
              привязки можно включить уведомления о паре, бонусе и подписке.
            </p>
            <button
              type="button"
              disabled={telegramBusy}
              onClick={() => void handleTelegramLink()}
              className="px-3.5 py-2.5 rounded-xl bg-sky-600 hover:bg-sky-500 text-white text-xs font-semibold flex items-center gap-1.5 disabled:opacity-50"
            >
              <Send className="w-3.5 h-3.5" />
              {telegramBusy ? 'Готовим ссылку...' : 'Привязать Telegram'}
            </button>

            {telegramLink && (
              <div className="space-y-2">
                <a
                  href={telegramLink.deep_link}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold"
                >
                  <ExternalLink className="w-3.5 h-3.5" />
                  Открыть @{telegramLink.bot_username}
                </a>
                <div className="rounded-xl bg-zinc-950 border border-zinc-800 px-3 py-2">
                  <div className="text-[10px] text-zinc-500 mb-1">
                    Ссылка одноразовая и действует до{' '}
                    {formatUntil(telegramLink.expires_at)}
                  </div>
                  <div className="text-[10px] font-mono text-zinc-400 break-all">
                    {telegramLink.deep_link}
                  </div>
                </div>
                <button
                  type="button"
                  onClick={() => void copyTelegramLink()}
                  className="px-3 py-1.5 rounded-xl bg-zinc-800 hover:bg-zinc-700 text-zinc-300 text-[11px] font-medium flex items-center gap-1.5"
                >
                  <Copy className="w-3 h-3" />
                  Скопировать ссылку
                </button>
              </div>
            )}
          </div>
        )}

        {telegramMsg && (
          <p
            className={`text-xs rounded-xl px-3 py-2 border flex items-center gap-1.5 ${
              telegramMsg.ok
                ? 'bg-emerald-500/10 border-emerald-500/30 text-emerald-300'
                : 'bg-red-500/10 border-red-500/30 text-red-300'
            }`}
          >
            {telegramMsg.ok && (
              <CheckCircle2 className="w-3.5 h-3.5 shrink-0" />
            )}
            {telegramMsg.text}
          </p>
        )}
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

      <FavoriteActorsCard />

      <div className="rounded-3xl border border-zinc-800 bg-zinc-900/80 p-4 space-y-3">
        <div className="grid grid-cols-3 gap-1.5 p-1 rounded-xl bg-zinc-950 border border-zinc-800">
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
          <button
            type="button"
            onClick={() => setTab('not_watched')}
            className={`py-2 rounded-lg text-xs font-semibold ${
              tab === 'not_watched' ? 'bg-zinc-700 text-white' : 'text-zinc-400'
            }`}
          >
            Не смотрел
          </button>
        </div>

        <div className="relative">
          <Search className="w-3.5 h-3.5 text-zinc-500 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
            placeholder="Поиск по моей коллекции..."
            className="w-full rounded-xl bg-zinc-950 border border-zinc-800 pl-8 pr-3 py-2 text-xs text-white placeholder:text-zinc-500 focus:outline-none focus:border-indigo-500"
          />
        </div>

        {filtered.length === 0 ? (
          <p className="text-xs text-zinc-500 text-center py-4">Список пока пуст</p>
        ) : (
          <div className="space-y-2">
            {filtered.map((item) => {
              const posterUrl = getMoviePosterCandidates(item.movie)[0] ?? null
              const allCrit = [
                ...item.rating.liked_criteria.map((k) => ({ k, pos: true })),
                ...item.rating.disliked_criteria.map((k) => ({ k, pos: false })),
              ]
              return (
                <div
                  key={item.rating.id}
                  onClick={() => setEditingItem(item)}
                  className="flex items-center justify-between gap-3 rounded-2xl bg-zinc-950/70 hover:bg-zinc-950 border border-zinc-800/80 hover:border-indigo-500/40 px-3 py-2.5 cursor-pointer transition"
                >
                  <div className="flex items-center gap-3 min-w-0">
                    {posterUrl && (
                      <img
                        src={posterUrl}
                        alt={item.movie.title_ru}
                        referrerPolicy="no-referrer"
                        loading="lazy"
                        className="w-10 h-14 rounded-lg object-cover border border-zinc-800 shrink-0"
                      />
                    )}
                    <div className="min-w-0">
                      <div className="text-sm font-semibold text-white truncate">
                        {item.movie.title_ru} ({item.movie.release_year})
                      </div>
                      <div className="text-[11px] text-zinc-400 truncate">
                        {item.movie.directors.join(', ')} • КП {item.movie.kp_rating ?? '—'} / IMDb{' '}
                        {item.movie.imdb_rating ?? '—'}
                      </div>
                      {allCrit.length > 0 && (
                        <div className="flex flex-wrap gap-1 mt-1">
                          {allCrit.slice(0, 4).map(({ k, pos }) => {
                            const meta = CRITERIA_MAP[k]
                            const label = meta
                              ? `${meta.emoji} ${meta.label}`
                              : k.startsWith('actor:')
                                ? `🎭 ${k.slice(6)}`
                                : k
                            return (
                              <span
                                key={k}
                                className={`px-1.5 py-0.5 rounded text-[10px] ${
                                  pos
                                    ? 'bg-emerald-500/15 text-emerald-300'
                                    : 'bg-rose-500/15 text-rose-300'
                                }`}
                              >
                                {label}
                              </span>
                            )
                          })}
                          {allCrit.length > 4 && (
                            <span className="text-[10px] text-zinc-500">+{allCrit.length - 4}</span>
                          )}
                        </div>
                      )}
                    </div>
                  </div>

                  <div className="shrink-0 flex items-center gap-2">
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
                            : item.rating.status === 'watchlist'
                              ? '🔖'
                              : '👀'}
                      </span>
                    )}
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation()
                        setEditingItem(item)
                      }}
                      className="p-1.5 rounded-lg bg-zinc-800/80 hover:bg-zinc-700 text-zinc-300"
                      title="Изменить оценку"
                    >
                      <Pencil className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              )
            })}
          </div>
        )}
      </div>

      {editingItem && (
        <EditRatingModal
          movie={editingItem.movie}
          initialRating={editingItem.rating}
          onSaved={() => {
            setEditingItem(null)
            void loadData()
          }}
          onDeleted={() => {
            setEditingItem(null)
            void loadData()
          }}
          onClose={() => setEditingItem(null)}
        />
      )}
    </div>
  )
}
