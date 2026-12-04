export interface User {
  id: number
  username: string
  email: string
  display_name: string
  avatar_color: string
  telegram_id?: number | null
  telegram_username?: string | null
  referral_code?: string | null
  subscription_until?: string | null
  subscription_active?: boolean
  created_at: string
}

export interface AuthResponse {
  access_token: string
  token_type: string
  user: User
}

export interface SubscriptionPlan {
  key: string
  label: string
  duration_seconds: number
}

export interface SubscriptionStatus {
  active: boolean
  subscription_until?: string | null
  remaining_seconds: number
  plans: SubscriptionPlan[]
}

export interface SubscriptionActivateResponse {
  message: string
  activated_plan: string
  activated_plan_label: string
  subscription_until: string
  remaining_seconds: number
  active: boolean
  referral_bonus_seconds: number
  referral_bonus_days: number
  referral_message?: string | null
}

export interface SubscriptionEvent {
  id: number
  plan: string
  plan_label: string
  duration_seconds: number
  kind: 'activation' | 'extension' | 'referral_bonus'
  code?: string | null
  batch?: string | null
  previous_until?: string | null
  new_until: string
  created_at: string
}

export interface ReferralItem {
  id: number
  display_name: string
  username: string
  status: 'pending' | 'rewarded' | 'rejected'
  source: 'registration' | 'apply'
  bonus_days: number
  referrer_reward_seconds: number
  referred_reward_seconds: number
  capped: boolean
  created_at: string
  rewarded_at?: string | null
}

export interface ReferralApplied {
  referrer_display_name: string
  referrer_username: string
  code: string
  status: 'pending' | 'rewarded' | 'rejected'
  bonus_days: number
  created_at: string
  rewarded_at?: string | null
}

export interface ReferralInfo {
  code: string
  link_path: string
  bonus_days: number
  bonus_seconds: number
  invited_count: number
  rewarded_count: number
  bonus_seconds_earned: number
  bonus_days_earned: number
  max_rewards: number
  rewards_left?: number | null
  can_apply: boolean
  applied?: ReferralApplied | null
  referrals: ReferralItem[]
}

export interface ReferralApplyResponse {
  message: string
  applied: ReferralApplied
}

export interface HistoryImportPreviewItem {
  line: number
  title: string
  year?: number | null
  movie_id?: number | null
  matched_title?: string | null
  matched_year?: number | null
  status: 'watched' | 'watchlist' | 'not_watched'
  score?: number | null
  verdict?: 'like' | 'dislike' | null
  action: 'create' | 'update' | 'skip'
  match: string
}

export interface HistoryImportMiss {
  line: number
  title: string
  year?: number | null
  reason: string
}

export interface HistoryImportResult {
  dry_run: boolean
  total: number
  imported: number
  updated: number
  skipped: number
  not_found_count: number
  not_found: HistoryImportMiss[]
  errors: string[]
  preview: HistoryImportPreviewItem[]
}

export interface TelegramStatus {
  configured: boolean
  linked: boolean
  telegram_id?: number | null
  telegram_username?: string | null
  notifications_enabled: boolean
}

export interface TelegramLink {
  deep_link: string
  token: string
  expires_at: string
  bot_username: string
}

export interface AdminLoginResponse {
  access_token: string
  token_type: string
}

export interface AdminCode {
  id: number
  code_masked: string
  plan: string
  plan_label: string
  duration_seconds: number
  batch?: string | null
  is_used: boolean
  activated_at?: string | null
  activated_by_user_id?: number | null
  activated_by_username?: string | null
  created_at: string
}

export interface AdminBatch {
  batch?: string | null
  total: number
  used: number
  free: number
}

export interface AdminGenerateCodesResponse {
  plan: string
  plan_label: string
  count: number
  codes: string[]
}

export interface AdminUser {
  id: number
  username: string
  display_name: string
  email: string
  subscription_active: boolean
  subscription_until?: string | null
  created_at: string
}

export interface AdminUserHistory {
  user: AdminUser
  events: SubscriptionEvent[]
}

export interface Movie {
  id: number
  imdb_id?: string | null
  tmdb_id?: number | null
  kp_id?: number | null
  title_ru: string
  title_orig: string
  release_year: number
  runtime_minutes?: number | null
  overview: string
  poster_url?: string | null
  backdrop_url?: string | null
  genres: string[]
  countries: string[]
  directors: string[]
  cinematographers: string[]
  cast_members: string[]
  keywords: string[]
  imdb_rating?: number | null
  imdb_votes?: number | null
  kp_rating?: number | null
  kp_votes?: number | null
  criteria_profile: Record<string, number>
}

export interface UserRating {
  id: number
  movie_id: number
  status: 'watched' | 'watchlist' | 'not_watched'
  quick_verdict?: 'like' | 'dislike' | null
  score?: number | null
  liked_criteria: string[]
  disliked_criteria: string[]
  updated_at: string
}

export interface CollectionItem {
  movie: Movie
  rating: UserRating
}

export interface RateMovieResponse {
  rating: UserRating
  ask_criteria_feedback: 'positive' | 'negative' | null
}

export interface CalibrationRating {
  movie_id: number
  status: 'watched' | 'watchlist' | 'not_watched'
  quick_verdict?: 'like' | 'dislike' | null
  score?: number | null
}

export interface CalibrationStatus {
  rated_count: number
  min_ratings: number
  needs_calibration: boolean
}

export interface CalibrationSubmitResult {
  saved: number
  skipped: number
}

export interface RecommendationItem {
  movie: Movie
  match_score: number
  vibe_similarity: number
  neural_score: number
  favorite_actor_hits: number
  reasons: string[]
}

export interface FavoriteActor {
  id: number
  name: string
  photo_url?: string | null
}

export interface ActorSearchItem {
  name: string
  photo_url?: string | null
  movies_count: number
  is_favorite: boolean
}

export interface TasteStatItem {
  name: string
  weight: number
  count: number
}

export interface TasteProfile {
  total_watched: number
  total_watchlist: number
  avg_score?: number | null
  top_criteria: TasteStatItem[]
  top_directors: TasteStatItem[]
  top_cinematographers: TasteStatItem[]
  top_actors: TasteStatItem[]
  top_genres: TasteStatItem[]
  neural_model_ready: boolean
  device: string
}

export interface TeamMember {
  user_id: number
  username: string
  display_name: string
  avatar_color: string
}

export interface TeamCandidate {
  movie: Movie
  team_score: number
  min_user_score: number
  mean_user_score: number
  reasons: string[]
  favorite_actor_hits: number
  liked_by_user_ids: number[]
  disliked_by_user_ids: number[]
}

export interface TeamState {
  id: number
  code: string
  name: string
  host_user_id: number
  vibe_prompt: string
  allow_rewatch: boolean
  status: 'lobby' | 'voting' | 'matched'
  matched_movie?: Movie | null
  members: TeamMember[]
  candidates: TeamCandidate[]
}

export interface TeamPreview {
  code: string
  name: string
  host_display_name: string
  member_count: number
  status: 'lobby' | 'voting' | 'matched'
  vibe_prompt: string
}

export interface GuestJoinResponse {
  access_token: string
  token_type: string
  user: User
  team: TeamState
}

export interface PairMember {
  user_id: number
  username: string
  display_name: string
  avatar_color: string
}

export interface PairCandidate {
  movie: Movie
  team_score: number
  min_user_score: number
  mean_user_score: number
  reasons: string[]
  favorite_actor_hits: number
  liked_by_user_ids: number[]
  disliked_by_user_ids: number[]
}

export interface PairState {
  id: number
  code: string
  name: string
  created_by_user_id: number
  vibe_prompt: string
  allow_rewatch: boolean
  status: 'waiting' | 'active' | 'matched'
  matched_movie?: Movie | null
  members: PairMember[]
  candidates: PairCandidate[]
}

export interface PairPreview {
  code: string
  name: string
  creator_display_name: string
  member_count: number
  status: 'waiting' | 'active' | 'matched'
  vibe_prompt: string
}

export type CriteriaGroup =
  | 'Сюжет и смысл'
  | 'Визуал и звук'
  | 'Актеры и герои'
  | 'Атмосфера и эмоции'

export const CRITERIA_GROUPS: CriteriaGroup[] = [
  'Сюжет и смысл',
  'Визуал и звук',
  'Актеры и герои',
  'Атмосфера и эмоции',
]

export const CRITERIA_OPTIONS: {
  key: string
  label: string
  emoji: string
  group: CriteriaGroup
}[] = [
  // Сюжет и смысл
  { key: 'script', label: 'Сценарий / Сюжет', emoji: '📜', group: 'Сюжет и смысл' },
  { key: 'plot_twist', label: 'Твисты / Интрига', emoji: '🌀', group: 'Сюжет и смысл' },
  { key: 'dialogues', label: 'Диалоги / Цитаты', emoji: '💬', group: 'Сюжет и смысл' },
  { key: 'ending', label: 'Сильная концовка', emoji: '🏁', group: 'Сюжет и смысл' },
  { key: 'depth', label: 'Глубина / Философия', emoji: '🧠', group: 'Сюжет и смысл' },
  { key: 'originality', label: 'Оригинальность идеи', emoji: '💡', group: 'Сюжет и смысл' },

  // Визуал и звук
  { key: 'cinematography', label: 'Операторская работа', emoji: '🎥', group: 'Визуал и звук' },
  { key: 'visual_style', label: 'Визуальный стиль / Цветокор', emoji: '🎨', group: 'Визуал и звук' },
  { key: 'vfx', label: 'Спецэффекты / Экшн', emoji: '💥', group: 'Визуал и звук' },
  { key: 'costumes_decor', label: 'Декорации и костюмы', emoji: '🏛️', group: 'Визуал и звук' },
  { key: 'soundtrack', label: 'Саундтрек / Музыка', emoji: '🎵', group: 'Визуал и звук' },
  { key: 'sound_design', label: 'Звуковой дизайн', emoji: '🔊', group: 'Визуал и звук' },

  // Актеры и герои
  { key: 'acting', label: 'Актерская игра', emoji: '🎭', group: 'Актеры и герои' },
  { key: 'characters', label: 'Харизма / Развитие героев', emoji: '🦸', group: 'Актеры и герои' },
  { key: 'antagonist', label: 'Крутой антагонист', emoji: '😈', group: 'Актеры и герои' },
  { key: 'chemistry', label: 'Химия персонажей', emoji: '⚡', group: 'Актеры и герои' },
  { key: 'directing', label: 'Режиссура', emoji: '🎬', group: 'Актеры и герои' },

  // Атмосфера и эмоции
  { key: 'setting', label: 'Сеттинг / Мир фильма', emoji: '🌍', group: 'Атмосфера и эмоции' },
  { key: 'atmosphere', label: 'Атмосфера / Вайб', emoji: '🌫️', group: 'Атмосфера и эмоции' },
  { key: 'pacing', label: 'Темп / Динамика', emoji: '⏳', group: 'Атмосфера и эмоции' },
  { key: 'tension', label: 'Саспенс / Напряжение', emoji: '😰', group: 'Атмосфера и эмоции' },
  { key: 'humor', label: 'Юмор / Ирония', emoji: '😂', group: 'Атмосфера и эмоции' },
  { key: 'emotional', label: 'Эмоции / Драматизм', emoji: '💔', group: 'Атмосфера и эмоции' },
  { key: 'realism', label: 'Реализм / Достоверность', emoji: '🔍', group: 'Атмосфера и эмоции' },
]

/**
 * 8 главных аспектов, которые показываем сразу.
 * Остальные 16 скрыты под кнопкой «Ещё аспекты», чтобы шторка не превращалась
 * в простыню из мелких пунктов.
 */
export const MAIN_CRITERIA_KEYS: string[] = [
  'script',
  'acting',
  'directing',
  'cinematography',
  'atmosphere',
  'soundtrack',
  'pacing',
  'ending',
]
