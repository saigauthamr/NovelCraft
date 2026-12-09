export type NavTab = 'studio' | 'labs' | 'planning' | 'promises' | 'bible' | 'settings'

export interface HealthResponse {
  status: string
  version: string
  in_docker: boolean
  neo4j: { connected: boolean; isolation_mode: string; uri: string }
  langfuse: {
    enabled: boolean
    public_key: string | null
    secret_key_masked: string | null
    base_url: string | null
    configured: boolean
  }
  craft_registry: { checks: number; frameworks: number }
}

export interface OwnershipPreset {
  preset: string
  plan: 'writer' | 'ai'
  draft: 'writer' | 'ai'
  revise: 'writer' | 'ai'
  craft_language: 'none' | 'plain' | 'full'
  check_in: 'scene' | 'chapter' | 'arc'
}

export interface Project {
  id: string
  slug: string
  title: string
  root_path: string
  neo4j_database: string
  git_auto_commit: boolean
  auto_approve_minor: boolean
  ownership?: OwnershipPreset
}

export interface Chapter {
  id: string
  project_id: string
  number: number
  title: string
  slug: string
  status: string
  card_summary: string
  needs_continuity_check: boolean
}

export interface Scene {
  id: string
  project_id: string
  chapter_number: number
  scene_number: number
  global_seq: number
  title: string
  pov_character_id: string | null
  status: 'draft' | 'awaiting_review' | 'needs_revision' | 'accepted'
  rough_draft: string
  prose: string
  summary: string
  mood_tags: string[]
  word_count: number
  needs_continuity_check: boolean
}

export interface EntityRecord {
  id: string
  project_id: string
  kind: 'Character' | 'Location' | 'Faction' | 'Item' | 'WorldRule' | 'Event'
  name: string
  aliases: string[]
  summary: string
  attributes: Record<string, unknown>
  source_scene_ids: string[]
}

export interface StateAssertion {
  id: string
  subject_id: string
  subject_name: string
  predicate: string
  value: string
  from_scene_seq: number
  to_scene_seq: number | null
  source_scene_id: string
  status: string
}

export interface PromiseRecord {
  id: string
  project_id: string
  code: string
  description: string
  status: 'planned' | 'planted' | 'advancing' | 'paid' | 'dropped'
  planted_in: string
  advances: string
  payoff: string
}

export interface VoiceRule {
  id: string
  rule_text: string
  category: string
  status: 'proposed' | 'confirmed' | 'rejected'
  evidence_count: number
}

export interface StyleSample {
  id: string
  title: string
  mood_tags: string[]
  excerpt: string
}

export interface VoiceProfile {
  project_id: string
  pov: string
  tense: string
  distance: string
  cadence: string
  tone: string
  sheet_markdown: string
  vocab_preferred: string[]
  vocab_avoided: string[]
  rules: VoiceRule[]
  samples: StyleSample[]
}

export interface ProviderRow {
  id: string
  name: string
  kind: string
  base_url: string | null
  api_key_masked: string | null
  default_headers: Record<string, string>
  enabled: boolean
}

export interface ModelTarget {
  provider_id: string
  model_id: string
  context_window: number
  max_output_tokens: number
  temperature?: number | null
}

export interface ModelSlotRow {
  id: string
  slot_name: string
  node_override: string | null
  project_id: string | null
  chain: ModelTarget[]
}

export interface RunRecord {
  run_id: string
  thread_id: string
  project_id: string
  graph_name: string
  status: 'running' | 'interrupted' | 'completed' | 'error' | 'cancelled'
  output?: Record<string, unknown> | null
  interrupt?: Record<string, unknown> | null
  error_message?: string | null
  langfuse_trace_url?: string | null
  created_at: string
}

export interface StoryNextReport {
  recommended: {
    action_id: string
    title: string
    reason: string
    workflow: string
    target_id?: string | null
  } | null
  stats: {
    chapters: number
    scenes_total: number
    scenes_accepted: number
    scenes_flagged: number
    open_promises: number
    external_sync_drifts: number
  }
}
