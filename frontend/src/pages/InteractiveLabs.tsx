import { useEffect, useRef, useState } from 'react'
import { Check, Loader2, Send, Sparkles, X } from 'lucide-react'
import { api } from '../api/client'
import { useRunStream } from '../hooks/useRunStream'

const LABS = [
  { id: 'develop', label: 'Develop', desc: 'Grill the premise & sharpen core story decisions' },
  { id: 'worldbuild', label: 'Worldbuild', desc: 'Rules lab: costs, limits, counters & exploit hunt' },
  { id: 'cast', label: 'Cast', desc: 'Character sheets, arcs, flaws & opposition plans' },
  { id: 'voice', label: 'Voice', desc: 'Pick viewpoint/tense with ~300-word demo passages' },
  { id: 'steer', label: 'Steer', desc: 'Plain-language adjustments with downstream impact patches' },
  { id: 'learn', label: 'Learn', desc: 'Read-only craft technique coaching & exercises' },
] as const

export function InteractiveLabs({ projectId, initialLab }: { projectId: string; initialLab?: string }) {
  const [lab, setLab] = useState<string>(initialLab || 'develop')
  const [messages, setMessages] = useState<Array<{ role: 'user' | 'assistant'; content: string }>>([])
  const [input, setInput] = useState('')
  const [runId, setRunId] = useState<string | null>(null)
  const [selectedDemo, setSelectedDemo] = useState(0)
  const appendedRunRef = useRef<string | null>(null)

  const { run, activeNode, refreshRun } = useRunStream(runId)

  const proposal =
    run?.status === 'interrupted' && run.interrupt?.gate === 'lab_approval'
      ? (run.interrupt.proposal as Record<string, unknown>)
      : run?.status === 'completed'
        ? (run.output?.proposal as Record<string, unknown> | undefined)
        : undefined

  // Persist assistant reply into multi-turn conversation history once per run
  useEffect(() => {
    if (!run || !proposal?.reply) return
    if (appendedRunRef.current === run.run_id) return
    if (run.status === 'interrupted' || run.status === 'completed') {
      appendedRunRef.current = run.run_id
      setMessages((prev) => [...prev, { role: 'assistant', content: String(proposal.reply) }])
    }
  }, [run?.run_id, run?.status, proposal?.reply])

  const handleSend = async () => {
    if (!input.trim()) return
    const nextMsgs = [...messages, { role: 'user' as const, content: input.trim() }]
    setMessages(nextMsgs)
    setInput('')
    const started = await api.startRun(projectId, 'interactive_lab', {
      lab_kind: lab,
      messages: nextMsgs,
    })
    setRunId(started.run_id)
  }

  const handleDecision = async (approved: boolean) => {
    if (!runId) return
    await api.resumeRun(runId, { approved, selected_demo_index: selectedDemo })
    await refreshRun()
  }

  return (
    <div className="flex h-full flex-col overflow-hidden bg-[#111215]">
      <div className="flex flex-wrap items-center gap-2 border-b border-[#222630] bg-[#14161c] px-5 py-3">
        {LABS.map((l) => (
          <button
            key={l.id}
            onClick={() => {
              setLab(l.id)
              setMessages([])
              setRunId(null)
            }}
            className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
              lab === l.id
                ? 'bg-[#c9a25e] text-[#111215]'
                : 'bg-[#1c1f28] text-[#b8becb] hover:bg-[#252936] hover:text-white'
            }`}
          >
            {l.label}
          </button>
        ))}
        <span className="ml-2 text-xs text-[#8c93a3]">
          {LABS.find((l) => l.id === lab)?.desc}
        </span>
      </div>

      <div className="grid flex-1 grid-cols-1 gap-4 overflow-hidden p-5 lg:grid-cols-2">
        {/* Conversation Panel */}
        <div className="flex flex-col overflow-hidden rounded-xl border border-[#242833] bg-[#15171e]">
          <div className="flex-1 space-y-3 overflow-y-auto p-4">
            {messages.length === 0 && (
              <p className="text-xs text-[#7c8394]">
                Start a conversation in the <span className="font-semibold text-[#e5c17d]">{lab}</span> lab.
                Nothing is written to Canon or disk until you approve a proposal.
              </p>
            )}
            {messages.map((m, idx) => (
              <div
                key={idx}
                className={`rounded-lg p-3 text-sm ${
                  m.role === 'user'
                    ? 'ml-8 bg-[#222634] text-[#f3efe6]'
                    : 'mr-8 border border-[#c9a25e]/30 bg-[#1a1915] text-[#f3efe6]'
                }`}
              >
                {m.content}
              </div>
            ))}
            {activeNode && (
              <div className="inline-flex items-center gap-1.5 font-mono text-xs text-[#e5c17d]">
                <Loader2 className="h-3.5 w-3.5 animate-spin" /> Running {activeNode}...
              </div>
            )}
          </div>

          <div className="flex gap-2 border-t border-[#242833] p-3">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleSend()}
              placeholder={`Message the ${lab} lab...`}
              className="flex-1 rounded-lg border border-[#2b2f3b] bg-[#101217] px-3 py-2 text-sm text-white placeholder:text-[#666d7d] focus:border-[#c9a25e] focus:outline-none"
            />
            <button
              onClick={handleSend}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#c9a25e] px-4 py-2 text-xs font-semibold text-[#111215] hover:bg-[#d8b473]"
            >
              <Send className="h-3.5 w-3.5" /> Send
            </button>
          </div>
        </div>

        {/* Structured Proposal & Approval Panel */}
        <div className="flex flex-col overflow-hidden rounded-xl border border-[#242833] bg-[#15171e] p-4">
          <div className="flex items-center justify-between">
            <h3 className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#c9a25e]">
              <Sparkles className="h-3.5 w-3.5" /> Structured Proposal
            </h3>
            {run?.status === 'interrupted' && (
              <div className="flex gap-1.5">
                <button
                  onClick={() => handleDecision(false)}
                  className="inline-flex items-center gap-1 rounded bg-[#262a34] px-2.5 py-1 text-xs text-[#d0ccc4] hover:bg-[#323746]"
                >
                  <X className="h-3.5 w-3.5" /> Decline
                </button>
                <button
                  onClick={() => handleDecision(true)}
                  className="inline-flex items-center gap-1 rounded bg-emerald-600 px-3 py-1 text-xs font-semibold text-white hover:bg-emerald-500"
                >
                  <Check className="h-3.5 w-3.5" /> Approve &amp; Save
                </button>
              </div>
            )}
          </div>

          <div className="mt-3 flex-1 space-y-3 overflow-y-auto text-sm">
            {!proposal ? (
              <p className="text-xs text-[#737a8b]">
                Proposals (WorldRule tables, Character sheets, Voice demo passages, or Steering patches) appear here for
                review before saving.
              </p>
            ) : (
              <>
                {Array.isArray(proposal.demo_passages) && proposal.demo_passages.length > 0 && (
                  <div className="space-y-2">
                    <div className="text-xs font-semibold text-[#e5c17d]">Choose Voice Demo Passage</div>
                    {(proposal.demo_passages as Array<{ title?: string; excerpt?: string }>).map((d, idx) => (
                      <div
                        key={idx}
                        onClick={() => setSelectedDemo(idx)}
                        className={`cursor-pointer rounded-lg border p-3 ${
                          selectedDemo === idx
                            ? 'border-[#c9a25e] bg-[#c9a25e]/10'
                            : 'border-[#262a34] bg-[#111217]'
                        }`}
                      >
                        <div className="text-xs font-semibold text-[#f3efe6]">{d.title || `Option ${idx + 1}`}</div>
                        <p className="font-prose mt-1 text-sm leading-relaxed text-[#e2ded5]">{d.excerpt}</p>
                      </div>
                    ))}
                  </div>
                )}

                {Array.isArray(proposal.steer_patches) && proposal.steer_patches.length > 0 && (
                  <div className="space-y-2">
                    <div className="text-xs font-semibold text-amber-300">Proposed Steering Patches</div>
                    {(proposal.steer_patches as Array<Record<string, unknown>>).map((p, idx) => (
                      <div key={idx} className="rounded-lg border border-amber-500/30 bg-amber-500/5 p-2.5 text-xs">
                        {JSON.stringify(p)}
                      </div>
                    ))}
                  </div>
                )}

                {Boolean(proposal.markdown) && (
                  <pre className="whitespace-pre-wrap rounded-lg border border-[#262a34] bg-[#101217] p-3 font-mono text-xs text-[#dcd7cb]">
                    {String(proposal.markdown)}
                  </pre>
                )}
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  )
}
