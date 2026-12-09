import { useEffect, useState } from 'react'
import { Clock, Plus, ShieldOff, Trash2 } from 'lucide-react'
import { api } from '../api/client'
import { GraphVisualizer } from '../components/GraphVisualizer'
import type { EntityRecord, Scene, StateAssertion } from '../types'

const ENTITY_KINDS = ['Character', 'Location', 'Faction', 'Item', 'WorldRule', 'Event'] as const

export function StoryBiblePage({ projectId }: { projectId: string }) {
  const [scenes, setScenes] = useState<Scene[]>([])
  const [asOfSeq, setAsOfSeq] = useState<number | undefined>(undefined)
  const [nodes, setNodes] = useState<Array<{ id: string; label: string; kind: string; summary: string }>>([])
  const [edges, setEdges] = useState<Array<{ source: string; target: string; type: string; summary: string }>>([])
  const [assertions, setAssertions] = useState<StateAssertion[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [kindFilter, setKindFilter] = useState<string>('All')
  const [rejected, setRejected] = useState<Array<{ id: string; fact_summary: string; reason: string }>>([])
  const [overrides, setOverrides] = useState<Array<{ id: string; check_id: string; scope: string; reason: string }>>([])

  const [newKind, setNewKind] = useState<string>('Character')
  const [newName, setNewName] = useState('')
  const [newSummary, setNewSummary] = useState('')

  const maxSeq = scenes.length > 0 ? Math.max(...scenes.map((s) => s.global_seq)) : 0

  const loadGraph = (seq?: number) => {
    api
      .kbGraph(projectId, seq)
      .then((g) => {
        setNodes(g.nodes)
        setEdges(g.edges)
        setAssertions(g.assertions)
      })
      .catch(() => {})
  }

  useEffect(() => {
    api.listScenes(projectId).then(setScenes).catch(() => {})
    api.listRejectedFacts(projectId).then(setRejected).catch(() => {})
    api.listOverrides(projectId).then(setOverrides).catch(() => {})
    loadGraph(undefined)
  }, [projectId])

  useEffect(() => {
    loadGraph(asOfSeq)
  }, [asOfSeq])

  const handleAddEntity = async () => {
    if (!newName.trim()) return
    await api.createEntity(projectId, { kind: newKind, name: newName.trim(), summary: newSummary.trim() })
    setNewName('')
    setNewSummary('')
    loadGraph(asOfSeq)
  }

  const handleDeleteEntity = async (id: string) => {
    await api.deleteEntity(projectId, id)
    if (selectedId === id) setSelectedId(null)
    loadGraph(asOfSeq)
  }

  const filteredNodes = kindFilter === 'All' ? nodes : nodes.filter((n) => n.kind === kindFilter)
  const visibleIds = new Set(filteredNodes.map((n) => n.id))
  const filteredEdges = edges.filter((e) => visibleIds.has(e.source) && visibleIds.has(e.target))
  const selectedNode = filteredNodes.find((n) => n.id === selectedId) || nodes.find((n) => n.id === selectedId)
  const selectedAssertions = selectedId ? assertions.filter((a) => a.subject_id === selectedId) : assertions

  return (
    <div className="flex h-full flex-col gap-5 overflow-y-auto p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-[#f3efe6]">Story Bible &amp; Neo4j Graph Explorer</h2>
          <p className="text-xs text-[#8c93a3]">
            Inspect live entities, relationships, and point-in-time continuity state across scenes.
          </p>
        </div>

        {/* Temporal Time Slider */}
        <div className="flex items-center gap-3 rounded-lg border border-[#252934] bg-[#15171e] px-3 py-2 text-xs">
          <Clock className="h-3.5 w-3.5 text-[#c9a25e]" />
          <span className="text-[#a8afbe]">
            Time Slice: <strong className="text-[#f3efe6]">{asOfSeq === undefined ? 'Latest' : `Scene #${asOfSeq}`}</strong>
          </span>
          {maxSeq > 0 && (
            <input
              type="range"
              aria-label="Time slider as of scene"
              min={1}
              max={maxSeq}
              value={asOfSeq ?? maxSeq}
              onChange={(e) => setAsOfSeq(Number(e.target.value))}
              className="w-32 accent-[#c9a25e]"
            />
          )}
          {asOfSeq !== undefined && (
            <button onClick={() => setAsOfSeq(undefined)} className="text-[11px] text-[#c9a25e] hover:underline">
              Reset
            </button>
          )}
        </div>
      </div>

      {/* Add Entity Row */}
      <div className="flex flex-wrap gap-2 rounded-xl border border-[#242833] bg-[#15171e] p-3">
        <select
          value={newKind}
          onChange={(e) => setNewKind(e.target.value)}
          className="rounded-lg border border-[#2b2f3b] bg-[#101217] px-2.5 py-1.5 text-xs text-white"
        >
          {ENTITY_KINDS.map((k) => (
            <option key={k} value={k}>
              {k}
            </option>
          ))}
        </select>
        <input
          value={newName}
          onChange={(e) => setNewName(e.target.value)}
          placeholder="Entity name..."
          className="w-48 rounded-lg border border-[#2b2f3b] bg-[#101217] px-3 py-1.5 text-xs text-white"
        />
        <input
          value={newSummary}
          onChange={(e) => setNewSummary(e.target.value)}
          placeholder="Concise canon summary..."
          className="flex-1 rounded-lg border border-[#2b2f3b] bg-[#101217] px-3 py-1.5 text-xs text-white"
        />
        <button
          onClick={handleAddEntity}
          className="inline-flex items-center gap-1 rounded-lg bg-[#c9a25e] px-3 py-1.5 text-xs font-semibold text-[#111215]"
        >
          <Plus className="h-3.5 w-3.5" /> Add Entity
        </button>
      </div>

      {/* Kind Filter Chips */}
      <div className="flex flex-wrap items-center gap-1.5">
        {(['All', ...ENTITY_KINDS] as const).map((k) => (
          <button
            key={k}
            onClick={() => setKindFilter(k)}
            className={`rounded-md px-2.5 py-1 text-xs transition ${
              kindFilter === k ? 'bg-[#c9a25e] font-semibold text-[#111215]' : 'bg-[#1a1d26] text-[#a8afbe] hover:text-white'
            }`}
          >
            {k} ({k === 'All' ? nodes.length : nodes.filter((n) => n.kind === k).length})
          </button>
        ))}
      </div>

      {/* Interactive Graph + Detail Pane */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[1fr_340px]">
        <GraphVisualizer
          nodes={filteredNodes}
          edges={filteredEdges}
          selectedId={selectedId}
          onSelect={setSelectedId}
        />

        <div className="flex flex-col gap-3 rounded-xl border border-[#242833] bg-[#15171e] p-4">
          {selectedNode ? (
            <>
              <div className="flex items-start justify-between">
                <div>
                  <span className="rounded bg-[#c9a25e]/15 px-1.5 py-0.5 font-mono text-[10px] text-[#e5c17d]">
                    {selectedNode.kind}
                  </span>
                  <h3 className="mt-1 text-sm font-semibold text-[#f3efe6]">{selectedNode.label}</h3>
                </div>
                <button
                  onClick={() => handleDeleteEntity(selectedNode.id)}
                  className="rounded p-1 text-[#8c93a3] hover:bg-rose-500/20 hover:text-rose-300"
                  title="Delete entity"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              </div>
              <p className="text-xs text-[#c7c2b8]">{selectedNode.summary || 'No summary.'}</p>
            </>
          ) : (
            <div className="text-xs text-[#8c93a3]">Click any node in the graph to inspect its point-in-time state.</div>
          )}

          <div className="border-t border-[#242833] pt-3">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[#8c93a3]">
              Active State Assertions ({selectedAssertions.length})
            </div>
            <div className="mt-2 max-h-56 space-y-1.5 overflow-y-auto">
              {selectedAssertions.map((a) => (
                <div key={a.id} className="rounded border border-[#232732] bg-[#101217] p-2 text-xs">
                  <span className="font-medium text-[#f3efe6]">{a.subject_name || a.subject_id}</span>{' '}
                  <span className="font-mono text-[10px] text-[#c9a25e]">[{a.predicate}]</span> {a.value}
                  <div className="mt-0.5 font-mono text-[10px] text-[#6d7485]">
                    seq {a.from_scene_seq} → {a.to_scene_seq ?? 'present'}
                  </div>
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Rejected Facts & Deliberate Overrides */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-[#242833] bg-[#15171e] p-4">
          <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#8c93a3]">
            <ShieldOff className="h-3.5 w-3.5 text-rose-400" /> Rejected Facts Memory ({rejected.length})
          </h3>
          <div className="mt-2 space-y-1.5 text-xs">
            {rejected.length === 0 ? (
              <p className="text-[#737a8b]">No rejected facts recorded.</p>
            ) : (
              rejected.map((r) => (
                <div key={r.id} className="rounded bg-[#101217] px-2.5 py-1.5 text-[#c7c2b8]">
                  {r.fact_summary}
                </div>
              ))
            )}
          </div>
        </div>

        <div className="rounded-xl border border-[#242833] bg-[#15171e] p-4">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#8c93a3]">
            Deliberate Craft Overrides ({overrides.length})
          </h3>
          <div className="mt-2 space-y-1.5 text-xs">
            {overrides.length === 0 ? (
              <p className="text-[#737a8b]">No deliberate Craft Check overrides configured.</p>
            ) : (
              overrides.map((o) => (
                <div key={o.id} className="flex items-center justify-between rounded bg-[#101217] px-2.5 py-1.5">
                  <div>
                    <span className="font-mono text-[#c9a25e]">{o.check_id}</span> — {o.reason}
                  </div>
                  <button
                    onClick={async () => {
                      await api.deleteOverride(projectId, o.id)
                      api.listOverrides(projectId).then(setOverrides).catch(() => {})
                    }}
                    className="text-[11px] text-rose-400 hover:underline"
                  >
                    Remove
                  </button>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
