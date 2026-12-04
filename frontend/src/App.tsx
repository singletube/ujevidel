import { useEffect, useState } from 'react'
import { Compass, Film, Heart, Layers, User as UserIcon, Users } from 'lucide-react'
import { api, getToken, setToken } from './api'
import { AuthScreen } from './components/AuthScreen'
import { JoinTeamScreen } from './components/JoinTeamScreen'
import { OnboardingCalibration } from './components/OnboardingCalibration'
import { AdminPage } from './pages/AdminPage'
import { DiscoverPage } from './pages/DiscoverPage'
import { PairPage } from './pages/PairPage'
import { ProfilePage } from './pages/ProfilePage'
import { SwipeDeckPage } from './pages/SwipeDeckPage'
import { TeamPage } from './pages/TeamPage'
import type { User } from './types'

type Tab = 'swipe' | 'discover' | 'team' | 'pair' | 'profile'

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
    return (
      <div className="min-h-screen bg-zinc-950 flex items-center justify-center text-zinc-400 text-sm">
        Загрузка УжеВидел...
      </div>
    )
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
    return (
      <div className="min-h-screen bg-zinc-950 flex items-center justify-center text-zinc-400 text-sm">
        Готовим профиль вкуса...
      </div>
    )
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
    { id: 'discover', label: 'Подобрать', icon: Compass },
    { id: 'team', label: 'Тима', icon: Users },
    { id: 'pair', label: 'Пара', icon: Heart },
    { id: 'profile', label: 'Профиль', icon: UserIcon },
  ]

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100">
      <header className="sticky top-0 z-30 border-b border-zinc-800/80 bg-zinc-950/80 backdrop-blur-xl">
        <div className="max-w-4xl mx-auto px-4 h-14 flex items-center justify-between">
          <div className="flex items-center gap-2 font-bold text-base tracking-tight text-white">
            <Film className="w-5 h-5 text-indigo-400" />
            <span>УжеВидел</span>
          </div>

          <nav className="hidden sm:flex items-center gap-1">
            {navItems.map((item) => {
              const Icon = item.icon
              const active = tab === item.id
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setTab(item.id)}
                  className={`px-3.5 py-1.5 rounded-xl text-xs font-semibold flex items-center gap-1.5 transition ${
                    active
                      ? 'bg-indigo-600 text-white'
                      : 'text-zinc-400 hover:text-zinc-200 hover:bg-zinc-900'
                  }`}
                >
                  <Icon className="w-4 h-4" />
                  {item.label}
                </button>
              )
            })}
          </nav>
        </div>
      </header>

      <main className="pt-2">
        {tab === 'swipe' && <SwipeDeckPage />}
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
      </main>

      {/* Нижняя мобильная навигация для PWA */}
      <nav className="sm:hidden fixed bottom-0 inset-x-0 z-30 border-t border-zinc-800 bg-zinc-950/90 backdrop-blur-xl">
        <div className="grid grid-cols-5 h-16">
          {navItems.map((item) => {
            const Icon = item.icon
            const active = tab === item.id
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setTab(item.id)}
                className={`flex flex-col items-center justify-center gap-1 text-[11px] font-medium ${
                  active ? 'text-indigo-400' : 'text-zinc-500'
                }`}
              >
                <Icon className="w-5 h-5" />
                <span>{item.label}</span>
              </button>
            )
          })}
        </div>
      </nav>
    </div>
  )
}

export default App
