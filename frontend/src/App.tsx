import { useEffect, useState } from 'react'
import { Compass, Film, Layers, User as UserIcon, Users } from 'lucide-react'
import { api, getToken, setToken } from './api'
import { AuthScreen } from './components/AuthScreen'
import { OnboardingCalibration } from './components/OnboardingCalibration'
import { DiscoverPage } from './pages/DiscoverPage'
import { ProfilePage } from './pages/ProfilePage'
import { SwipeDeckPage } from './pages/SwipeDeckPage'
import { TeamPage } from './pages/TeamPage'
import type { User } from './types'

type Tab = 'swipe' | 'discover' | 'team' | 'profile'

export function App() {
  const [user, setUser] = useState<User | null>(null)
  const [checkingAuth, setCheckingAuth] = useState(true)
  const [onboarding, setOnboarding] = useState<'checking' | 'show' | 'done'>(
    'checking'
  )
  const [tab, setTab] = useState<Tab>('swipe')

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

  // Показываем калибровку тем, у кого ещё нет достаточной истории оценок.
  useEffect(() => {
    if (!user) {
      setOnboarding('checking')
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
  }, [user])

  if (checkingAuth) {
    return (
      <div className="min-h-screen bg-zinc-950 flex items-center justify-center text-zinc-400 text-sm">
        Загрузка УжеВидел...
      </div>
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
        {tab === 'discover' && <DiscoverPage />}
        {tab === 'team' && <TeamPage currentUser={user} />}
        {tab === 'profile' && (
          <ProfilePage
            user={user}
            onLogout={() => {
              setToken(null)
              setUser(null)
            }}
          />
        )}
      </main>

      {/* Нижняя мобильная навигация для PWA */}
      <nav className="sm:hidden fixed bottom-0 inset-x-0 z-30 border-t border-zinc-800 bg-zinc-950/90 backdrop-blur-xl">
        <div className="grid grid-cols-4 h-16">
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
