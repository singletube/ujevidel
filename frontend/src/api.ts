import type {
  ActorSearchItem,
  AdminBatch,
  AdminCode,
  AdminGenerateCodesResponse,
  AdminLoginResponse,
  AdminUser,
  AdminUserHistory,
  AuthResponse,
  CalibrationRating,
  CalibrationStatus,
  CalibrationSubmitResult,
  CollectionItem,
  FavoriteActor,
  GuestJoinResponse,
  HistoryImportResult,
  Movie,
  PairPreview,
  PairState,
  RateMovieResponse,
  RecommendationItem,
  ReferralApplyResponse,
  ReferralInfo,
  SubscriptionActivateResponse,
  SubscriptionEvent,
  SubscriptionPlan,
  SubscriptionStatus,
  TasteProfile,
  TeamPreview,
  TeamState,
  TelegramLink,
  TelegramStatus,
  User,
} from './types'

const TOKEN_KEY = 'ujevidel_token'
const ADMIN_TOKEN_KEY = 'ujevidel_admin_token'

export class ApiError extends Error {
  status: number

  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string | null): void {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token)
  } else {
    localStorage.removeItem(TOKEN_KEY)
  }
}

export function getAdminToken(): string | null {
  return sessionStorage.getItem(ADMIN_TOKEN_KEY)
}

export function setAdminToken(token: string | null): void {
  if (token) {
    sessionStorage.setItem(ADMIN_TOKEN_KEY, token)
  } else {
    sessionStorage.removeItem(ADMIN_TOKEN_KEY)
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const token = getToken()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(init.headers as Record<string, string> | undefined),
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  const res = await fetch(path, { ...init, headers })
  if (!res.ok) {
    let detail = `Ошибка ${res.status}`
    try {
      const data = await res.json()
      if (data.detail) detail = data.detail
    } catch {
      // ignore
    }
    throw new ApiError(detail, res.status)
  }
  return res.json() as Promise<T>
}

async function adminRequest<T>(
  path: string,
  init: RequestInit = {}
): Promise<T> {
  const token = getAdminToken()
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...(init.headers as Record<string, string> | undefined),
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  const res = await fetch(path, { ...init, headers })
  if (!res.ok) {
    let detail = `Ошибка ${res.status}`
    try {
      const data = await res.json()
      if (data.detail) detail = data.detail
    } catch {
      // ignore
    }
    throw new ApiError(detail, res.status)
  }
  return res.json() as Promise<T>
}

export const api = {
  register: (payload: {
    username: string
    email: string
    display_name: string
    password: string
    referral_code?: string
  }) =>
    request<AuthResponse>('/api/auth/register', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  login: (payload: { username_or_email: string; password: string }) =>
    request<AuthResponse>('/api/auth/login', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  me: () => request<User>('/api/auth/me'),

  getDeck: (limit = 20, search = '') =>
    request<Movie[]>(
      `/api/movies/deck?limit=${limit}&search=${encodeURIComponent(search)}`
    ),

  getCalibrationStatus: () =>
    request<CalibrationStatus>('/api/movies/calibration/status'),

  getCalibration: (limit = 15) =>
    request<Movie[]>(`/api/movies/calibration?limit=${limit}`),

  submitCalibration: (ratings: CalibrationRating[]) =>
    request<CalibrationSubmitResult>('/api/movies/calibration', {
      method: 'POST',
      body: JSON.stringify({ ratings }),
    }),

  getCollection: (status?: string) =>
    request<CollectionItem[]>(
      `/api/movies/collection${status ? `?status=${encodeURIComponent(status)}` : ''}`
    ),

  rateMovie: (
    movieId: number,
    payload: {
      status: 'watched' | 'watchlist' | 'not_watched'
      quick_verdict?: 'like' | 'dislike' | null
      score?: number | null
      clear_score?: boolean
      liked_criteria?: string[]
      disliked_criteria?: string[]
    }
  ) =>
    request<RateMovieResponse>(`/api/movies/${movieId}/rate`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  deleteRating: (movieId: number) =>
    request<{ status: string; movie_id: number }>(`/api/movies/${movieId}/rate`, {
      method: 'DELETE',
    }),

  getKpStatus: () => request<{ configured: boolean }>('/api/movies/kp-status'),

  saveKpKey: (api_key: string, provider: 'unofficial' | 'dev' = 'unofficial') =>
    request<{ status: string; configured: boolean }>('/api/movies/kp-key', {
      method: 'POST',
      body: JSON.stringify({ api_key, provider }),
    }),

  getPersonalRecommendations: (params: {
    q?: string
    min_kp?: string
    min_imdb?: string
    genre?: string
    limit?: number
  }) => {
    const sp = new URLSearchParams()
    if (params.q) sp.set('q', params.q)
    if (params.min_kp) sp.set('min_kp', params.min_kp)
    if (params.min_imdb) sp.set('min_imdb', params.min_imdb)
    if (params.genre) sp.set('genre', params.genre)
    sp.set('limit', String(params.limit ?? 15))
    return request<RecommendationItem[]>(`/api/recommendations/personal?${sp.toString()}`)
  },

  getTasteProfile: () => request<TasteProfile>('/api/recommendations/taste-profile'),

  searchActors: (q: string, limit = 10) =>
    request<ActorSearchItem[]>(
      `/api/actors/search?q=${encodeURIComponent(q)}&limit=${limit}`
    ),

  getActorPhotos: (names: string[]) => {
    const sp = new URLSearchParams()
    names.forEach((name) => sp.append('names', name))
    return request<Record<string, string | null>>(`/api/actors/photos?${sp.toString()}`)
  },

  getFavoriteActors: () => request<FavoriteActor[]>('/api/actors/favorites'),

  addFavoriteActor: (name: string) =>
    request<FavoriteActor>('/api/actors/favorites', {
      method: 'POST',
      body: JSON.stringify({ name }),
    }),

  removeFavoriteActor: (actorId: number) =>
    request<{ status: string; actor_id: number }>(`/api/actors/favorites/${actorId}`, {
      method: 'DELETE',
    }),

  retrainModel: () =>
    request<{
      status: string
      trained: boolean
      final_loss?: number
      movies_updated?: number
      device?: string
    }>('/api/recommendations/retrain', { method: 'POST' }),

  createTeam: (payload: { name: string; vibe_prompt: string; allow_rewatch: boolean }) =>
    request<TeamState>('/api/teams', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  joinTeam: (code: string) =>
    request<TeamState>(`/api/teams/${encodeURIComponent(code)}/join`, {
      method: 'POST',
    }),

  getTeamPreview: (code: string) =>
    request<TeamPreview>(`/api/teams/${encodeURIComponent(code)}/preview`),

  joinTeamAsGuest: (code: string, display_name: string) =>
    request<GuestJoinResponse>(`/api/teams/${encodeURIComponent(code)}/join-guest`, {
      method: 'POST',
      body: JSON.stringify({ display_name }),
    }),

  getTeam: (code: string) => request<TeamState>(`/api/teams/${encodeURIComponent(code)}`),

  generateTeamDeck: (
    code: string,
    payload: { vibe_prompt: string; allow_rewatch: boolean; limit?: number }
  ) =>
    request<TeamState>(`/api/teams/${encodeURIComponent(code)}/generate`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  voteTeamMovie: (code: string, payload: { movie_id: number; vote: 'like' | 'dislike' }) =>
    request<TeamState>(`/api/teams/${encodeURIComponent(code)}/vote`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  createPair: (payload: { name: string; vibe_prompt: string; allow_rewatch: boolean }) =>
    request<PairState>('/api/pairs', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getMyPair: () => request<PairState | null>('/api/pairs/me'),

  getPairPreview: (code: string) =>
    request<PairPreview>(`/api/pairs/${encodeURIComponent(code)}/preview`),

  joinPair: (code: string) =>
    request<PairState>(`/api/pairs/${encodeURIComponent(code)}/join`, {
      method: 'POST',
    }),

  getPair: (code: string) =>
    request<PairState>(`/api/pairs/${encodeURIComponent(code)}`),

  generatePairDeck: (
    code: string,
    payload: { vibe_prompt: string; allow_rewatch: boolean; limit?: number }
  ) =>
    request<PairState>(`/api/pairs/${encodeURIComponent(code)}/generate`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  votePairMovie: (
    code: string,
    payload: { movie_id: number; vote: 'like' | 'dislike' }
  ) =>
    request<PairState>(`/api/pairs/${encodeURIComponent(code)}/vote`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  leavePair: (code: string) =>
    request<{ status: string; dissolved: boolean }>(
      `/api/pairs/${encodeURIComponent(code)}/leave`,
      { method: 'POST' }
    ),

  previewHistoryImport: (content: string) =>
    request<HistoryImportResult>('/api/import/history', {
      method: 'POST',
      body: JSON.stringify({ content, dry_run: true }),
    }),

  importHistory: (content: string) =>
    request<HistoryImportResult>('/api/import/history', {
      method: 'POST',
      body: JSON.stringify({ content, dry_run: false }),
    }),

  getSubscriptionPlans: () => request<SubscriptionPlan[]>('/api/subscriptions/plans'),

  getSubscriptionStatus: () =>
    request<SubscriptionStatus>('/api/subscriptions/status'),

  getSubscriptionHistory: (limit = 20) =>
    request<SubscriptionEvent[]>(`/api/subscriptions/history?limit=${limit}`),

  activateSubscription: (code: string) =>
    request<SubscriptionActivateResponse>('/api/subscriptions/activate', {
      method: 'POST',
      body: JSON.stringify({ code }),
    }),

  getReferralInfo: () => request<ReferralInfo>('/api/referrals/me'),

  applyReferral: (code: string) =>
    request<ReferralApplyResponse>('/api/referrals/apply', {
      method: 'POST',
      body: JSON.stringify({ code }),
    }),

  getTelegramStatus: () => request<TelegramStatus>('/api/telegram/status'),

  createTelegramLink: () =>
    request<TelegramLink>('/api/telegram/link', { method: 'POST' }),

  updateTelegramSettings: (notificationsEnabled: boolean) =>
    request<TelegramStatus>('/api/telegram/settings', {
      method: 'PATCH',
      body: JSON.stringify({ notifications_enabled: notificationsEnabled }),
    }),

  unlinkTelegram: () =>
    request<TelegramStatus>('/api/telegram/link', { method: 'DELETE' }),

  adminLogin: (secret: string) =>
    request<AdminLoginResponse>('/api/admin/login', {
      method: 'POST',
      body: JSON.stringify({ secret }),
    }),

  adminListBatches: () =>
    adminRequest<AdminBatch[]>('/api/admin/subscriptions/batches'),

  adminListCodes: (
    params: {
      state?: 'all' | 'free' | 'used'
      batch?: string
      limit?: number
      offset?: number
    } = {}
  ) => {
    const sp = new URLSearchParams()
    if (params.state) sp.set('state', params.state)
    if (params.batch) sp.set('batch', params.batch)
    if (params.limit) sp.set('limit', String(params.limit))
    if (params.offset) sp.set('offset', String(params.offset))
    return adminRequest<AdminCode[]>(
      `/api/admin/subscriptions/codes?${sp.toString()}`
    )
  },

  adminGenerateCodes: (payload: {
    plan: string
    count: number
    batch?: string | null
  }) =>
    adminRequest<AdminGenerateCodesResponse>('/api/admin/subscriptions/codes', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  adminRevokeCode: (codeId: number) =>
    adminRequest<{ status: string; id: number }>(
      `/api/admin/subscriptions/codes/${codeId}`,
      { method: 'DELETE' }
    ),

  adminSearchUsers: (query: string) =>
    adminRequest<AdminUser[]>(
      `/api/admin/users?query=${encodeURIComponent(query)}`
    ),

  adminUserHistory: (userId: number) =>
    adminRequest<AdminUserHistory>(`/api/admin/users/${userId}/history`),
}
