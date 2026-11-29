import { useEffect, useState } from 'react'

interface ActorAvatarProps {
  name: string
  photoUrl?: string | null
  size?: number
  shape?: 'circle' | 'square'
  className?: string
}

function hashName(name: string): number {
  let hash = 0
  for (let i = 0; i < name.length; i += 1) {
    hash = (hash * 31 + name.charCodeAt(i)) % 360
  }
  return hash
}

function initialsOf(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean)
  return parts
    .slice(0, 2)
    .map((p) => p[0]?.toUpperCase() ?? '')
    .join('')
}

export function ActorAvatar({
  name,
  photoUrl,
  size = 40,
  shape = 'circle',
  className = '',
}: ActorAvatarProps) {
  const [failed, setFailed] = useState(false)
  useEffect(() => setFailed(false), [photoUrl])

  const radius = shape === 'square' ? 'rounded-2xl' : 'rounded-full'

  if (photoUrl && !failed) {
    return (
      <img
        src={photoUrl}
        alt={name}
        referrerPolicy="no-referrer"
        loading="lazy"
        onError={() => setFailed(true)}
        className={`${radius} object-cover object-top bg-zinc-800 border border-zinc-700 shrink-0 ${className}`}
        style={{ width: size, height: size }}
      />
    )
  }

  const hue = hashName(name)
  return (
    <div
      className={`${radius} shrink-0 flex items-center justify-center border border-zinc-700/70 text-white/85 font-bold select-none ${className}`}
      style={{
        width: size,
        height: size,
        fontSize: Math.max(9, Math.round(size * 0.34)),
        background: `linear-gradient(135deg, hsl(${hue} 45% 32%), hsl(${(hue + 55) % 360} 55% 18%))`,
      }}
      title={name}
    >
      {initialsOf(name) || '🎭'}
    </div>
  )
}
