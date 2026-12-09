import type {
  Chapter,
  EntityRecord,
  HealthResponse,
  ModelSlotRow,
  ModelTarget,
  OwnershipPreset,
  Project,
  PromiseRecord,
  ProviderRow,
  RunRecord,
  Scene,
  StateAssertion,
  StoryNextReport,
  VoiceProfile,
} from '../types'

async function req<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    headers: { 'Content-Type': 'application/json', ...(init?.headers || {}) },
    ...init,
  })
  if (!res.ok) {
    const text = await res.text()
    throw new Error(text || `HTTP ${res.status}`)
  }
  return res.json() as Promise<T>
}

export const api = {
  health: () => req<HealthResponse>('/api/health'),

  // Projects
  listProjects: () => req<Project[]>('/api/projects'),
  createProject: (body: {
    title: string
    root_path?: string
    ownership?: OwnershipPreset
    git_auto_commit?: boolean
    auto_approve_minor?: boolean
  }) => req<Project>('/api/projects', { method: 'POST', body: JSON.stringify(body) }),
  attachProject: (body: { title: string; root_path: string; git_auto_commit?: boolean }) =>
    req<Project>('/api/projects/attach', { method: 'POST', body: JSON.stringify(body) }),
  getProject: (id: string) => req<Project>(`/api/projects/${id}`),
  updateProject: (id: string, body: Partial<Project>) =>
    req<Project>(`/api/projects/${id}`, { method: 'PATCH', body: JSON.stringify(body) }),
  getOwnership: (id: string) => req<OwnershipPreset>(`/api/projects/${id}/ownership`),
  updateOwnership: (id: string, preset: OwnershipPreset) =>
    req<OwnershipPreset>(`/api/projects/${id}/ownership`, { method: 'PUT', body: JSON.stringify(preset) }),
  storyNext: (id: string) => req<StoryNextReport>(`/api/projects/${id}/next`),
  syncScan: (id: string) =>
    req<{ drifts: Array<{ rel_path: string; status: string }> }>(`/api/projects/${id}/sync/scan`, {
      method: 'POST',
    }),

  // Chapters, Scenes, Files
  listChapters: (pid: string) => req<Chapter[]>(`/api/projects/${pid}/chapters`),
  createChapter: (pid: string, number: number, title: string) =>
    req<Chapter>(`/api/projects/${pid}/chapters`, {
      method: 'POST',
      body: JSON.stringify({ number, title }),
    }),
  listScenes: (pid: string) => req<Scene[]>(`/api/projects/${pid}/scenes`),
  createScene: (
    pid: string,
    body: { chapter_number: number; scene_number: number; title: string; rough_draft?: string },
  ) => req<Scene>(`/api/projects/${pid}/scenes`, { method: 'POST', body: JSON.stringify(body) }),
  updateScene: (pid: string, sid: string, body: Partial<Scene>) =>
    req<Scene>(`/api/projects/${pid}/scenes/${sid}`, { method: 'PATCH', body: JSON.stringify(body) }),
  readFile: (pid: string, relPath: string) =>
    req<{ rel_path: string; content: string }>(`/api/projects/${pid}/files/${relPath}`),
  writeFile: (pid: string, relPath: string, content: string) =>
    req<{ rel_path: string; sha256: string }>(`/api/projects/${pid}/files/${relPath}`, {
      method: 'PUT',
      body: JSON.stringify({ content }),
    }),

  // Workflow Runs
  startRun: (pid: string, graphName: string, input: Record<string, unknown>, threadId?: string) =>
    req<RunRecord>(`/api/projects/${pid}/runs/${graphName}`, {
      method: 'POST',
      body: JSON.stringify({ input, thread_id: threadId }),
    }),
  getRun: (runId: string) => req<RunRecord>(`/api/runs/${runId}`),
  resumeRun: (runId: string, payload: Record<string, unknown>) =>
    req<RunRecord>(`/api/runs/${runId}/resume`, {
      method: 'POST',
      body: JSON.stringify({ payload }),
    }),
  cancelRun: (runId: string) =>
    req<{ cancelled: boolean }>(`/api/runs/${runId}/cancel`, { method: 'POST' }),

  // KB, Graph, Promises, Voice, Overrides
  listEntities: (pid: string) => req<EntityRecord[]>(`/api/projects/${pid}/kb/entities`),
  createEntity: (pid: string, body: { kind: string; name: string; summary: string; aliases?: string[] }) =>
    req<EntityRecord>(`/api/projects/${pid}/kb/entities`, { method: 'POST', body: JSON.stringify(body) }),
  deleteEntity: (pid: string, eid: string) =>
    req<{ deleted: boolean }>(`/api/projects/${pid}/kb/entities/${eid}`, { method: 'DELETE' }),
  kbGraph: (pid: string, asOf?: number) =>
    req<{
      nodes: Array<{ id: string; label: string; kind: string; summary: string }>
      edges: Array<{ source: string; target: string; type: string; summary: string }>
      assertions: StateAssertion[]
    }>(`/api/projects/${pid}/kb/graph${asOf !== undefined ? `?as_of_scene_seq=${asOf}` : ''}`),
  kbContinuity: (pid: string, sceneSeq: number) =>
    req<StateAssertion[]>(`/api/projects/${pid}/kb/continuity?scene_seq=${sceneSeq}`),
  listPromises: (pid: string) => req<PromiseRecord[]>(`/api/projects/${pid}/promises`),
  upsertPromise: (pid: string, promise: Partial<PromiseRecord> & { code: string; description: string }) =>
    req<PromiseRecord>(`/api/projects/${pid}/promises`, {
      method: 'POST',
      body: JSON.stringify({ project_id: pid, status: 'planted', planted_in: '', advances: '', payoff: '', ...promise }),
    }),
  getVoice: (pid: string) => req<VoiceProfile>(`/api/projects/${pid}/voice`),
  updateVoice: (pid: string, voice: VoiceProfile) =>
    req<VoiceProfile>(`/api/projects/${pid}/voice`, { method: 'PUT', body: JSON.stringify(voice) }),
  listRejectedFacts: (pid: string) =>
    req<Array<{ id: string; fact_summary: string; reason: string }>>(`/api/projects/${pid}/rejected-facts`),
  listOverrides: (pid: string) =>
    req<Array<{ id: string; check_id: string; scope: string; reason: string }>>(`/api/projects/${pid}/overrides`),
  createOverride: (pid: string, body: { check_id: string; scope?: string; target_id?: string; reason: string }) =>
    req(`/api/projects/${pid}/overrides`, { method: 'POST', body: JSON.stringify(body) }),
  deleteOverride: (pid: string, oid: string) =>
    req(`/api/projects/${pid}/overrides/${oid}`, { method: 'DELETE' }),

  // Providers, Model Slots, Observability, Telemetry
  listProviders: () => req<ProviderRow[]>('/api/providers'),
  upsertProvider: (body: {
    id: string
    name: string
    kind: string
    base_url?: string | null
    api_key_ref?: string | null
    enabled?: boolean
  }) => req<ProviderRow>('/api/providers', { method: 'POST', body: JSON.stringify(body) }),
  testProvider: (id: string) =>
    req<{ ok: boolean; models: string[]; message: string }>(`/api/providers/${id}/test`, { method: 'POST' }),
  listModelSlots: (pid?: string) =>
    req<ModelSlotRow[]>(`/api/model-slots${pid ? `?project_id=${pid}` : ''}`),
  setModelSlot: (body: { slot_name: string; chain: ModelTarget[]; node_override?: string | null; project_id?: string | null }) =>
    req<ModelSlotRow>('/api/model-slots', { method: 'PUT', body: JSON.stringify(body) }),
  getLangfuse: () => req<HealthResponse['langfuse']>('/api/observability/langfuse'),
  updateLangfuse: (body: { enabled: boolean; public_key?: string | null; secret_key_ref?: string | null; base_url?: string | null }) =>
    req<HealthResponse['langfuse']>('/api/observability/langfuse', { method: 'PUT', body: JSON.stringify(body) }),
  testLangfuse: () =>
    req<{ ok: boolean; configured: boolean; message: string }>('/api/observability/langfuse/test', { method: 'POST' }),
  telemetryRuns: (pid?: string) =>
    req<RunRecord[]>(`/api/telemetry/runs${pid ? `?project_id=${pid}` : ''}`),
}
