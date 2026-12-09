import { useEffect, useMemo, useState } from 'react'
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  FilePlus2,
  Flame,
  Loader2,
  Play,
  RefreshCw,
  Save,
  ShieldCheck,
  Sparkles,
  Square,
  User,
  Wand2,
} from 'lucide-react'
import { api } from '../api/client'
import {
  EditLearningModal,
  type ProposedRuleItem,
  type StandoutExcerpt,
} from '../components/EditLearningModal'
import { KBApprovalModal, type CandidateFactItem, type RetractionItem } from '../components/KBApprovalModal'
import { useRunStream } from '../hooks/useRunStream'
import type { Chapter, EntityRecord, PromiseRecord, Scene, StateAssertion, StoryNextReport, VoiceProfile } from '../types'

interface WritingStudioProps {
  projectId: string
  onNavigateLab: (lab: string) => void
}

export function WritingStudio({ projectId, onNavigateLab }: WritingStudioProps) {
  const [chapters, setChapters] = useState<Chapter[]>([])
  const [scenes, setScenes] = useState<Scene[]>([])
  const [entities, setEntities] = useState<EntityRecord[]>([])
  const [promises, setPromises] = useState<PromiseRecord[]>([])
  const [voice, setVoice] = useState<VoiceProfile | null>(null)
  const [assertions, setAssertions] = useState<StateAssertion[]>([])
  const [storyNext, setStoryNext] = useState<StoryNextReport | null>(null)

  const [activeSceneId, setActiveSceneId] = useState<string | null>(null)
  const [roughDraft, setRoughDraft] = useState('')
  const [prose, setProse] = useState('')
  const [revisionNotes, setRevisionNotes] = useState('')
  const [saving, setSaving] = useState(false)
  const [statusMsg, setStatusMsg] = useState<string | null>(null)

  const [newChTitle, setNewChTitle] = useState('')
  const [newScTitle, setNewScTitle] = useState('')
  const [activeRunId, setActiveRunId] = useState<string | null>(null)
  const [showCritiqueDrawer, setShowCritiqueDrawer] = useState(false)
  const [overriddenChecks, setOverriddenChecks] = useState<Record<string, boolean>>({})

  const { run, activeNode, fallbacks, streamedText, refreshRun } = useRunStream(activeRunId)

  const activeScene = useMemo(
    () => scenes.find((s) => s.id === activeSceneId) ?? null,
    [scenes, activeSceneId],
  )

  const reloadAll = async () => {
    const [chs, scs, ents, prs, vp, nxt] = await Promise.all([
      api.listChapters(projectId),
      api.listScenes(projectId),
      api.listEntities(projectId),
      api.listPromises(projectId),
      api.getVoice(projectId),
      api.storyNext(projectId),
    ])
    setChapters(chs)
    setScenes(scs)
    setEntities(ents)
    setPromises(prs)
    setVoice(vp)
    setStoryNext(nxt)
    if (!activeSceneId && scs.length > 0) {
      setActiveSceneId(scs[0].id)
    }
  }

  useEffect(() => {
    setActiveSceneId(null)
    setActiveRunId(null)
    reloadAll().catch(() => {})
  }, [projectId])

  useEffect(() => {
    if (!activeScene) return
    setRoughDraft(activeScene.rough_draft || '')
    setProse(activeScene.prose || '')
    api.kbContinuity(projectId, Math.max(0, activeScene.global_seq - 1)).then(setAssertions).catch(() => {})
  }, [activeScene?.id])

  // Live token streaming into the serif editor while drafting/revising
  useEffect(() => {
    if (streamedText && (activeNode === 'draft_scene' || activeNode === 'auto_revise')) {
      setProse(streamedText)
    }
  }, [streamedText, activeNode])

  // Sync drafted prose into editor when human_review interrupt arrives
  useEffect(() => {
    if (run?.status === 'interrupted' && run.interrupt?.gate === 'human_review') {
      const drafted = String(run.interrupt.draft_text || '')
      if (drafted) setProse(drafted)
    }
    if (run?.status === 'completed') {
      reloadAll().catch(() => {})
      setStatusMsg(
        run.graph_name === 'edit_learning'
          ? 'Style lessons saved to Voice Profile.'
          : 'Scene committed to Neo4j & Markdown.',
      )
    }
  }, [run?.status, run?.interrupt?.gate])

  const handleCreateChapter = async () => {
    if (!newChTitle.trim()) return
    const nextNum = chapters.length > 0 ? Math.max(...chapters.map((c) => c.number)) + 1 : 1
    await api.createChapter(projectId, nextNum, newChTitle.trim())
    setNewChTitle('')
    await reloadAll()
  }

  const handleCreateScene = async (chapterNumber: number) => {
    const title = newScTitle.trim() || `Scene ${scenes.filter((s) => s.chapter_number === chapterNumber).length + 1}`
    const chScenes = scenes.filter((s) => s.chapter_number === chapterNumber)
    const nextNum = chScenes.length > 0 ? Math.max(...chScenes.map((s) => s.scene_number)) + 1 : 1
    const created = await api.createScene(projectId, {
      chapter_number: chapterNumber,
      scene_number: nextNum,
      title,
    })
    setNewScTitle('')
    await reloadAll()
    setActiveSceneId(created.id)
  }

  const handleSaveProse = async () => {
    if (!activeScene) return
    setSaving(true)
    try {
      await api.updateScene(projectId, activeScene.id, { rough_draft: roughDraft, prose })
      setStatusMsg('Saved to disk & Neo4j.')
      await reloadAll()
    } finally {
      setSaving(false)
    }
  }

  const startScenePipeline = async (mode: 'full' | 'quick') => {
    if (!activeScene) return
    setStatusMsg(null)
    await api.updateScene(projectId, activeScene.id, { rough_draft: roughDraft, prose })
    const started = await api.startRun(projectId, 'scene_pipeline', {
      scene_id: activeScene.id,
      chapter_number: activeScene.chapter_number,
      scene_number: activeScene.scene_number,
      global_seq: activeScene.global_seq,
      scene_title: activeScene.title,
      pov_character_id: activeScene.pov_character_id,
      rough_draft: roughDraft,
      draft_text: prose,
      mode,
    })
    setActiveRunId(started.run_id)
  }

  const handleResumeHumanReview = async (decision: 'accept' | 'revise' | 'redraft') => {
    if (!activeRunId) return
    await api.resumeRun(activeRunId, {
      decision,
      edited_text: prose,
      revision_notes: revisionNotes || undefined,
    })
    setRevisionNotes('')
    await refreshRun()
  }

  const handleAssembleChapter = async () => {
    if (!activeScene) return
    const started = await api.startRun(projectId, 'chapter_review', {
      chapter_number: activeScene.chapter_number,
    })
    setActiveRunId(started.run_id)
  }

  const handleLearnEdits = async () => {
    if (!activeScene) return
    const started = await api.startRun(projectId, 'edit_learning', {
      scene_id: activeScene.id,
      edited_text: prose,
    })
    setActiveRunId(started.run_id)
  }

  const handleCancelRun = async () => {
    if (!activeRunId) return
    await api.cancelRun(activeRunId)
    await refreshRun()
  }

  const handleStartAdopt = async () => {
    setStatusMsg(null)
    const started = await api.startRun(projectId, 'adopt_sync', { mode: 'adopt' })
    setActiveRunId(started.run_id)
  }

  const handleApproveAdopt = async (approved: boolean) => {
    if (!activeRunId) return
    await api.resumeRun(activeRunId, { approved })
    await refreshRun()
  }

  const reviewGate =
    run?.status === 'interrupted' && run.interrupt?.gate === 'human_review' ? run.interrupt : null
  const kbGate =
    run?.status === 'interrupted' && run.interrupt?.gate === 'kb_approval' ? run.interrupt : null
  const adoptGate =
    run?.status === 'interrupted' && run.interrupt?.gate === 'adopt_sync_approval' ? run.interrupt : null
  const editLearningGate =
    run?.status === 'interrupted' && run.interrupt?.gate === 'edit_learning_approval' ? run.interrupt : null

  const characters = useMemo(() => entities.filter((e) => e.kind === 'Character'), [entities])

  const handleMarkOverride = async (checkId: string) => {
    if (!activeScene) return
    await api.createOverride(projectId, {
      check_id: checkId,
      scope: 'scene',
      target_id: activeScene.id,
      reason: 'Marked deliberate during scene review',
    })
    setOverriddenChecks((prev) => ({ ...prev, [checkId]: true }))
  }

  return (
    <div className="grid h-full grid-cols-[260px_1fr_290px] divide-x divide-[#222630] overflow-hidden">
      {/* LEFT RAIL: story-next & Chapter/Scene tree */}
      <aside className="flex flex-col overflow-hidden bg-[#13151a]">
        {storyNext?.recommended && (
          <div className="border-b border-[#222630] p-3">
            <div className="rounded-lg border border-[#c9a25e]/30 bg-[#c9a25e]/5 p-2.5">
              <div className="flex items-center gap-1.5 text-[10px] font-semibold uppercase tracking-wider text-[#e5c17d]">
                <Sparkles className="h-3 w-3" /> Story Next
              </div>
              <div className="mt-1 text-xs font-medium text-[#f3efe6]">{storyNext.recommended.title}</div>
              <p className="mt-0.5 text-[11px] text-[#9ca3af]">{storyNext.recommended.reason}</p>
              {storyNext.recommended.workflow.startsWith('interactive_lab:') && (
                <button
                  onClick={() => onNavigateLab(storyNext.recommended!.workflow.split(':')[1])}
                  className="mt-2 text-[11px] font-medium text-[#e5c17d] hover:underline"
                >
                  Open Lab →
                </button>
              )}
            </div>
          </div>
        )}

        <div className="flex-1 space-y-3 overflow-y-auto p-3">
          <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wider text-[#8c93a3]">
            <span>Manuscript</span>
            <span>{scenes.filter((s) => s.status === 'accepted').length}/{scenes.length} accepted</span>
          </div>

          {chapters.map((ch) => {
            const chScenes = scenes.filter((s) => s.chapter_number === ch.number)
            return (
              <div key={ch.id} className="space-y-1">
                <div className="flex items-center justify-between px-1 py-0.5 text-xs font-semibold text-[#dfd9cc]">
                  <span className="truncate">
                    Ch {ch.number} · {ch.title}
                  </span>
                  {ch.needs_continuity_check && (
                    <span title="Needs continuity check">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-400" />
                    </span>
                  )}
                </div>
                <div className="space-y-0.5 pl-2">
                  {chScenes.map((sc) => {
                    const selected = sc.id === activeSceneId
                    return (
                      <button
                        key={sc.id}
                        onClick={() => setActiveSceneId(sc.id)}
                        className={`flex w-full items-center justify-between rounded-md px-2 py-1.5 text-left text-xs transition ${
                          selected
                            ? 'bg-[#c9a25e]/15 text-[#f7f2e7] ring-1 ring-[#c9a25e]/40'
                            : 'text-[#a8afbe] hover:bg-[#1c1f28] hover:text-white'
                        }`}
                      >
                        <span className="truncate">
                          {sc.scene_number}. {sc.title}
                        </span>
                        <span className="ml-1 flex shrink-0 items-center gap-1">
                          {sc.needs_continuity_check && <AlertTriangle className="h-3 w-3 text-amber-400" />}
                          {sc.status === 'accepted' && <CheckCircle2 className="h-3 w-3 text-emerald-400" />}
                        </span>
                      </button>
                    )
                  })}
                  <button
                    onClick={() => handleCreateScene(ch.number)}
                    className="flex w-full items-center gap-1 rounded px-2 py-1 text-[11px] text-[#7c8394] hover:bg-[#1c1f28] hover:text-[#c9a25e]"
                  >
                    <FilePlus2 className="h-3 w-3" /> Add scene
                  </button>
                </div>
              </div>
            )
          })}
        </div>

        <div className="border-t border-[#222630] p-3">
          <div className="flex gap-1.5">
            <input
              value={newChTitle}
              onChange={(e) => setNewChTitle(e.target.value)}
              placeholder="New chapter title..."
              className="w-full rounded-md border border-[#2a2e3a] bg-[#101217] px-2.5 py-1.5 text-xs text-white placeholder:text-[#666d7d] focus:border-[#c9a25e] focus:outline-none"
            />
            <button
              onClick={handleCreateChapter}
              className="shrink-0 rounded-md bg-[#232732] px-2.5 py-1.5 text-xs font-medium text-[#e5c17d] hover:bg-[#2c3140]"
            >
              + Ch
            </button>
          </div>
        </div>
      </aside>

      {/* CENTER: Editor, Pipeline Controls, Critique Drawer */}
      <main className="flex flex-col overflow-hidden bg-[#111215]">
        {!activeScene ? (
          <div className="flex flex-1 flex-col items-center justify-center p-8 text-center">
            <BookOpen className="h-10 w-10 text-[#c9a25e]/60" />
            <h2 className="mt-3 text-base font-semibold text-[#eceae4]">Select, create, or adopt a Story</h2>
            <p className="mt-1 max-w-md text-xs text-[#8d94a5]">
              Add a chapter on the left, or import an existing Markdown / <code className="text-[#c9a25e]">fiction-craft-skills</code>{' '}
              folder directly into this project&apos;s DozerDB / Neo4j knowledge base.
            </p>
            <div className="mt-5 flex flex-col items-center gap-3">
              <button
                onClick={handleStartAdopt}
                disabled={run?.status === 'running'}
                className="inline-flex items-center gap-2 rounded-lg bg-[#c9a25e] px-4 py-2 text-xs font-semibold text-[#111215] hover:bg-[#d8b473] disabled:opacity-50"
              >
                {run?.status === 'running' ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Sparkles className="h-3.5 w-3.5" />
                )}
                {run?.status === 'running'
                  ? `Indexing story into Neo4j (${activeNode || 'running'})...`
                  : 'Import & Index Existing Story into Neo4j'}
              </button>

              {adoptGate && (
                <div className="mt-2 w-full max-w-xl rounded-xl border border-[#c9a25e]/40 bg-[#171921] p-4 text-left shadow-xl">
                  <div className="text-xs font-semibold uppercase tracking-wider text-[#e5c17d]">
                    Adopt Preview — Approve Story Bible &amp; Chapters
                  </div>
                  <p className="mt-1 text-xs text-[#b8becb]">
                    Scanned {((adoptGate.scanned_files as string[]) || []).length} files · Found{' '}
                    {((adoptGate.proposed_entities as unknown[]) || []).length} Story Bible entities &amp;{' '}
                    {((adoptGate.proposed_scenes as unknown[]) || []).length} draft chapters.
                  </p>
                  <div className="mt-2 flex max-h-36 flex-wrap gap-1.5 overflow-y-auto">
                    {((adoptGate.proposed_entities as Array<{ name: string; kind: string }>) || []).map((e) => (
                      <span
                        key={e.name}
                        className="rounded-full border border-[#2d3240] bg-[#101217] px-2.5 py-0.5 text-[11px] text-[#eceae4]"
                      >
                        <span className="font-mono text-[10px] text-[#c9a25e]">{e.kind}</span> {e.name}
                      </span>
                    ))}
                  </div>
                  <div className="mt-4 flex justify-end gap-2">
                    <button
                      onClick={() => handleApproveAdopt(false)}
                      className="rounded-md bg-[#262a34] px-3 py-1.5 text-xs text-white"
                    >
                      Decline
                    </button>
                    <button
                      onClick={() => handleApproveAdopt(true)}
                      className="rounded-md bg-emerald-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-emerald-500"
                    >
                      Approve &amp; Commit to Neo4j
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        ) : (
          <>
            {/* Top Action Bar */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#222630] bg-[#14161c] px-5 py-3">
              <div>
                <div className="flex items-center gap-2">
                  <h2 className="text-sm font-semibold text-[#f3efe6]">
                    Ch {activeScene.chapter_number} · Scene {activeScene.scene_number}: {activeScene.title}
                  </h2>
                  <span className="rounded bg-[#232732] px-1.5 py-0.5 font-mono text-[10px] uppercase text-[#a8afbe]">
                    {activeScene.status}
                  </span>
                  {activeScene.needs_continuity_check && (
                    <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-300">
                      Continuity Check Needed
                    </span>
                  )}
                  <label className="inline-flex items-center gap-1 rounded border border-[#2a2e3a] bg-[#101217] px-2 py-0.5 text-[11px] text-[#b8becb]">
                    <User className="h-3 w-3 text-[#c9a25e]" />
                    <select
                      aria-label="POV character"
                      value={activeScene.pov_character_id || ''}
                      onChange={async (e) => {
                        const val = e.target.value || null
                        await api.updateScene(projectId, activeScene.id, { pov_character_id: val })
                        await reloadAll()
                      }}
                      className="bg-transparent text-[11px] text-[#eceae4] focus:outline-none"
                    >
                      <option value="" className="bg-[#16181e]">
                        POV: Unset
                      </option>
                      {characters.map((c) => (
                        <option key={c.id} value={c.id} className="bg-[#16181e]">
                          POV: {c.name}
                        </option>
                      ))}
                    </select>
                  </label>
                </div>
                {statusMsg && <p className="mt-0.5 text-[11px] text-emerald-400">{statusMsg}</p>}
              </div>

              <div className="flex flex-wrap items-center gap-1.5">
                <button
                  onClick={() => startScenePipeline('full')}
                  disabled={run?.status === 'running'}
                  className="inline-flex items-center gap-1.5 rounded-md bg-[#c9a25e] px-3 py-1.5 text-xs font-semibold text-[#111215] hover:bg-[#d8b473] disabled:opacity-50"
                >
                  {run?.status === 'running' ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
                  Run Scene Pipeline
                </button>
                <button
                  onClick={() => startScenePipeline('quick')}
                  disabled={run?.status === 'running'}
                  className="inline-flex items-center gap-1 rounded-md border border-[#2d313d] bg-[#1a1d26] px-2.5 py-1.5 text-xs text-[#dcd7cb] hover:bg-[#232732] disabled:opacity-50"
                >
                  <Wand2 className="h-3.5 w-3.5 text-[#c9a25e]" /> Quick Draft
                </button>
                <button
                  onClick={handleSaveProse}
                  disabled={saving}
                  className="inline-flex items-center gap-1 rounded-md border border-[#2d313d] bg-[#1a1d26] px-2.5 py-1.5 text-xs text-[#dcd7cb] hover:bg-[#232732]"
                >
                  <Save className="h-3.5 w-3.5" /> Save
                </button>
                <button
                  onClick={handleAssembleChapter}
                  className="inline-flex items-center gap-1 rounded-md border border-[#2d313d] bg-[#1a1d26] px-2.5 py-1.5 text-xs text-[#dcd7cb] hover:bg-[#232732]"
                >
                  <RefreshCw className="h-3.5 w-3.5" /> Assemble Ch
                </button>
                <button
                  onClick={handleLearnEdits}
                  className="inline-flex items-center gap-1 rounded-md border border-[#2d313d] bg-[#1a1d26] px-2.5 py-1.5 text-xs text-sky-300 hover:bg-[#232732]"
                >
                  <Sparkles className="h-3.5 w-3.5" /> Learn Edits
                </button>
                {run?.status === 'running' && (
                  <button
                    onClick={handleCancelRun}
                    className="inline-flex items-center gap-1 rounded-md bg-rose-600/20 px-2.5 py-1.5 text-xs text-rose-300 hover:bg-rose-600/30"
                  >
                    <Square className="h-3 w-3" /> Cancel
                  </button>
                )}
              </div>
            </div>

            {/* Live LangGraph Progress & Fallback Strip */}
            {(activeNode || fallbacks.length > 0 || run?.status === 'error') && (
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#222630] bg-[#161922] px-5 py-2 text-xs">
                <div className="flex items-center gap-2">
                  {activeNode && (
                    <span className="inline-flex items-center gap-1.5 font-mono text-[#e5c17d]">
                      <Loader2 className="h-3 w-3 animate-spin" /> node: {activeNode}
                    </span>
                  )}
                  {run?.status === 'error' && (
                    <span className="text-rose-400">Error: {run.error_message}</span>
                  )}
                </div>
                {fallbacks.length > 0 && (
                  <div className="flex items-center gap-1.5 text-amber-300">
                    <Flame className="h-3.5 w-3.5" />
                    Fallback: {fallbacks[fallbacks.length - 1].failed_model} →{' '}
                    {fallbacks[fallbacks.length - 1].replacement_model} (
                    {fallbacks[fallbacks.length - 1].failure_kind})
                  </div>
                )}
              </div>
            )}

            {/* Human Review Gate Banner + Expandable Critique & Habit Counter Drawer */}
            {reviewGate && (
              <div className="border-b border-[#c9a25e]/40 bg-[#1a1814] px-5 py-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="flex items-center gap-2 text-xs font-semibold text-[#e5c17d]">
                      <span>Human Review Gate — Edit prose below, request revision, or Accept to extract Canon</span>
                      <button
                        onClick={() => setShowCritiqueDrawer((v) => !v)}
                        className="inline-flex items-center gap-1 rounded bg-[#2a261d] px-2 py-0.5 text-[11px] font-medium text-[#f0d295] hover:bg-[#3a3324]"
                      >
                        {showCritiqueDrawer ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                        Critique &amp; Habits ({((reviewGate.critique_findings as unknown[]) || []).length})
                      </button>
                    </div>
                    <div className="mt-0.5 text-[11px] text-[#b4afa2]">
                      Habit density:{' '}
                      <span className="font-mono text-[#e5c17d]">
                        {String(
                          ((reviewGate.deterministic_report as Record<string, unknown>) || {}).density_per_1k ?? 0,
                        )}
                        /1k
                      </span>{' '}
                      · Alive elements preserved:{' '}
                      {((reviewGate.alive_elements as string[]) || []).slice(0, 3).join(' · ') || 'none listed'}
                    </div>
                  </div>
                  <div className="flex items-center gap-1.5">
                    <input
                      value={revisionNotes}
                      onChange={(e) => setRevisionNotes(e.target.value)}
                      placeholder="Revision notes (e.g. sharper dialogue)..."
                      className="w-60 rounded border border-[#3a3324] bg-[#111215] px-2.5 py-1 text-xs text-white"
                    />
                    <button
                      onClick={() => handleResumeHumanReview('revise')}
                      className="rounded bg-[#262a34] px-2.5 py-1 text-xs text-white hover:bg-[#333947]"
                    >
                      Revise
                    </button>
                    <button
                      onClick={() => handleResumeHumanReview('redraft')}
                      className="rounded bg-[#262a34] px-2.5 py-1 text-xs text-white hover:bg-[#333947]"
                    >
                      Redraft
                    </button>
                    <button
                      onClick={() => handleResumeHumanReview('accept')}
                      className="rounded bg-emerald-600 px-3 py-1 text-xs font-semibold text-white hover:bg-emerald-500"
                    >
                      Accept Scene
                    </button>
                  </div>
                </div>

                {showCritiqueDrawer && (
                  <div className="mt-3 max-h-60 space-y-2.5 overflow-y-auto rounded-lg border border-[#332e22] bg-[#13141a] p-3 text-xs">
                    {Boolean((reviewGate.deterministic_report as Record<string, unknown>)?.habit_counts) && (
                      <div className="flex flex-wrap gap-1.5 border-b border-[#252934] pb-2">
                        {Object.entries(
                          ((reviewGate.deterministic_report as Record<string, unknown>).habit_counts as Record<
                            string,
                            number
                          >) || {},
                        ).map(([cat, count]) => (
                          <span
                            key={cat}
                            className="rounded bg-[#1e222d] px-2 py-0.5 font-mono text-[10px] text-[#c7c2b8]"
                          >
                            {cat}: <strong className="text-[#e5c17d]">{count}</strong>
                          </span>
                        ))}
                      </div>
                    )}

                    {(
                      (reviewGate.critique_findings as Array<{
                        id?: string
                        check_id?: string | null
                        category?: string
                        severity?: string
                        line_number?: number | null
                        message: string
                        suggestion?: string
                      }>) || []
                    ).map((f, idx) => (
                      <div
                        key={f.id || idx}
                        className="flex items-start justify-between gap-3 rounded border border-[#242833] bg-[#171922] p-2.5"
                      >
                        <div>
                          <div className="flex items-center gap-1.5">
                            <span
                              className={`rounded px-1.5 py-0.5 font-mono text-[10px] uppercase ${
                                f.severity === 'critical' || f.severity === 'major'
                                  ? 'bg-amber-500/20 text-amber-300'
                                  : 'bg-slate-700/60 text-slate-200'
                              }`}
                            >
                              {f.severity || 'note'}
                            </span>
                            {f.check_id && <span className="font-mono text-[10px] text-[#c9a25e]">{f.check_id}</span>}
                            {f.line_number && (
                              <span className="font-mono text-[10px] text-[#7c8394]">L{f.line_number}</span>
                            )}
                          </div>
                          <p className="mt-1 text-[#eceae4]">{f.message}</p>
                          {f.suggestion && <p className="mt-0.5 text-[11px] text-[#9ca3af]">{f.suggestion}</p>}
                        </div>
                        {f.check_id && (
                          <button
                            onClick={() => handleMarkOverride(f.check_id!)}
                            disabled={Boolean(overriddenChecks[f.check_id])}
                            className="inline-flex shrink-0 items-center gap-1 rounded bg-[#232732] px-2 py-1 text-[10px] text-[#c9a25e] hover:bg-[#2d3240] disabled:opacity-50"
                          >
                            <ShieldCheck className="h-3 w-3" />
                            {overriddenChecks[f.check_id] ? 'Overridden' : 'Deliberate Override'}
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* Rough Draft + Full Scene Editor */}
            <div className="flex flex-1 flex-col gap-3 overflow-y-auto px-6 py-4">
              <div>
                <label className="text-[11px] font-semibold uppercase tracking-wider text-[#8c93a3]">
                  Rough Idea Draft / Scene Beats
                </label>
                <textarea
                  value={roughDraft}
                  onChange={(e) => setRoughDraft(e.target.value)}
                  rows={4}
                  placeholder="Write your rough scene idea, beats, turns, and character goals here..."
                  className="mt-1.5 w-full rounded-lg border border-[#252934] bg-[#15171e] p-3 text-sm text-[#e8e4dc] placeholder:text-[#5d6474] focus:border-[#c9a25e] focus:outline-none"
                />
              </div>

              <div className="flex flex-1 flex-col">
                <div className="flex items-center justify-between">
                  <label className="text-[11px] font-semibold uppercase tracking-wider text-[#8c93a3]">
                    Scene Prose
                  </label>
                  <span className="font-mono text-[11px] text-[#7c8394]">
                    {prose.trim() ? prose.trim().split(/\s+/).length : 0} words
                  </span>
                </div>
                <textarea
                  value={prose}
                  onChange={(e) => setProse(e.target.value)}
                  placeholder="Drafted scene prose appears here. Edit freely before accepting..."
                  className="font-prose mt-1.5 min-h-[340px] flex-1 w-full rounded-lg border border-[#252934] bg-[#14161b] p-5 text-[16px] leading-relaxed text-[#f2eee6] placeholder:text-[#555c6c] focus:border-[#c9a25e] focus:outline-none"
                />
              </div>
            </div>
          </>
        )}
      </main>

      {/* RIGHT RAIL: Contextual Neo4j Story Bible & Continuity Inspector */}
      <aside className="flex flex-col gap-4 overflow-y-auto bg-[#13151a] p-4">
        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#c9a25e]">
            Continuity State (As Of Prior Scene)
          </h3>
          <div className="mt-2 space-y-1.5">
            {assertions.length === 0 ? (
              <p className="text-xs text-[#737a8b]">No temporal state assertions committed yet.</p>
            ) : (
              assertions.slice(0, 12).map((a) => (
                <div key={a.id} className="rounded border border-[#232732] bg-[#171a21] px-2.5 py-1.5 text-xs">
                  <span className="font-medium text-[#eceae4]">{a.subject_name || a.subject_id}</span>{' '}
                  <span className="font-mono text-[10px] text-[#c9a25e]">[{a.predicate}]</span>{' '}
                  <span className="text-[#b8becb]">{a.value}</span>
                </div>
              ))
            )}
          </div>
        </div>

        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#8c93a3]">
            Open Promises ({promises.filter((p) => p.status === 'planted' || p.status === 'advancing').length})
          </h3>
          <div className="mt-2 space-y-1.5">
            {promises
              .filter((p) => p.status === 'planted' || p.status === 'advancing')
              .slice(0, 6)
              .map((p) => (
                <div key={p.code} className="rounded border border-[#232732] bg-[#171a21] px-2.5 py-1.5 text-xs">
                  <span className="font-mono text-[10px] text-sky-400">{p.code}</span>{' '}
                  <span className="text-[#d6d2c9]">{p.description}</span>
                </div>
              ))}
          </div>
        </div>

        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#8c93a3]">
            Voice Profile
          </h3>
          {voice && (
            <div className="mt-2 rounded border border-[#232732] bg-[#171a21] p-2.5 text-xs text-[#c4c0b7]">
              <div>
                <span className="text-[#7c8394]">POV:</span> {voice.pov} ({voice.tense})
              </div>
              {voice.tone && (
                <div className="mt-0.5">
                  <span className="text-[#7c8394]">Tone:</span> {voice.tone}
                </div>
              )}
              <div className="mt-1 text-[11px] text-[#8c93a3]">
                {voice.rules.filter((r) => r.status === 'confirmed').length} confirmed rules ·{' '}
                {voice.samples.length} style exemplars
              </div>
            </div>
          )}
        </div>

        <div>
          <h3 className="text-[11px] font-semibold uppercase tracking-wider text-[#8c93a3]">
            Story Bible Entities ({entities.length})
          </h3>
          <div className="mt-2 flex flex-wrap gap-1.5">
            {entities.slice(0, 16).map((e) => (
              <span
                key={e.id}
                className="rounded-full border border-[#292d39] bg-[#181b23] px-2 py-0.5 text-[11px] text-[#d5d0c7]"
              >
                {e.name}
              </span>
            ))}
          </div>
        </div>
      </aside>

      {/* Two-Tier KB Approval Modal */}
      {kbGate && activeRunId && (
        <KBApprovalModal
          sceneSummary={String(kbGate.scene_summary || '')}
          candidateFacts={(kbGate.candidate_facts as CandidateFactItem[]) || []}
          retractionCandidates={(kbGate.retraction_candidates as RetractionItem[]) || []}
          proposedVoiceRules={(kbGate.proposed_voice_rules as string[]) || []}
          onSubmit={async (payload) => {
            await api.resumeRun(activeRunId, payload)
            await refreshRun()
          }}
          onClose={() => setActiveRunId(null)}
        />
      )}
      {/* Edit-Learning Approval Modal */}
      {editLearningGate && activeRunId && (
        <EditLearningModal
          diffSummary={(editLearningGate.diff_summary as Record<string, unknown>) || {}}
          proposedRules={(editLearningGate.proposed_rules as ProposedRuleItem[]) || []}
          standoutExcerpts={(editLearningGate.standout_excerpts as StandoutExcerpt[]) || []}
          onSubmit={async (payload) => {
            await api.resumeRun(activeRunId, payload)
            await refreshRun()
          }}
          onClose={() => setActiveRunId(null)}
        />
      )}
    </div>
  )
}
