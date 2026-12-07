import { useEffect, useMemo, useRef, useState } from 'react'
import { AnimatePresence, motion } from 'framer-motion'
import {
  Dices,
  RotateCcw,
  Sparkles,
  Star,
  ThumbsDown,
  ThumbsUp,
  Volume2,
  VolumeX,
} from 'lucide-react'
import { api } from '../api'
import { MoviePosterArt } from '../components/MoviePosterArt'
import {
  isSlotSoundMuted,
  playSlotSound,
  setSlotSoundMuted,
} from '../lib/slotSounds'
import type { SlotMachineResult } from '../types'

const REEL_GENRES = [
  'Комедия',
  'Драма',
  'Триллер',
  'Фантастика',
  'Приключения',
  'Детектив',
  'Мелодрама',
  'Ужасы',
  'Анимация',
  'Криминал',
  'Боевик',
  'Фэнтези',
]

const REEL_COUNTRIES = [
  'США',
  'Россия',
  'СССР',
  'Франция',
  'Великобритания',
  'Япония',
  'Италия',
  'Германия',
  'Южная Корея',
  'Испания',
  'Канада',
  'Индия',
]

const REEL_YEARS = Array.from({ length: 76 }, (_, index) => 1950 + index)

const CONFETTI_COLORS = [
  '#fbbf24',
  '#f472b6',
  '#818cf8',
  '#34d399',
  '#38bdf8',
  '#fb7185',
  '#facc15',
  '#a78bfa',
]

// Останавливаем барабаны по одному: остальные в это время продолжают крутиться.
const FIRST_STOP_MS = 1600
const STOP_GAP_MS = 1250
const REVEAL_GAP_MS = 550

type Phase = 'idle' | 'spinning' | 'revealed'
type Rated = number | 'like' | 'dislike' | null

function randomFrom(values: string[] | number[]): string {
  return String(values[Math.floor(Math.random() * values.length)])
}

function randomReelValue(index: number): string {
  if (index === 0) return randomFrom(REEL_GENRES)
  if (index === 1) return randomFrom(REEL_YEARS)
  return randomFrom(REEL_COUNTRIES)
}

function makeConfetti(count = 70) {
  return Array.from({ length: count }, (_, index) => ({
    id: index,
    left: Math.random() * 100,
    drift: Math.random() * 220 - 110,
    delay: Math.random() * 0.55,
    duration: 1.5 + Math.random() * 1.6,
    rotate: Math.random() * 900 - 450,
    size: 6 + Math.random() * 10,
    color: CONFETTI_COLORS[index % CONFETTI_COLORS.length],
    round: index % 4 === 0,
  }))
}

function Confetti({ seed }: { seed: number }) {
  const pieces = useMemo(() => makeConfetti(), [seed])
  return (
    <div className="pointer-events-none fixed inset-0 z-40 overflow-hidden">
      {pieces.map((piece) => (
        <motion.span
          key={`${seed}-${piece.id}`}
          initial={{ opacity: 1, y: '-10vh', x: 0, rotate: 0 }}
          animate={{
            opacity: [1, 1, 0],
            y: '110vh',
            x: piece.drift,
            rotate: piece.rotate,
          }}
          transition={{
            duration: piece.duration,
            delay: piece.delay,
            ease: 'easeIn',
          }}
          className={`absolute top-0 ${piece.round ? 'rounded-full' : 'rounded-sm'}`}
          style={{
            left: `${piece.left}%`,
            width: piece.size,
            height: piece.round ? piece.size : piece.size * 0.55,
            backgroundColor: piece.color,
            boxShadow: `0 0 12px ${piece.color}66`,
          }}
        />
      ))}
    </div>
  )
}

const REEL_ACCENTS = [
  {
    label: 'Жанр',
    ring: 'border-pink-400/40',
    glow: 'shadow-[0_0_40px_-8px_rgba(244,114,182,0.55)]',
    text: 'from-pink-200 via-rose-300 to-fuchsia-400',
    dot: 'bg-pink-400',
  },
  {
    label: 'Год',
    ring: 'border-amber-400/40',
    glow: 'shadow-[0_0_40px_-8px_rgba(251,191,36,0.55)]',
    text: 'from-amber-100 via-yellow-300 to-orange-400',
    dot: 'bg-amber-400',
  },
  {
    label: 'Страна',
    ring: 'border-cyan-400/40',
    glow: 'shadow-[0_0_40px_-8px_rgba(34,211,238,0.55)]',
    text: 'from-cyan-100 via-sky-300 to-indigo-400',
    dot: 'bg-cyan-400',
  },
]

function Reel({
  index,
  value,
  active,
}: {
  index: number
  value: string
  active: boolean
}) {
  const accent = REEL_ACCENTS[index]
  return (
    <div className="min-w-0">
      <div className="mb-1.5 flex items-center justify-center gap-1.5 text-[10px] sm:text-xs font-bold uppercase tracking-[0.25em] text-zinc-400">
        <motion.span
          animate={
            active
              ? { opacity: [0.3, 1, 0.3], scale: [0.9, 1.15, 0.9] }
              : { opacity: 1, scale: 1 }
          }
          transition={{ duration: 0.8, repeat: active ? Infinity : 0 }}
          className={`h-1.5 w-1.5 rounded-full ${accent.dot}`}
        />
        {accent.label}
      </div>

      <div
        className={`relative h-28 sm:h-36 overflow-hidden rounded-2xl border bg-gradient-to-b from-black/70 to-zinc-950/90 ${accent.ring} ${accent.glow}`}
      >
        {/* Блик и внутренняя тень как у настоящего барабана */}
        <div className="pointer-events-none absolute inset-x-0 top-0 h-8 bg-gradient-to-b from-white/10 to-transparent" />
        <div className="pointer-events-none absolute inset-x-0 bottom-0 h-10 bg-gradient-to-t from-black/70 to-transparent" />
        <div className="pointer-events-none absolute inset-x-0 top-1/2 h-px bg-white/10" />

        <div className="relative flex h-full items-center justify-center px-1.5">
          <motion.span
            key={`${index}-${value}`}
            initial={{
              y: active ? 34 : -18,
              opacity: 0,
              filter: 'blur(6px)',
            }}
            animate={{ y: 0, opacity: 1, filter: 'blur(0px)' }}
            transition={
              active
                ? { duration: 0.07, ease: 'linear' }
                : { type: 'spring', stiffness: 320, damping: 18 }
            }
            className={`text-center font-black leading-tight break-words bg-gradient-to-b ${accent.text} bg-clip-text text-transparent drop-shadow-[0_0_18px_rgba(255,255,255,0.18)] ${
              index === 0
                ? 'text-lg sm:text-2xl'
                : index === 1
                  ? 'text-3xl sm:text-5xl tabular-nums'
                  : 'text-lg sm:text-2xl'
            } ${active ? 'blur-[0.6px]' : ''}`}
          >
            {value}
          </motion.span>
        </div>

        {!active && (
          <motion.div
            initial={{ opacity: 0, scale: 0.6 }}
            animate={{ opacity: 1, scale: 1 }}
            className="absolute right-1.5 top-1.5 h-2 w-2 rounded-full bg-emerald-400 shadow-[0_0_10px_rgba(52,211,153,0.9)]"
          />
        )}
      </div>
    </div>
  )
}

function Marquee({ count = 16 }: { count?: number }) {
  return (
    <div className="flex items-center justify-between gap-1 px-1">
      {Array.from({ length: count }, (_, index) => (
        <motion.span
          key={index}
          animate={{
            opacity: [0.2, 1, 0.2],
            boxShadow: [
              '0 0 0px rgba(251,191,36,0)',
              '0 0 12px rgba(251,191,36,0.9)',
              '0 0 0px rgba(251,191,36,0)',
            ],
          }}
          transition={{
            duration: 1.4,
            repeat: Infinity,
            delay: index * 0.09,
            ease: 'easeInOut',
          }}
          className="h-1.5 w-1.5 sm:h-2 sm:w-2 rounded-full bg-amber-300"
        />
      ))}
    </div>
  )
}

export function SlotMachinePage() {
  const [phase, setPhase] = useState<Phase>('idle')
  const [display, setDisplay] = useState<string[]>(['?', '?', '?'])
  const [stopped, setStopped] = useState<boolean[]>([true, true, true])
  const [result, setResult] = useState<SlotMachineResult | null>(null)
  const [rated, setRated] = useState<Rated>(null)
  const [showScores, setShowScores] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [muted, setMuted] = useState(isSlotSoundMuted)
  const [spinSeed, setSpinSeed] = useState(0)

  const stoppedRef = useRef<boolean[]>([true, true, true])
  const timersRef = useRef<number[]>([])
  const intervalRef = useRef<number | null>(null)
  const aliveRef = useRef(true)
  const spinningRef = useRef(false)

  useEffect(() => {
    aliveRef.current = true
    return () => {
      aliveRef.current = false
      timersRef.current.forEach((timer) => window.clearTimeout(timer))
      if (intervalRef.current !== null) {
        window.clearInterval(intervalRef.current)
      }
    }
  }, [])

  const wait = (ms: number) =>
    new Promise<void>((resolve) => {
      const timer = window.setTimeout(resolve, Math.max(0, ms))
      timersRef.current.push(timer)
    })

  const stopReel = (index: number, value: string) => {
    stoppedRef.current = stoppedRef.current.map((flag, i) =>
      i === index ? true : flag
    )
    setStopped([...stoppedRef.current])
    setDisplay((prev) => prev.map((item, i) => (i === index ? value : item)))
    playSlotSound('stop')
  }

  const spin = async () => {
    if (spinningRef.current) return
    spinningRef.current = true

    setPhase('spinning')
    setResult(null)
    setRated(null)
    setShowScores(false)
    setError(null)
    setSpinSeed((seed) => seed + 1)
    stoppedRef.current = [false, false, false]
    setStopped([false, false, false])
    setDisplay([randomReelValue(0), randomReelValue(1), randomReelValue(2)])
    playSlotSound('lever')

    const startedAt = performance.now()

    if (intervalRef.current !== null) {
      window.clearInterval(intervalRef.current)
    }
    intervalRef.current = window.setInterval(() => {
      setDisplay((prev) =>
        prev.map((item, index) =>
          stoppedRef.current[index] ? item : randomReelValue(index)
        )
      )
      playSlotSound('tick')
    }, 70)

    let pending: SlotMachineResult | null = null
    try {
      pending = await api.getSlot()
    } catch (err) {
      pending = null
      setError(
        err instanceof Error
          ? err.message
          : 'Барабаны заело. Попробуйте ещё раз.'
      )
    }
    if (!aliveRef.current) return

    if (!pending) {
      if (intervalRef.current !== null) {
        window.clearInterval(intervalRef.current)
        intervalRef.current = null
      }
      stoppedRef.current = [true, true, true]
      setStopped([true, true, true])
      setPhase('idle')
      spinningRef.current = false
      playSlotSound('lose')
      return
    }

    // Если API ответил медленно, сдвигаем остановки, но не сокращаем шоу.
    const apiDelay = performance.now() - startedAt
    const firstStop = Math.max(FIRST_STOP_MS, apiDelay + 250)
    const elapsed = () => performance.now() - startedAt

    await wait(firstStop - elapsed())
    if (!aliveRef.current) return
    stopReel(0, pending.genre)

    await wait(firstStop + STOP_GAP_MS - elapsed())
    if (!aliveRef.current) return
    stopReel(1, String(pending.year))

    await wait(firstStop + STOP_GAP_MS * 2 - elapsed())
    if (!aliveRef.current) return
    stopReel(2, pending.country)

    if (intervalRef.current !== null) {
      window.clearInterval(intervalRef.current)
      intervalRef.current = null
    }

    await wait(REVEAL_GAP_MS)
    if (!aliveRef.current) return

    setResult(pending)
    setPhase('revealed')
    setSpinSeed((seed) => seed + 1)
    spinningRef.current = false

    const bestRating = pending.movie.kp_rating ?? pending.movie.imdb_rating ?? 0
    playSlotSound(bestRating >= 8 ? 'jackpot' : 'win')
  }

  const rate = async (verdict: 'like' | 'dislike', score?: number) => {
    if (!result || rated !== null) return
    try {
      await api.rateMovie(result.movie.id, {
        status: 'watched',
        quick_verdict: verdict,
        score: score ?? null,
      })
      setRated(score ?? verdict)
      setShowScores(false)
      playSlotSound('rate')
    } catch {
      setError('Не удалось сохранить оценку')
    }
  }

  const toggleSound = () => {
    const next = !muted
    setMuted(next)
    setSlotSoundMuted(next)
    if (!next) playSlotSound('tick')
  }

  const spinning = phase === 'spinning'

  return (
    <div className="relative max-w-4xl mx-auto px-3 sm:px-4 pb-24 pt-4">
      {phase === 'revealed' && <Confetti seed={spinSeed} />}

      <div className="flex items-start justify-between gap-3 mb-4">
        <motion.div
          initial={{ opacity: 0, y: -10 }}
          animate={{ opacity: 1, y: 0 }}
        >
          <h1 className="text-3xl sm:text-4xl font-black tracking-tight text-gradient flex items-center gap-2">
            <Dices className="w-7 h-7 sm:w-8 sm:h-8 text-amber-300" />
            Однорукий бандит
          </h1>
          <p className="text-sm sm:text-base text-zinc-400 mt-1.5 max-w-xl">
            Дёрните рычаг: выпадут случайные жанр, год и страна, а к ним —
            фильм, который вы ещё не оценивали.
          </p>
        </motion.div>

        <motion.button
          type="button"
          whileTap={{ scale: 0.9 }}
          onClick={toggleSound}
          title={muted ? 'Включить звук' : 'Выключить звук'}
          className="shrink-0 w-11 h-11 rounded-2xl border border-white/10 bg-white/[0.04] hover:bg-white/10 text-zinc-300 flex items-center justify-center"
        >
          {muted ? <VolumeX className="w-5 h-5" /> : <Volume2 className="w-5 h-5" />}
        </motion.button>
      </div>

      <motion.div
        animate={
          phase === 'revealed'
            ? { x: [0, -9, 9, -6, 6, -3, 0] }
            : { x: 0 }
        }
        transition={{ duration: 0.55 }}
        className="relative"
      >
        {/* Неоновая рамка автомата */}
        <div className="relative rounded-[2.2rem] p-[2px] bg-[conic-gradient(from_180deg,#f59e0b,#ec4899,#6366f1,#22d3ee,#f59e0b)] shadow-[0_30px_80px_-30px_rgba(236,72,153,0.55)]">
          <div className="relative overflow-hidden rounded-[2.1rem] bg-gradient-to-b from-zinc-900 via-zinc-950 to-black px-3 py-4 sm:px-8 sm:py-6">
            {/* Аврора внутри автомата */}
            <div className="pointer-events-none absolute -top-24 left-1/4 h-64 w-64 rounded-full bg-amber-500/20 blur-3xl" />
            <div className="pointer-events-none absolute -bottom-24 right-1/4 h-64 w-64 rounded-full bg-pink-500/20 blur-3xl" />

            <Marquee />

            <div className="relative mt-4 grid grid-cols-3 gap-2 sm:gap-4">
              {display.map((value, index) => (
                <Reel
                  key={index}
                  index={index}
                  value={value}
                  active={!stopped[index]}
                />
              ))}
            </div>

            <div className="mt-4">
              <Marquee />
            </div>

            {/* Декоративный рычаг */}
            <motion.button
              type="button"
              onClick={() => void spin()}
              disabled={spinning}
              animate={{ rotate: spinning ? 34 : 0 }}
              transition={{ type: 'spring', stiffness: 200, damping: 12 }}
              style={{ transformOrigin: 'bottom center' }}
              className="absolute right-1 top-24 hidden md:flex flex-col items-center disabled:cursor-not-allowed"
              title="Крутить"
            >
              <span className="h-20 w-2 rounded-full bg-gradient-to-b from-zinc-200 via-zinc-400 to-zinc-600 shadow-lg" />
              <span className="h-11 w-11 rounded-full border-2 border-white/50 bg-gradient-to-br from-rose-400 to-rose-600 shadow-[0_0_28px_rgba(244,63,94,0.8)]" />
            </motion.button>

            <div className="relative mt-5 flex flex-col items-center gap-2">
              <motion.button
                type="button"
                onClick={() => void spin()}
                disabled={spinning}
                whileTap={{ scale: 0.96 }}
                whileHover={{ scale: spinning ? 1 : 1.02 }}
                className="relative w-full sm:w-auto sm:px-16 py-3.5 rounded-2xl font-black text-base sm:text-lg uppercase tracking-widest text-zinc-950 bg-gradient-to-r from-amber-300 via-yellow-400 to-amber-300 shadow-[0_10px_40px_-8px_rgba(251,191,36,0.9)] disabled:opacity-70 disabled:cursor-not-allowed overflow-hidden"
              >
                {spinning && (
                  <motion.span
                    initial={{ x: '-120%' }}
                    animate={{ x: '120%' }}
                    transition={{ repeat: Infinity, duration: 1.1, ease: 'linear' }}
                    className="pointer-events-none absolute inset-y-0 w-1/3 bg-white/50 blur-md"
                  />
                )}
                <span className="relative flex items-center justify-center gap-2">
                  <Dices className={`w-5 h-5 ${spinning ? 'animate-spin' : ''}`} />
                  {spinning ? 'Крутится…' : 'Крутить'}
                </span>
              </motion.button>
              <p className="text-[11px] sm:text-xs text-zinc-500">
                {spinning
                  ? 'Барабаны останавливаются по одному…'
                  : 'Каждый запуск — новый фильм из базы'}
              </p>
            </div>

            {error && (
              <p className="relative mt-3 text-center text-sm text-rose-400">
                {error}
              </p>
            )}
          </div>
        </div>

        {/* Вспышка при выпадении */}
        <AnimatePresence>
          {phase === 'revealed' && (
            <motion.div
              key={`flash-${spinSeed}`}
              initial={{ opacity: 0.75 }}
              animate={{ opacity: 0 }}
              exit={{ opacity: 0 }}
              transition={{ duration: 0.65 }}
              className="pointer-events-none absolute inset-0 z-20 rounded-[2.2rem] bg-amber-100"
            />
          )}
        </AnimatePresence>
      </motion.div>

      <AnimatePresence>
        {phase === 'revealed' && result && (
          <motion.div
            key={`result-${spinSeed}`}
            initial={{ opacity: 0, y: 36, scale: 0.94 }}
            animate={{ opacity: 1, y: 0, scale: 1 }}
            exit={{ opacity: 0, y: 20, scale: 0.96 }}
            transition={{ type: 'spring', stiffness: 220, damping: 24 }}
            className="relative mt-5"
          >
            <div className="pointer-events-none absolute -inset-2 rounded-[2.4rem] bg-gradient-to-r from-amber-400/20 via-pink-500/20 to-indigo-500/20 blur-2xl" />
            <div className="relative overflow-hidden rounded-[2rem] border border-amber-300/30 bg-zinc-900/85 backdrop-blur-xl p-4 sm:p-5 shadow-2xl shadow-amber-950/30">
              <motion.div
                initial={{ scale: 0.7, opacity: 0 }}
                animate={{ scale: 1, opacity: 1 }}
                transition={{ delay: 0.12, type: 'spring', stiffness: 300, damping: 16 }}
                className="absolute right-3 top-3 flex items-center gap-1.5 rounded-full border border-amber-300/40 bg-amber-400/15 px-3 py-1 text-[11px] font-black uppercase tracking-widest text-amber-200"
              >
                <Sparkles className="w-3.5 h-3.5" />
                Выпало
              </motion.div>

              <div className="grid gap-4 sm:grid-cols-[170px_minmax(0,1fr)]">
                <div className="mx-auto w-full max-w-[190px] sm:max-w-none">
                  <MoviePosterArt movie={result.movie} posterOnly />
                </div>

                <div className="min-w-0">
                  <h2 className="text-xl sm:text-2xl font-black text-white leading-tight break-words pr-20">
                    {result.movie.title_ru}
                  </h2>
                  {result.movie.title_orig &&
                    result.movie.title_orig !== result.movie.title_ru && (
                      <p className="text-sm text-zinc-400 truncate mt-0.5">
                        {result.movie.title_orig}
                      </p>
                    )}

                  <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-zinc-400">
                    <span className="font-semibold text-zinc-200">
                      {result.movie.release_year}
                      {result.movie.runtime_minutes
                        ? ` • ${result.movie.runtime_minutes} мин`
                        : ''}
                    </span>
                    {result.movie.countries.length > 0 && (
                      <span>{result.movie.countries.join(', ')}</span>
                    )}
                  </div>

                  <div className="mt-2.5 flex flex-wrap gap-1.5">
                    {result.movie.genres.slice(0, 5).map((genre) => (
                      <span
                        key={genre}
                        className="rounded-lg border border-white/10 bg-white/[0.06] px-2 py-1 text-[11px] sm:text-xs font-semibold text-zinc-200"
                      >
                        {genre}
                      </span>
                    ))}
                  </div>

                  <div className="mt-3 flex flex-wrap items-center gap-2">
                    {result.movie.kp_rating != null && (
                      <span className="flex items-center gap-1 rounded-xl border border-orange-500/30 bg-orange-500/10 px-2.5 py-1.5 text-sm font-black text-orange-200">
                        <Star className="w-3.5 h-3.5" />
                        КП {result.movie.kp_rating.toFixed(1)}
                      </span>
                    )}
                    {result.movie.imdb_rating != null && (
                      <span className="flex items-center gap-1 rounded-xl border border-amber-400/30 bg-amber-400/10 px-2.5 py-1.5 text-sm font-black text-amber-200">
                        <Star className="w-3.5 h-3.5" />
                        IMDb {result.movie.imdb_rating.toFixed(1)}
                      </span>
                    )}
                  </div>

                  {result.movie.overview && (
                    <p className="mt-3 text-sm sm:text-base leading-relaxed text-zinc-300 line-clamp-4">
                      {result.movie.overview}
                    </p>
                  )}

                  {result.movie.directors.length > 0 && (
                    <p className="mt-2 text-sm text-zinc-400">
                      <span className="text-zinc-500">Режиссёр:</span>{' '}
                      <span className="text-zinc-200 font-semibold">
                        {result.movie.directors.join(', ')}
                      </span>
                    </p>
                  )}
                  {result.movie.cast_members.length > 0 && (
                    <p className="mt-1 text-sm text-zinc-400 line-clamp-2">
                      <span className="text-zinc-500">В ролях:</span>{' '}
                      {result.movie.cast_members.slice(0, 4).join(', ')}
                    </p>
                  )}
                </div>
              </div>

              <div className="mt-4 border-t border-white/10 pt-3">
                {rated !== null ? (
                  <motion.div
                    initial={{ opacity: 0, scale: 0.9 }}
                    animate={{ opacity: 1, scale: 1 }}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-emerald-400/30 bg-emerald-500/10 px-4 py-3"
                  >
                    <span className="text-sm font-bold text-emerald-200">
                      ✅ Записано:{' '}
                      {typeof rated === 'number'
                        ? `${rated}/10`
                        : rated === 'like'
                          ? 'нравится'
                          : 'не зашло'}
                    </span>
                    <button
                      type="button"
                      onClick={() => void spin()}
                      className="flex items-center gap-1.5 rounded-xl bg-white/10 px-3 py-2 text-sm font-bold text-white hover:bg-white/15"
                    >
                      <RotateCcw className="w-4 h-4" />
                      Крутить ещё
                    </button>
                  </motion.div>
                ) : (
                  <>
                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => void rate('like')}
                        className="flex-1 min-w-[8rem] flex items-center justify-center gap-2 rounded-2xl border border-emerald-500/30 bg-emerald-500/15 px-4 py-2.5 text-sm font-bold text-emerald-300 hover:bg-emerald-500/25"
                      >
                        <ThumbsUp className="w-4 h-4" />
                        Нравится
                      </button>
                      <button
                        type="button"
                        onClick={() => void rate('dislike')}
                        className="flex-1 min-w-[8rem] flex items-center justify-center gap-2 rounded-2xl border border-rose-500/30 bg-rose-500/15 px-4 py-2.5 text-sm font-bold text-rose-300 hover:bg-rose-500/25"
                      >
                        <ThumbsDown className="w-4 h-4" />
                        Не зашло
                      </button>
                      <button
                        type="button"
                        onClick={() => setShowScores((value) => !value)}
                        className="flex items-center justify-center gap-2 rounded-2xl border border-white/10 bg-white/[0.05] px-4 py-2.5 text-sm font-bold text-zinc-200 hover:bg-white/10"
                      >
                        <Star className="w-4 h-4" />
                        {showScores ? 'Скрыть цифры' : 'Оценить цифрами'}
                      </button>
                      <button
                        type="button"
                        onClick={() => void spin()}
                        className="ml-auto flex items-center justify-center gap-2 rounded-2xl border border-amber-400/40 bg-amber-400/15 px-4 py-2.5 text-sm font-bold text-amber-200 hover:bg-amber-400/25"
                      >
                        <RotateCcw className="w-4 h-4" />
                        Крутить ещё
                      </button>
                    </div>

                    <AnimatePresence>
                      {showScores && (
                        <motion.div
                          initial={{ opacity: 0, height: 0 }}
                          animate={{ opacity: 1, height: 'auto' }}
                          exit={{ opacity: 0, height: 0 }}
                          className="overflow-hidden"
                        >
                          <div className="mt-2.5 grid grid-cols-5 sm:grid-cols-10 gap-1.5">
                            {[1, 2, 3, 4, 5, 6, 7, 8, 9, 10].map((score) => (
                              <button
                                key={score}
                                type="button"
                                onClick={() =>
                                  void rate(score >= 7 ? 'like' : 'dislike', score)
                                }
                                className={`rounded-xl border py-2 text-sm font-black transition ${
                                  score >= 8
                                    ? 'border-emerald-500/30 bg-emerald-500/10 text-emerald-300 hover:bg-emerald-500/25'
                                    : score <= 4
                                      ? 'border-rose-500/30 bg-rose-500/10 text-rose-300 hover:bg-rose-500/25'
                                      : 'border-white/10 bg-black/30 text-zinc-200 hover:bg-white/10'
                                }`}
                              >
                                {score}
                              </button>
                            ))}
                          </div>
                        </motion.div>
                      )}
                    </AnimatePresence>
                  </>
                )}
              </div>
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  )
}
