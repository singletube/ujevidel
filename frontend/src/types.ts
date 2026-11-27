export interface User {
  id: number
  username: string
  email: string
  display_name: string
  avatar_color: string
  telegram_id?: number | null
  created_at: string
}

export interface AuthResponse {
  access_token: string
  token_type: string
  user: User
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

export interface RecommendationItem {
  movie: Movie
  match_score: number
  vibe_similarity: number
  neural_score: number
  reasons: string[]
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

export const CRITERIA_OPTIONS: { key: string; label: string; emoji: string }[] = [
  { key: 'setting', label: 'Сеттинг / Атмосфера', emoji: '🌍' },
  { key: 'acting', label: 'Актерская игра', emoji: '🎭' },
  { key: 'directing', label: 'Режиссура', emoji: '🎬' },
  { key: 'cinematography', label: 'Операторская работа', emoji: '🎥' },
  { key: 'script', label: 'Сценарий / Твисты', emoji: '📜' },
  { key: 'soundtrack', label: 'Саундтрек', emoji: '🎵' },
  { key: 'pacing', label: 'Темп / Динамика', emoji: '⏳' },
]
