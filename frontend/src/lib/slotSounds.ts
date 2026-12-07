/**
 * Звуки рулетки без аудиофайлов: короткие синтезированные сигналы Web Audio.
 *
 * Контекст создаётся только после действия пользователя (нажатия на рычаг),
 * иначе браузеры блокируют автовоспроизведение. Настройка «без звука»
 * хранится в localStorage.
 */

export type SlotSound =
  | 'lever'
  | 'tick'
  | 'stop'
  | 'win'
  | 'jackpot'
  | 'lose'
  | 'rate'

const STORAGE_KEY = 'ujevidel_slot_sound'

let audioContext: AudioContext | null = null
let lastTickAt = 0

let muted = (() => {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === 'off'
  } catch {
    return false
  }
})()

export function isSlotSoundMuted(): boolean {
  return muted
}

export function setSlotSoundMuted(value: boolean): void {
  muted = value
  try {
    window.localStorage.setItem(STORAGE_KEY, value ? 'off' : 'on')
  } catch {
    // Приватный режим может запрещать localStorage — звук всё равно работает.
  }
}

function getContext(): AudioContext | null {
  if (typeof window === 'undefined') return null
  if (!audioContext) {
    const Ctor =
      window.AudioContext ??
      (window as unknown as { webkitAudioContext?: typeof AudioContext })
        .webkitAudioContext
    if (!Ctor) return null
    audioContext = new Ctor()
  }
  if (audioContext.state === 'suspended') {
    void audioContext.resume()
  }
  return audioContext
}

interface ToneOptions {
  frequency: number
  slideTo?: number
  type?: OscillatorType
  duration: number
  gain: number
  delay?: number
}

function tone(ctx: AudioContext, options: ToneOptions): void {
  const start = ctx.currentTime + (options.delay ?? 0)
  const end = start + options.duration
  const oscillator = ctx.createOscillator()
  const envelope = ctx.createGain()

  oscillator.type = options.type ?? 'sine'
  oscillator.frequency.setValueAtTime(options.frequency, start)
  if (options.slideTo) {
    oscillator.frequency.exponentialRampToValueAtTime(
      Math.max(1, options.slideTo),
      end
    )
  }

  envelope.gain.setValueAtTime(0.0001, start)
  envelope.gain.exponentialRampToValueAtTime(
    Math.max(0.0002, options.gain),
    start + 0.012
  )
  envelope.gain.exponentialRampToValueAtTime(0.0001, end)

  oscillator.connect(envelope)
  envelope.connect(ctx.destination)
  oscillator.start(start)
  oscillator.stop(end + 0.03)
}

function noiseBurst(ctx: AudioContext, duration: number, gain: number): void {
  const frames = Math.floor(ctx.sampleRate * duration)
  const buffer = ctx.createBuffer(1, frames, ctx.sampleRate)
  const data = buffer.getChannelData(0)
  for (let i = 0; i < frames; i += 1) {
    data[i] = (Math.random() * 2 - 1) * (1 - i / frames)
  }
  const source = ctx.createBufferSource()
  const envelope = ctx.createGain()
  envelope.gain.value = gain
  source.buffer = buffer
  source.connect(envelope)
  envelope.connect(ctx.destination)
  source.start()
}

export function playSlotSound(sound: SlotSound): void {
  if (muted) return
  const ctx = getContext()
  if (!ctx) return

  switch (sound) {
    case 'tick': {
      // Барабаны стучат часто — ограничиваем частоту, чтобы не было треска.
      if (ctx.currentTime - lastTickAt < 0.055) return
      lastTickAt = ctx.currentTime
      tone(ctx, {
        frequency: 1150,
        slideTo: 900,
        type: 'square',
        duration: 0.028,
        gain: 0.03,
      })
      return
    }
    case 'lever': {
      tone(ctx, {
        frequency: 150,
        slideTo: 60,
        type: 'square',
        duration: 0.16,
        gain: 0.14,
      })
      tone(ctx, {
        frequency: 420,
        slideTo: 220,
        type: 'triangle',
        duration: 0.12,
        gain: 0.06,
        delay: 0.03,
      })
      return
    }
    case 'stop': {
      tone(ctx, {
        frequency: 190,
        slideTo: 70,
        type: 'square',
        duration: 0.14,
        gain: 0.16,
      })
      noiseBurst(ctx, 0.08, 0.05)
      return
    }
    case 'win': {
      ;[523.25, 659.25, 783.99, 1046.5].forEach((frequency, index) => {
        tone(ctx, {
          frequency,
          type: 'triangle',
          duration: 0.42,
          gain: 0.12,
          delay: index * 0.1,
        })
        tone(ctx, {
          frequency: frequency * 2,
          type: 'sine',
          duration: 0.3,
          gain: 0.04,
          delay: index * 0.1 + 0.02,
        })
      })
      return
    }
    case 'jackpot': {
      ;[523.25, 659.25, 783.99, 1046.5, 1318.5, 1567.98].forEach(
        (frequency, index) => {
          tone(ctx, {
            frequency,
            type: 'triangle',
            duration: 0.5,
            gain: 0.13,
            delay: index * 0.08,
          })
          tone(ctx, {
            frequency: frequency * 1.5,
            type: 'sine',
            duration: 0.35,
            gain: 0.05,
            delay: index * 0.08 + 0.03,
          })
        }
      )
      ;[0, 0.18, 0.36].forEach((delay) => {
        tone(ctx, {
          frequency: 130.81,
          type: 'square',
          duration: 0.18,
          gain: 0.08,
          delay,
        })
      })
      return
    }
    case 'lose': {
      tone(ctx, {
        frequency: 300,
        slideTo: 110,
        type: 'sawtooth',
        duration: 0.4,
        gain: 0.09,
      })
      return
    }
    case 'rate': {
      tone(ctx, {
        frequency: 660,
        type: 'sine',
        duration: 0.12,
        gain: 0.08,
      })
      tone(ctx, {
        frequency: 990,
        type: 'sine',
        duration: 0.16,
        gain: 0.06,
        delay: 0.08,
      })
      return
    }
  }
}
