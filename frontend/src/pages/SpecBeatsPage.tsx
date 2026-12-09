import { useEffect, useState } from 'react'
import { Check, Compass, Loader2, Save, Sparkles } from 'lucide-react'
import { api } from '../api/client'
import { useRunStream } from '../hooks/useRunStream'

export function SpecBeatsPage({ projectId }: { projectId: string }) {
  const [specMd, setSpecMd] = useState('')
  const [planPrompt, setPlanPrompt] = useState('')
  const [chapterNum, setChapterNum] = useState(1)
  const [target, setTarget] = useState<'spec' | 'beats' | 'continue'>('beats')
  const [runId, setRunId] = useState<string | null>(null)
  const [savedNotice, setSavedNotice] = useState<string | null>(null)

  const { run, activeNode, refreshRun } = useRunStream(runId)

  useEffect(() => {
    api
      .readFile(projectId, 'work/spec/story-spec.md')
      .then((f) => setSpecMd(f.content))
      .catch(() => setSpecMd('# Story Spec\n'))
  }, [projectId])

  const handleSaveSpec = async () => {
    await api.writeFile(projectId, 'work/spec/story-spec.md', specMd)
    setSavedNotice('Story Spec saved.')
  }

  const handleRunPlanning = async () => {
    setSavedNotice(null)
    const started = await api.startRun(projectId, 'planning', {
      target,
      chapter_number: chapterNum,
      prompt: planPrompt || `Plan ${target} for chapter ${chapterNum}`,
    })
    setRunId(started.run_id)
  }

  const handleApprovePlan = async (approved: boolean) => {
    if (!runId) return
    await api.resumeRun(runId, { approved })
    await refreshRun()
    if (approved) {
      setSavedNotice('Approved plan saved to Markdown & Neo4j.')
      api
        .readFile(projectId, 'work/spec/story-spec.md')
        .then((f) => setSpecMd(f.content))
        .catch(() => {})
    }
  }

  const proposal =
    run?.status === 'interrupted' && run.interrupt?.gate === 'planning_approval'
      ? (run.interrupt.proposal as Record<string, unknown>)
      : (run?.output?.proposal as Record<string, unknown> | undefined)

  return (
    <div className="grid h-full grid-cols-1 gap-5 overflow-y-auto p-6 lg:grid-cols-2">
      {/* Book Spec Editor */}
      <section className="flex flex-col rounded-xl border border-[#242833] bg-[#15171e] p-4">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-[#f3efe6]">Story Spec (`work/spec/story-spec.md`)</h2>
          <button
            onClick={handleSaveSpec}
            className="inline-flex items-center gap-1.5 rounded-md bg-[#232732] px-3 py-1.5 text-xs font-medium text-[#e5c17d] hover:bg-[#2d3240]"
          >
            <Save className="h-3.5 w-3.5" /> Save Spec
          </button>
        </div>
        {savedNotice && <p className="mt-1 text-xs text-emerald-400">{savedNotice}</p>}
        <textarea
          value={specMd}
          onChange={(e) => setSpecMd(e.target.value)}
          className="mt-3 min-h-[460px] flex-1 rounded-lg border border-[#252934] bg-[#101217] p-4 font-mono text-xs leading-relaxed text-[#e6e2da] focus:border-[#c9a25e] focus:outline-none"
        />
      </section>

      {/* AI Planner & Continue Serial */}
      <section className="flex flex-col gap-3 rounded-xl border border-[#242833] bg-[#15171e] p-4">
        <div className="flex items-center justify-between">
          <h2 className="flex items-center gap-1.5 text-sm font-semibold text-[#f3efe6]">
            <Compass className="h-4 w-4 text-[#c9a25e]" /> Chapter Beats &amp; Serial Continuation
          </h2>
          <div className="flex gap-1">
            {(['spec', 'beats', 'continue'] as const).map((t) => (
              <button
                key={t}
                onClick={() => setTarget(t)}
                className={`rounded px-2.5 py-1 text-xs capitalize ${
                  target === t ? 'bg-[#c9a25e] font-semibold text-[#111215]' : 'bg-[#222634] text-[#a8afbe]'
                }`}
              >
                {t}
              </button>
            ))}
          </div>
        </div>

        <div className="flex gap-2">
          {target === 'beats' && (
            <input
              type="number"
              min={1}
              value={chapterNum}
              onChange={(e) => setChapterNum(Number(e.target.value))}
              className="w-24 rounded-lg border border-[#2b2f3b] bg-[#101217] px-2.5 py-1.5 text-xs text-white"
              aria-label="Chapter number"
            />
          )}
          <input
            value={planPrompt}
            onChange={(e) => setPlanPrompt(e.target.value)}
            placeholder="Describe chapter goals, conflicts, or continuation direction..."
            className="flex-1 rounded-lg border border-[#2b2f3b] bg-[#101217] px-3 py-1.5 text-xs text-white placeholder:text-[#666d7d]"
          />
          <button
            onClick={handleRunPlanning}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#c9a25e] px-3.5 py-1.5 text-xs font-semibold text-[#111215] hover:bg-[#d8b473]"
          >
            {activeNode ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Sparkles className="h-3.5 w-3.5" />}
            Generate
          </button>
        </div>

        <div className="flex-1 overflow-y-auto rounded-lg border border-[#252934] bg-[#101217] p-4">
          {run?.status === 'interrupted' && (
            <div className="mb-3 flex items-center justify-between rounded-lg border border-[#c9a25e]/40 bg-[#c9a25e]/10 px-3 py-2 text-xs">
              <span className="text-[#f3efe6]">Review proposed plan before writing to Markdown &amp; Neo4j</span>
              <div className="flex gap-1.5">
                <button
                  onClick={() => handleApprovePlan(false)}
                  className="rounded bg-[#262a34] px-2.5 py-1 text-xs text-white"
                >
                  Decline
                </button>
                <button
                  onClick={() => handleApprovePlan(true)}
                  className="inline-flex items-center gap-1 rounded bg-emerald-600 px-3 py-1 text-xs font-semibold text-white"
                >
                  <Check className="h-3.5 w-3.5" /> Approve &amp; Save
                </button>
              </div>
            </div>
          )}

          {proposal ? (
            <pre className="whitespace-pre-wrap font-mono text-xs text-[#e2ded5]">
              {String(proposal.markdown_document || JSON.stringify(proposal, null, 2))}
            </pre>
          ) : (
            <p className="text-xs text-[#737a8b]">
              Run the planner to generate chapter/scene beats or serial continuation options. Respects your Ownership
              Preset (coaches when you own planning, drafts for approval when AI owns planning).
            </p>
          )}
        </div>
      </section>
    </div>
  )
}
