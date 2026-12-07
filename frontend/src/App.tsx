import { useEffect, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import { Compass, Dices, Film, Heart, Layers, Sparkles, User as UserIcon, Users } from 'lucide-react'
import { api, getToken, setToken } from './api'
import { AuthScreen } from './components/AuthScreen'
import { JoinTeamScreen } from './components/JoinTeamScreen'
import { OnboardingCalibration } from './components/OnboardingCalibration'
import { AdminPage } from './pages/AdminPage'
import { DiscoverPage } from './pages/DiscoverPage'
import { PairPage } from './pages/PairPage'
import { ProfilePage } from './pages/ProfilePage'
import { SlotMachinePage } from './pages/SlotMachinePage'
import { SwipeDeckPage } from './pages/SwipeDeckPage'
import { TeamPage } from './pages/TeamPage'
import type { User } from './types'

type Tab = 'swipe' | 'roulette' | 'discover' | 'team' | 'pair' | 'profile'

function readInviteCode(): string | null {
  const raw = new URLSearchParams(window.location.search).get('join')
  const code = raw?.trim().toUpperCase()
  return code || null
}

function clearJoinParam(): void {
  const url = new URL(window.location.href)
  if (!url.searchParams.has('join')) return
  url.searchParams.delete('join')
  window.history.replaceState(
    {},
    '',
    `${url.pathname}${url.search}${url.hash}`
  )
}

function readPairCode(): string | null {
  const raw = new URLSearchParams(window.location.search).get('pair')
  const code = raw?.trim().toUpperCase()
  return code || null
}

function clearPairParam(): void {
  const url = new URL(window.location.href)
  if (!url.searchParams.has('pair')) return
  url.searchParams.delete('pair')
  window.history.replaceState(
    {},
    '',
    `${url.pathname}${url.search}${url.hash}`
  )
}

function readAdminParam(): boolean {
  return new URLSearchParams(window.location.search).get('admin') === '1'
}

function setAdminParam(open: boolean): void {
  const url = new URL(window.location.href)
  if (open) {
    url.searchParams.set('admin', '1')
  } else {
    url.searchParams.delete('admin')
  }
  window.history.replaceState(
    {},
    '',
    `${url.pathname}${url.search}${url.hash}`
  )
}

function AuroraBackdrop() {
  return (
    <div className="pointer-events-none fixed inset-0 overflow-hidden" aria-hidden>
      <div className="absolute -top-44 -left-32 w-[38rem] h-[38rem] rounded-full bg-indigo-600/20 blur-[120px] animate-aurora" />
      <div className="absolute top-1/4 -right-44 w-[34rem] h-[34rem] rounded-full bg-pink-600/15 blur-[130px] animate-aurora-slow" />
      <div className="absolute bottom-[-10rem] left-1/3 w-[30rem] h-[30rem] rounded-full bg-cyan-500/10 blur-[120px] animate-aurora" />
      <div className="absolute inset-0 bg-[radial-gradient(circle_at_50%_-10%,rgba(99,102,241,0.10),transparent_55%)]" />
    </div>
  )
}

function LoadingScreen({ text }: { text: string }) {
  return (
    <div className="relative min-h-screen flex flex-col items-center justify-center gap-4 bg-zinc-950 text-zinc-400 text-sm overflow-hidden">
      <AuroraBackdrop />
      <motion.div
        animate={{ rotate: 360 }}
        transition={{ repeat: Infinity, duration: 1.4, ease: 'linear' }}
        className="w-10 h-10 rounded-full border-2 border-indigo-500/30 border-t-indigo-400"
      />
      <motion.p
        initial={{ opacity: 0.5 }}
        animate={{ opacity: 1 }}
        transition={{ repeat: Infinity, repeatType: 'reverse', duration: 1.2 }}
      >
        {text}
      </motion.p>
    </div>
  )
}

export function App() {
  const [user, setUser] = useState<User | null>(null)
  const [checkingAuth, setCheckingAuth] = useState(true)
  const [onboarding, setOnboarding] = useState<'checking' | 'show' | 'done'>(
    'checking'
  )
  const [inviteCode, setInviteCode] = useState<string | null>(() =>
    readInviteCode()
  )
  const [initialTeamCode, setInitialTeamCode] = useState<string | null>(null)
  // Код пары из ссылки ?pair=CODE. Если пользователь ещё не вошёл, он
  // сначала увидит экран входа, а после авторизации попадёт в пару.
  const [pairInviteCode, setPairInviteCode] = useState<string | null>(() =>
    readPairCode()
  )
  // Гость пришёл по ссылке в комнату — не отвлекаем его калибровкой сразу.
  const [suppressOnboarding, setSuppressOnboarding] = useState(false)
  const [adminOpen, setAdminOpen] = useState(() => readAdminParam())
  const [tab, setTab] = useState<Tab>('swipe')

  const openAdmin = () => {
    setAdminOpen(true)
    setAdminParam(true)
  }

  const closeAdmin = () => {
    setAdminOpen(false)
    setAdminParam(false)
  }

  useEffect(() => {
    const token = getToken()
    if (!token) {
      setCheckingAuth(false)
      return
    }
    api
      .me()
      .then(setUser)
      .catch(() => setToken(null))
      .finally(() => setCheckingAuth(false))
  }, [])

  // Ссылка-приглашение в пару открывает вкладку «Пара» после входа.
  useEffect(() => {
    if (user && pairInviteCode) {
      setTab('pair')
    }
  }, [user, pairInviteCode])

  // Показываем калибровку тем, у кого ещё нет достаточной истории оценок.
  useEffect(() => {
    if (!user) {
      setOnboarding('checking')
      return
    }
    if (suppressOnboarding) {
      setOnboarding('done')
      return
    }
    const key = `ujevidel_onboarded_${user.id}`
    if (localStorage.getItem(key)) {
      setOnboarding('done')
      return
    }

    let alive = true
    setOnboarding('checking')
    api
      .getCalibrationStatus()
      .then((status) => {
        if (!alive) return
        if (status.needs_calibration) {
          setOnboarding('show')
        } else {
          localStorage.setItem(key, '1')
          setOnboarding('done')
        }
      })
      .catch(() => {
        if (alive) setOnboarding('done')
      })
    return () => {
      alive = false
    }
  }, [user, suppressOnboarding])

  if (checkingAuth) {
    return <LoadingScreen text="Загрузка УжеВидел..." />
  }

  if (adminOpen) {
    return <AdminPage onClose={closeAdmin} />
  }

  if (inviteCode) {
    return (
      <JoinTeamScreen
        code={inviteCode}
        currentUser={user}
        onJoined={(joinedUser, code) => {
          setUser(joinedUser)
          setInviteCode(null)
          setInitialTeamCode(code)
          setTab('team')
          setSuppressOnboarding(true)
          setOnboarding('done')
          clearJoinParam()
        }}
        onSkip={() => {
          setInviteCode(null)
          clearJoinParam()
        }}
      />
    )
  }

  if (!user) {
    return <AuthScreen onSuccess={setUser} />
  }

  if (onboarding === 'checking') {
    return <LoadingScreen text="Готовим профиль вкуса..." />
  }

  if (onboarding === 'show') {
    const key = `ujevidel_onboarded_${user.id}`
    return (
      <OnboardingCalibration
        displayName={user.display_name}
        onDone={() => {
          localStorage.setItem(key, '1')
          setOnboarding('done')
        }}
      />
    )
  }

  const navItems: { id: Tab; label: string; icon: typeof Layers }[] = [
    { id: 'swipe', label: 'Оценить', icon: Layers },
    { id: 'roulette', label: 'Рулетка', icon: Dices },
    { id: 'discover', label: 'Подобрать', icon: Compass },
    { id: 'team', label: 'Братва', icon: Users },
    { id: 'pair', label: 'Пара', icon: Heart },
    { id: 'profile', label: 'Профиль', icon: UserIcon },
  ]

  return (
    <div className="relative min-h-screen text-zinc-100 overflow-x-hidden">
      <AuroraBackdrop />

      <header className="sticky top-0 z-30 border-b border-white/10 bg-zinc-950/60 backdrop-blur-2xl">
        <div className="max-w-5xl mx-auto px-4 h-16 flex items-center justify-between">
          <motion.div
            whileHover={{ scale: 1.03 }}
            className="flex items-center gap-2.5 font-black text-lg tracking-tight text-white"
          >
            <div className="w-9 h-9 rounded-2xl bg-gradient-to-br from-indigo-500 to-pink-500 flex items-center justify-center shadow-lg shadow-indigo-600/30">
              <Film className="w-5 h-5 text-white" />
            </div>
            <span className="text-gradient">УжеВидел</span>
            <Sparkles className="w-4 h-4 text-pink-300/80" />
          </motion.div>

          <nav className="hidden sm:flex items-center gap-1 p-1 rounded-2xl bg-white/[0.04] border border-white/10">
            {navItems.map((item) => {
              const Icon = item.icon
              const active = tab === item.id
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setTab(item.id)}
                  className={`relative px-4 py-2 rounded-xl text-xs font-bold flex items-center gap-1.5 transition ${
                    active ? 'text-white' : 'text-zinc-400 hover:text-zinc-100'
                  }`}
                >
                  {active && (
                    <motion.span
                      layoutId="nav-pill"
                      className="absolute inset-0 rounded-xl bg-gradient-to-r from-indigo-600 to-violet-600 shadow-lg shadow-indigo-600/25"
                      transition={{ type: 'spring', stiffness: 380, damping: 30 }}
                    />
                  )}
                  <span className="relative flex items-center gap-1.5">
                    <Icon className="w-4 h-4" />
                    {item.label}
                  </span>
                </button>
              )
            })}
          </nav>
        </div>
      </header>

      <main className="relative z-10 pt-2">
        <AnimatePresence mode="wait" initial={false}>
          <motion.div
            key={tab}
            initial={{ opacity: 0, y: 14 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -10 }}
            transition={{ duration: 0.28, ease: 'easeOut' }}
          >
            {tab === 'swipe' && <SwipeDeckPage />}
            {tab === 'roulette' && <SlotMachinePage />}
            {tab === 'discover' && (
              <DiscoverPage onOpenSubscription={() => setTab('profile')} />
            )}
            {tab === 'team' && (
              <TeamPage
                currentUser={user}
                initialCode={initialTeamCode}
                onCodeConsumed={() => setInitialTeamCode(null)}
              />
            )}
            {tab === 'pair' && (
              <PairPage
                currentUser={user}
                initialCode={pairInviteCode}
                onCodeConsumed={() => {
                  setPairInviteCode(null)
                  clearPairParam()
                }}
              />
            )}
            {tab === 'profile' && (
              <ProfilePage
                user={user}
                onOpenAdmin={openAdmin}
                onLogout={() => {
                  setToken(null)
                  setUser(null)
                  setInitialTeamCode(null)
                  setPairInviteCode(null)
                  clearPairParam()
                  setSuppressOnboarding(false)
                  setTab('swipe')
                }}
              />
            )}
          </motion.div>
        </AnimatePresence>
      </main>

      {/* Нижняя мобильная навигация для PWA */}
      <nav className="sm:hidden fixed bottom-0 inset-x-0 z-30 border-t border-white/10 bg-zinc-950/85 backdrop-blur-2xl">
        <div className="grid grid-cols-6 h-16">
          {navItems.map((item) => {
            const Icon = item.icon
            const active = tab === item.id
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                className={`relative flex flex-col items-center justify-center gap-1 text-[10px] font-semibold ${
                  active ? 'text-white' : 'text-zinc-500'
                }`}
              >
                {active && (
                  <motion.span
                    layoutId="mobile-nav-pill"
                    className="absolute top-1.5 w-9 h-9 rounded-xl bg-indigo-500/20 border border-indigo-400/20"
                    transition={{ type: 'spring', stiffness: 380, damping: 30 }}
                  />
                )}
                <Icon
                  className={`relative w-5 h-5 ${
                    active ? 'text-indigo-300' : ''
                  }`}
                />
                <span className="relative">{item.label}</span>
              </button>
            )
          })}
        </div>
      </nav>
    </div>
  )
}

export default App
