import { useEffect, useState } from 'react'
import {
  Activity,
  ArrowDown,
  ArrowUp,
  Check,
  CheckCircle2,
  Database,
  ExternalLink,
  FolderSync,
  Loader2,
  Pencil,
  Plus,
  RefreshCw,
  Save,
  Trash2,
} from 'lucide-react'
import { api } from '../api/client'
import { useRunStream } from '../hooks/useRunStream'
import type {
  HealthResponse,
  ModelSlotRow,
  ModelTarget,
  OwnershipPreset,
  Project,
  ProviderRow,
  RunRecord,
} from '../types'

const SLOT_NAMES = ['planner', 'drafter', 'critic', 'reviser', 'extractor', 'embedding'] as const

export function SettingsPage({
  project,
  health,
  onProjectUpdated,
}: {
  project: Project | null
  health: HealthResponse | null
  onProjectUpdated: () => void
}) {
  const [ownership, setOwnership] = useState<OwnershipPreset | null>(null)
  const [providers, setProviders] = useState<ProviderRow[]>([])
  const [discovered, setDiscovered] = useState<Record<string, { ok: boolean; models: string[]; message: string }>>({})
  const [slots, setSlots] = useState<Record<string, ModelTarget[]>>({})
  const [runs, setRuns] = useState<RunRecord[]>([])
  const [drifts, setDrifts] = useState<Array<{ rel_path: string; status: string }>>([])
  const [syncRunId, setSyncRunId] = useState<string | null>(null)
  const { run: syncRun, activeNode: syncNode, refreshRun: refreshSyncRun } = useRunStream(syncRunId)

  // Inline provider edit state
  const [editingProvId, setEditingProvId] = useState<string | null>(null)
  const [editProvUrl, setEditProvUrl] = useState('')
  const [editProvKey, setEditProvKey] = useState('')
  const [editProvEnabled, setEditProvEnabled] = useState(true)

  // Langfuse state
  const [lfEnabled, setLfEnabled] = useState(false)
  const [lfPublicKey, setLfPublicKey] = useState('')
  const [lfSecretKey, setLfSecretKey] = useState('')
  const [lfBaseUrl, setLfBaseUrl] = useState('http://localhost:3000')
  const [lfStatus, setLfStatus] = useState<string | null>(null)

  // New provider quick form
  const [newProvId, setNewProvId] = useState('')
  const [newProvUrl, setNewProvUrl] = useState('')
  const [newProvKey, setNewProvKey] = useState('')

  useEffect(() => {
    api.listProviders().then(setProviders).catch(() => {})
    api
      .listModelSlots()
      .then((rows: ModelSlotRow[]) => {
        const mapped: Record<string, ModelTarget[]> = {}
        for (const r of rows) {
          if (!r.project_id && !r.node_override) mapped[r.slot_name] = r.chain
        }
        setSlots(mapped)
      })
      .catch(() => {})
    api.telemetryRuns(project?.id).then(setRuns).catch(() => {})
    api
      .getLangfuse()
      .then((lf) => {
        setLfEnabled(lf.enabled)
        setLfBaseUrl(lf.base_url || 'http://localhost:3000')
      })
      .catch(() => {})
    if (project) {
      api.getOwnership(project.id).then(setOwnership).catch(() => {})
    }
  }, [project?.id])

  const handleTestProvider = async (id: string) => {
    const res = await api.testProvider(id)
    setDiscovered((prev) => ({ ...prev, [id]: res }))
  }

  const handleAddTarget = (slotName: string) => {
    const defaultProv = providers[0]?.id || 'openrouter'
    setSlots((prev) => ({
      ...prev,
      [slotName]: [
        ...(prev[slotName] || []),
        { provider_id: defaultProv, model_id: '', context_window: 128000, max_output_tokens: 4096 },
      ],
    }))
  }

  const handleMoveTarget = (slotName: string, idx: number, dir: -1 | 1) => {
    setSlots((prev) => {
      const list = [...(prev[slotName] || [])]
      const targetIdx = idx + dir
      if (targetIdx < 0 || targetIdx >= list.length) return prev
      ;[list[idx], list[targetIdx]] = [list[targetIdx], list[idx]]
      return { ...prev, [slotName]: list }
    })
  }

  const handleSaveSlot = async (slotName: string) => {
    await api.setModelSlot({ slot_name: slotName, chain: slots[slotName] || [] })
  }

  const handleSaveLangfuse = async () => {
    await api.updateLangfuse({
      enabled: lfEnabled,
      public_key: lfPublicKey || undefined,
      secret_key_ref: lfSecretKey || undefined,
      base_url: lfBaseUrl || undefined,
    })
    const test = await api.testLangfuse()
    setLfStatus(test.message)
  }

  const handleSyncScan = async () => {
    if (!project) return
    const res = await api.syncScan(project.id)
    setDrifts(res.drifts)
  }

  const handleStartSyncApply = async () => {
    if (!project) return
    const started = await api.startRun(project.id, 'adopt_sync', { mode: 'sync' })
    setSyncRunId(started.run_id)
  }

  const handleApproveSync = async (approved: boolean) => {
    if (!syncRunId) return
    await api.resumeRun(syncRunId, { approved })
    await refreshSyncRun()
    if (approved && project) {
      const res = await api.syncScan(project.id)
      setDrifts(res.drifts)
    }
  }

  const syncGate =
    syncRun?.status === 'interrupted' && syncRun.interrupt?.gate === 'adopt_sync_approval' ? syncRun.interrupt : null

  return (
    <div className="mx-auto flex h-full max-w-5xl flex-col gap-6 overflow-y-auto p-6">
      {/* System Status Banner */}
      <section className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="rounded-xl border border-[#242833] bg-[#15171e] p-4">
          <div className="flex items-center gap-2 text-xs font-semibold text-[#c9a25e]">
            <Database className="h-4 w-4" /> Neo4j / DozerDB
          </div>
          <div className="mt-1 text-sm font-medium text-[#f3efe6]">
            {health?.neo4j.connected ? 'Connected' : 'Offline (In-Memory Fallback)'}
          </div>
          <div className="mt-0.5 font-mono text-[11px] text-[#8c93a3]">
            mode: {health?.neo4j.isolation_mode || 'unknown'}
          </div>
        </div>

        <div className="rounded-xl border border-[#242833] bg-[#15171e] p-4">
          <div className="flex items-center gap-2 text-xs font-semibold text-sky-400">
            <Activity className="h-4 w-4" /> Langfuse v3 Observability
          </div>
          <div className="mt-1 text-sm font-medium text-[#f3efe6]">
            {health?.langfuse.configured ? 'Tracing Active' : 'Disabled (Zero Overhead)'}
          </div>
          <div className="mt-0.5 font-mono text-[11px] text-[#8c93a3]">
            {health?.langfuse.base_url || 'Not configured'}
          </div>
        </div>

        <div className="rounded-xl border border-[#242833] bg-[#15171e] p-4">
          <div className="flex items-center gap-2 text-xs font-semibold text-emerald-400">
            <CheckCircle2 className="h-4 w-4" /> Craft Registry
          </div>
          <div className="mt-1 text-sm font-medium text-[#f3efe6]">
            {health?.craft_registry.checks ?? 0} Checks · {health?.craft_registry.frameworks ?? 0} Frameworks
          </div>
          <div className="mt-0.5 text-[11px] text-[#8c93a3]">
            {health?.in_docker ? 'Running in Docker' : 'Running Natively'}
          </div>
        </div>
      </section>

      {/* Project Ownership Presets & Markdown Sync */}
      {project && ownership && (
        <section className="rounded-xl border border-[#242833] bg-[#15171e] p-5">
          <div className="flex items-center justify-between">
            <h3 className="text-sm font-semibold text-[#f3efe6]">Project Ownership &amp; Trust Settings ({project.title})</h3>
            <button
              onClick={async () => {
                await api.updateOwnership(project.id, ownership)
                onProjectUpdated()
              }}
              className="inline-flex items-center gap-1 rounded-md bg-[#c9a25e] px-3 py-1 text-xs font-semibold text-[#111215]"
            >
              <Save className="h-3.5 w-3.5" /> Save Ownership
            </button>
          </div>
          <div className="mt-3 grid grid-cols-2 gap-3 text-xs sm:grid-cols-5">
            {(['plan', 'draft', 'revise'] as const).map((stage) => (
              <label key={stage} className="flex flex-col gap-1">
                <span className="uppercase text-[#8c93a3]">{stage}</span>
                <select
                  value={ownership[stage]}
                  onChange={(e) => setOwnership({ ...ownership, [stage]: e.target.value as 'writer' | 'ai' })}
                  className="rounded border border-[#2b2f3b] bg-[#101217] px-2 py-1.5 text-white"
                >
                  <option value="writer">Writer</option>
                  <option value="ai">AI</option>
                </select>
              </label>
            ))}
            <label className="flex flex-col gap-1">
              <span className="uppercase text-[#8c93a3]">Craft Language</span>
              <select
                value={ownership.craft_language}
                onChange={(e) =>
                  setOwnership({ ...ownership, craft_language: e.target.value as OwnershipPreset['craft_language'] })
                }
                className="rounded border border-[#2b2f3b] bg-[#101217] px-2 py-1.5 text-white"
              >
                <option value="none">None</option>
                <option value="plain">Plain</option>
                <option value="full">Full Terms</option>
              </select>
            </label>
            <label className="flex flex-col gap-1">
              <span className="uppercase text-[#8c93a3]">Check-In</span>
              <select
                value={ownership.check_in}
                onChange={(e) => setOwnership({ ...ownership, check_in: e.target.value as OwnershipPreset['check_in'] })}
                className="rounded border border-[#2b2f3b] bg-[#101217] px-2 py-1.5 text-white"
              >
                <option value="scene">Every Scene</option>
                <option value="chapter">Every Chapter</option>
                <option value="arc">Every Arc</option>
              </select>
            </label>
          </div>

          <div className="mt-4 flex flex-wrap items-center gap-5 border-t border-[#242833] pt-3 text-xs">
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={project.auto_approve_minor}
                onChange={async (e) => {
                  await api.updateProject(project.id, { auto_approve_minor: e.target.checked })
                  onProjectUpdated()
                }}
                className="accent-[#c9a25e]"
              />
              Auto-approve minor facts (still pauses for major facts &amp; contradictions)
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={project.git_auto_commit}
                onChange={async (e) => {
                  await api.updateProject(project.id, { git_auto_commit: e.target.checked })
                  onProjectUpdated()
                }}
                className="accent-[#c9a25e]"
              />
              Auto-commit accepted scenes to Git
            </label>
            <button
              onClick={handleSyncScan}
              className="ml-auto inline-flex items-center gap-1.5 rounded border border-[#2d313d] bg-[#1a1d26] px-2.5 py-1 text-xs text-[#e5c17d] hover:bg-[#232732]"
            >
              <FolderSync className="h-3.5 w-3.5" /> Scan External Markdown Edits
            </button>
          </div>

          {drifts.length > 0 && (
            <div className="mt-3 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="font-semibold text-amber-300">{drifts.length} changed file(s) detected on disk:</div>
                <button
                  onClick={handleStartSyncApply}
                  disabled={syncRun?.status === 'running'}
                  className="inline-flex items-center gap-1.5 rounded bg-amber-500 px-2.5 py-1 text-xs font-semibold text-[#111215] hover:bg-amber-400 disabled:opacity-50"
                >
                  {syncRun?.status === 'running' ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <FolderSync className="h-3.5 w-3.5" />
                  )}
                  {syncRun?.status === 'running'
                    ? `Extracting diff (${syncNode || 'running'})...`
                    : 'Sync Changes into Neo4j'}
                </button>
              </div>
              <ul className="mt-1 list-disc pl-5 text-amber-100">
                {drifts.map((d) => (
                  <li key={d.rel_path}>
                    <span className="font-mono">{d.rel_path}</span> ({d.status})
                  </li>
                ))}
              </ul>

              {syncGate && (
                <div className="mt-3 rounded-lg border border-[#c9a25e]/40 bg-[#16181e] p-3">
                  <div className="text-xs font-semibold text-[#e5c17d]">
                    Sync Preview — Approve Extracted Neo4j Updates
                  </div>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {((syncGate.proposed_entities as Array<{ name: string; kind: string }>) || []).map((e) => (
                      <span
                        key={e.name}
                        className="rounded-full border border-[#2d3240] bg-[#101217] px-2 py-0.5 text-[11px] text-[#eceae4]"
                      >
                        <span className="font-mono text-[10px] text-[#c9a25e]">{e.kind}</span> {e.name}
                      </span>
                    ))}
                  </div>
                  <div className="mt-3 flex justify-end gap-2">
                    <button
                      onClick={() => handleApproveSync(false)}
                      className="rounded bg-[#262a34] px-2.5 py-1 text-xs text-white"
                    >
                      Decline
                    </button>
                    <button
                      onClick={() => handleApproveSync(true)}
                      className="inline-flex items-center gap-1 rounded bg-emerald-600 px-3 py-1 text-xs font-semibold text-white hover:bg-emerald-500"
                    >
                      <Check className="h-3.5 w-3.5" /> Approve &amp; Commit Sync
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}
        </section>
      )}

      {/* Providers & Local Discovery */}
      <section className="rounded-xl border border-[#242833] bg-[#15171e] p-5">
        <h3 className="text-sm font-semibold text-[#f3efe6]">LLM &amp; Embedding Providers</h3>
        <p className="mt-0.5 text-xs text-[#8c93a3]">
          Secrets are stored strictly outside your story Git repos (use <code className="text-[#c9a25e]">env:VAR_NAME</code>{' '}
          or app-local keys).
        </p>

        <div className="mt-3 space-y-2">
          {providers.map((p) => (
            <div key={p.id} className="rounded-lg border border-[#252934] bg-[#101217] p-3 text-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <span className="font-semibold text-[#f3efe6]">{p.name}</span>{' '}
                  <span className="rounded bg-[#222634] px-1.5 py-0.5 font-mono text-[10px] text-[#a8afbe]">{p.kind}</span>
                  {p.base_url && <span className="ml-2 font-mono text-[11px] text-[#7c8394]">{p.base_url}</span>}
                  {p.api_key_masked && (
                    <span className="ml-2 font-mono text-[11px] text-emerald-400">key: {p.api_key_masked}</span>
                  )}
                </div>
                <div className="flex items-center gap-1.5">
                  <button
                    onClick={() => {
                      if (editingProvId === p.id) {
                        setEditingProvId(null)
                      } else {
                        setEditingProvId(p.id)
                        setEditProvUrl(p.base_url || '')
                        setEditProvKey('')
                        setEditProvEnabled(p.enabled)
                      }
                    }}
                    className="inline-flex items-center gap-1 rounded bg-[#1d212c] px-2 py-1 text-[11px] text-[#c4c0b7] hover:bg-[#272c3a] hover:text-white"
                  >
                    <Pencil className="h-3 w-3" /> Edit
                  </button>
                  <button
                    onClick={() => handleTestProvider(p.id)}
                    className="inline-flex items-center gap-1 rounded bg-[#232732] px-2.5 py-1 text-[11px] text-[#e5c17d] hover:bg-[#2d3240]"
                  >
                    <RefreshCw className="h-3 w-3" /> Test &amp; Discover Models
                  </button>
                </div>
              </div>

              {editingProvId === p.id && (
                <div className="mt-2.5 flex flex-wrap items-center gap-2 border-t border-[#222630] pt-2.5">
                  <input
                    value={editProvUrl}
                    onChange={(e) => setEditProvUrl(e.target.value)}
                    placeholder="Base URL (optional for Anthropic/Gemini/OpenAI)"
                    className="flex-1 rounded border border-[#2b2f3b] bg-[#15171e] px-2.5 py-1 font-mono text-white"
                  />
                  <input
                    type="password"
                    value={editProvKey}
                    onChange={(e) => setEditProvKey(e.target.value)}
                    placeholder="New API key or env:VAR_NAME (blank keeps existing)"
                    className="w-72 rounded border border-[#2b2f3b] bg-[#15171e] px-2.5 py-1 font-mono text-white"
                  />
                  <label className="flex items-center gap-1.5 text-[11px]">
                    <input
                      type="checkbox"
                      checked={editProvEnabled}
                      onChange={(e) => setEditProvEnabled(e.target.checked)}
                      className="accent-[#c9a25e]"
                    />
                    Enabled
                  </label>
                  <button
                    onClick={async () => {
                      await api.upsertProvider({
                        id: p.id,
                        name: p.name,
                        kind: p.kind,
                        base_url: editProvUrl.trim() || null,
                        api_key_ref: editProvKey.trim() || null,
                        enabled: editProvEnabled,
                      })
                      setEditingProvId(null)
                      api.listProviders().then(setProviders).catch(() => {})
                    }}
                    className="rounded bg-[#c9a25e] px-3 py-1 text-[11px] font-semibold text-[#111215]"
                  >
                    Save
                  </button>
                </div>
              )}

              {discovered[p.id] && (
                <div className={`mt-2 text-[11px] ${discovered[p.id].ok ? 'text-emerald-300' : 'text-rose-400'}`}>
                  {discovered[p.id].message}
                  {discovered[p.id].models.length > 0 && (
                    <div className="mt-1 flex flex-wrap gap-1">
                      {discovered[p.id].models.slice(0, 12).map((m) => (
                        <span key={m} className="rounded bg-[#1a1e29] px-1.5 py-0.5 font-mono text-[10px] text-[#d6d2c9]">
                          {m}
                        </span>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          ))}
        </div>

        <div className="mt-3 flex flex-wrap gap-2">
          <input
            value={newProvId}
            onChange={(e) => setNewProvId(e.target.value)}
            placeholder="Custom OpenAI-compat ID (e.g. vllm)"
            className="w-52 rounded border border-[#2b2f3b] bg-[#101217] px-2.5 py-1.5 text-xs text-white"
          />
          <input
            value={newProvUrl}
            onChange={(e) => setNewProvUrl(e.target.value)}
            placeholder="Base URL (https://.../v1)"
            className="flex-1 rounded border border-[#2b2f3b] bg-[#101217] px-2.5 py-1.5 text-xs text-white"
          />
          <input
            value={newProvKey}
            onChange={(e) => setNewProvKey(e.target.value)}
            placeholder="API key or env:MY_KEY"
            className="w-44 rounded border border-[#2b2f3b] bg-[#101217] px-2.5 py-1.5 text-xs text-white"
          />
          <button
            onClick={async () => {
              if (!newProvId.trim() || !newProvUrl.trim()) return
              await api.upsertProvider({
                id: newProvId.trim(),
                name: newProvId.trim(),
                kind: 'openai_compat',
                base_url: newProvUrl.trim(),
                api_key_ref: newProvKey.trim() || null,
              })
              setNewProvId('')
              setNewProvUrl('')
              setNewProvKey('')
              api.listProviders().then(setProviders).catch(() => {})
            }}
            className="inline-flex items-center gap-1 rounded bg-[#232732] px-3 py-1.5 text-xs text-[#e5c17d]"
          >
            <Plus className="h-3.5 w-3.5" /> Add Endpoint
          </button>
        </div>
      </section>

      {/* Model Slot Fallback Chains */}
      <section className="rounded-xl border border-[#242833] bg-[#15171e] p-5">
        <h3 className="text-sm font-semibold text-[#f3efe6]">Model Slot Fallback Chains</h3>
        <p className="mt-0.5 text-xs text-[#8c93a3]">
          Order models from primary to fallback. Automatic failover runs on transport/429/5xx, schema exhaustion, and
          content refusals—re-packing context when falling back to smaller context windows.
        </p>

        <div className="mt-4 space-y-4">
          {SLOT_NAMES.map((slotName) => {
            const chain = slots[slotName] || []
            return (
              <div key={slotName} className="rounded-lg border border-[#252934] bg-[#101217] p-3">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs font-semibold uppercase text-[#c9a25e]">{slotName}</span>
                  <div className="flex gap-1.5">
                    <button
                      onClick={() => handleAddTarget(slotName)}
                      className="rounded bg-[#1f2330] px-2 py-1 text-[11px] text-[#d6d2c9] hover:bg-[#2a2f3e]"
                    >
                      + Add Fallback Target
                    </button>
                    <button
                      onClick={() => handleSaveSlot(slotName)}
                      className="rounded bg-[#c9a25e] px-2.5 py-1 text-[11px] font-semibold text-[#111215]"
                    >
                      Save Slot
                    </button>
                  </div>
                </div>
                <div className="mt-2 space-y-1.5">
                  {chain.map((t, idx) => (
                    <div key={idx} className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="w-5 font-mono text-[10px] text-[#7c8394]">#{idx + 1}</span>
                      <select
                        value={t.provider_id}
                        onChange={(e) => {
                          const next = [...chain]
                          next[idx] = { ...t, provider_id: e.target.value }
                          setSlots((p) => ({ ...p, [slotName]: next }))
                        }}
                        className="rounded border border-[#2b2f3b] bg-[#15171e] px-2 py-1 text-white"
                      >
                        {providers.map((p) => (
                          <option key={p.id} value={p.id}>
                            {p.name}
                          </option>
                        ))}
                      </select>
                      <input
                        value={t.model_id}
                        onChange={(e) => {
                          const next = [...chain]
                          next[idx] = { ...t, model_id: e.target.value }
                          setSlots((p) => ({ ...p, [slotName]: next }))
                        }}
                        placeholder="Model ID (e.g. anthropic/claude-sonnet-4 or qwen2.5:14b)"
                        className="flex-1 rounded border border-[#2b2f3b] bg-[#15171e] px-2.5 py-1 font-mono text-white"
                      />
                      <input
                        type="number"
                        value={t.context_window}
                        onChange={(e) => {
                          const next = [...chain]
                          next[idx] = { ...t, context_window: Number(e.target.value) }
                          setSlots((p) => ({ ...p, [slotName]: next }))
                        }}
                        className="w-24 rounded border border-[#2b2f3b] bg-[#15171e] px-2 py-1 font-mono text-white"
                        title="Context window tokens"
                      />
                      <button
                        aria-label={`Move ${slotName} target ${idx + 1} up`}
                        onClick={() => handleMoveTarget(slotName, idx, -1)}
                        className="rounded bg-[#1f2330] p-1 text-[#a8afbe] hover:text-white"
                      >
                        <ArrowUp className="h-3.5 w-3.5" />
                      </button>
                      <button
                        aria-label={`Move ${slotName} target ${idx + 1} down`}
                        onClick={() => handleMoveTarget(slotName, idx, 1)}
                        className="rounded bg-[#1f2330] p-1 text-[#a8afbe] hover:text-white"
                      >
                        <ArrowDown className="h-3.5 w-3.5" />
                      </button>
                      <button
                        onClick={() => {
                          const next = chain.filter((_, i) => i !== idx)
                          setSlots((p) => ({ ...p, [slotName]: next }))
                        }}
                        className="rounded bg-[#1f2330] p-1 text-rose-400 hover:bg-rose-500/20"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    </div>
                  ))}
                </div>
              </div>
            )
          })}
        </div>
      </section>

      {/* Optional Langfuse v3 Observability Config */}
      <section className="rounded-xl border border-[#242833] bg-[#15171e] p-5">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-sm font-semibold text-[#f3efe6]">Langfuse v3 Observability (Optional)</h3>
            <p className="text-xs text-[#8c93a3]">
              Point to Langfuse Cloud, an existing server, or local <code className="text-sky-300">docker compose --profile langfuse up</code>.
            </p>
          </div>
          <label className="flex items-center gap-2 text-xs">
            <input
              type="checkbox"
              checked={lfEnabled}
              onChange={(e) => setLfEnabled(e.target.checked)}
              className="accent-sky-400"
            />
            Enabled
          </label>
        </div>

        <div className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-3">
          <input
            value={lfBaseUrl}
            onChange={(e) => setLfBaseUrl(e.target.value)}
            placeholder="Base URL (http://localhost:3000)"
            className="rounded border border-[#2b2f3b] bg-[#101217] px-2.5 py-1.5 text-xs text-white"
          />
          <input
            value={lfPublicKey}
            onChange={(e) => setLfPublicKey(e.target.value)}
            placeholder="Public Key (pk-lf-...)"
            className="rounded border border-[#2b2f3b] bg-[#101217] px-2.5 py-1.5 text-xs text-white"
          />
          <input
            type="password"
            value={lfSecretKey}
            onChange={(e) => setLfSecretKey(e.target.value)}
            placeholder="Secret Key or env:LANGFUSE_SECRET_KEY"
            className="rounded border border-[#2b2f3b] bg-[#101217] px-2.5 py-1.5 text-xs text-white"
          />
        </div>
        <div className="mt-3 flex items-center gap-3">
          <button
            onClick={handleSaveLangfuse}
            className="rounded bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
          >
            Save &amp; Test Langfuse
          </button>
          {lfStatus && <span className="text-xs text-sky-300">{lfStatus}</span>}
        </div>
      </section>

      {/* Recent Runs & Telemetry */}
      <section className="rounded-xl border border-[#242833] bg-[#15171e] p-5">
        <h3 className="text-sm font-semibold text-[#f3efe6]">Recent Workflow Runs &amp; Traces</h3>
        <div className="mt-3 space-y-1.5 text-xs">
          {runs.length === 0 ? (
            <p className="text-[#737a8b]">No workflow runs recorded yet.</p>
          ) : (
            runs.slice(0, 15).map((r) => (
              <div key={r.run_id} className="flex items-center justify-between rounded bg-[#101217] px-3 py-2">
                <div>
                  <span className="font-mono text-[#c9a25e]">{r.graph_name}</span>{' '}
                  <span className="ml-2 text-[#8c93a3]">{r.run_id}</span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="rounded bg-[#222634] px-2 py-0.5 font-mono text-[10px] uppercase">{r.status}</span>
                  {r.langfuse_trace_url && (
                    <a
                      href={r.langfuse_trace_url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-sky-400 hover:underline"
                    >
                      Trace <ExternalLink className="h-3 w-3" />
                    </a>
                  )}
                </div>
              </div>
            ))
          )}
        </div>
      </section>
    </div>
  )
}
