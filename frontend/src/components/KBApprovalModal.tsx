import { useState } from 'react'
import { AlertTriangle, Check, ShieldAlert, Sparkles, X } from 'lucide-react'

export interface CandidateFactItem {
  id: string
  tier: 'major' | 'minor'
  entity_kind: string
  subject_name: string
  predicate: string
  value: string
  summary: string
  contradicts_existing?: string | null
}

export interface RetractionItem {
  assertion_id: string
  subject_name: string
  predicate: string
  value: string
}

interface KBApprovalModalProps {
  sceneSummary: string
  candidateFacts: CandidateFactItem[]
  retractionCandidates: RetractionItem[]
  proposedVoiceRules: string[]
  onSubmit: (payload: {
    approved_fact_ids: string[]
    rejected_fact_ids: string[]
    approved_retraction_ids: string[]
    approved_voice_rules: string[]
    rejected_voice_rules: string[]
  }) => void
  onClose: () => void
}

export function KBApprovalModal({
  sceneSummary,
  candidateFacts,
  retractionCandidates,
  proposedVoiceRules,
  onSubmit,
  onClose,
}: KBApprovalModalProps) {
  const [factChoices, setFactChoices] = useState<Record<string, 'approve' | 'reject'>>(() =>
    Object.fromEntries(candidateFacts.map((c) => [c.id, 'approve'])),
  )
  const [retractApproved, setRetractApproved] = useState<Record<string, boolean>>(() =>
    Object.fromEntries(retractionCandidates.map((r) => [r.assertion_id, true])),
  )
  const [ruleChoices, setRuleChoices] = useState<Record<string, 'approve' | 'reject'>>(() =>
    Object.fromEntries(proposedVoiceRules.map((r) => [r, 'approve'])),
  )

  const majors = candidateFacts.filter((c) => c.tier === 'major' || c.contradicts_existing)
  const minors = candidateFacts.filter((c) => c.tier === 'minor' && !c.contradicts_existing)

  const handleConfirm = () => {
    onSubmit({
      approved_fact_ids: candidateFacts.filter((c) => factChoices[c.id] === 'approve').map((c) => c.id),
      rejected_fact_ids: candidateFacts.filter((c) => factChoices[c.id] === 'reject').map((c) => c.id),
      approved_retraction_ids: retractionCandidates
        .filter((r) => retractApproved[r.assertion_id])
        .map((r) => r.assertion_id),
      approved_voice_rules: proposedVoiceRules.filter((r) => ruleChoices[r] === 'approve'),
      rejected_voice_rules: proposedVoiceRules.filter((r) => ruleChoices[r] === 'reject'),
    })
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="flex max-h-[88vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border border-[#2d313d] bg-[#16181e] shadow-2xl">
        <div className="flex items-center justify-between border-b border-[#262a34] px-5 py-4">
          <div>
            <h2 className="text-base font-semibold text-[#f3efe6]">Approve Canon &amp; Knowledge Base Updates</h2>
            <p className="mt-0.5 text-xs text-[#9ca3af]">
              Rejected facts are remembered and never proposed again.
            </p>
          </div>
          <button onClick={onClose} className="rounded p-1 text-[#9ca3af] hover:bg-[#232732] hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto px-5 py-4">
          {sceneSummary && (
            <div className="rounded-lg border border-[#262a34] bg-[#12141a] p-3">
              <div className="text-[11px] font-medium uppercase tracking-wider text-[#c9a25e]">Scene Summary</div>
              <p className="mt-1 text-sm text-[#e2ded5]">{sceneSummary}</p>
            </div>
          )}

          {retractionCandidates.length > 0 && (
            <section className="space-y-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-amber-400">
                <AlertTriangle className="h-3.5 w-3.5" /> Retcon Provenance Removals (Will Flag Downstream Scenes)
              </div>
              {retractionCandidates.map((r) => (
                <label
                  key={r.assertion_id}
                  className="flex cursor-pointer items-start gap-3 rounded-lg border border-amber-500/30 bg-amber-500/5 p-3 text-sm"
                >
                  <input
                    type="checkbox"
                    checked={Boolean(retractApproved[r.assertion_id])}
                    onChange={(e) =>
                      setRetractApproved((prev) => ({ ...prev, [r.assertion_id]: e.target.checked }))
                    }
                    className="mt-1 accent-amber-400"
                  />
                  <div>
                    <span className="font-medium text-amber-200">Retract:</span> {r.subject_name}{' '}
                    <span className="font-mono text-xs text-amber-300">[{r.predicate}]</span> = {r.value}
                  </div>
                </label>
              ))}
            </section>
          )}

          {majors.length > 0 && (
            <section className="space-y-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#c9a25e]">
                <ShieldAlert className="h-3.5 w-3.5" /> Major Canon Facts &amp; Contradictions
              </div>
              {majors.map((c) => (
                <div
                  key={c.id}
                  className="flex items-start justify-between gap-3 rounded-lg border border-[#2b2f3b] bg-[#12141a] p-3"
                >
                  <div className="text-sm">
                    <div className="flex items-center gap-2">
                      <span className="rounded bg-[#c9a25e]/15 px-1.5 py-0.5 font-mono text-[10px] text-[#e5c17d]">
                        {c.entity_kind}
                      </span>
                      <span className="font-medium text-[#f3efe6]">{c.subject_name}</span>
                      {c.predicate && <span className="font-mono text-xs text-[#9ca3af]">{c.predicate}</span>}
                    </div>
                    <p className="mt-1 text-xs text-[#cfc9bd]">{c.summary}</p>
                    {c.contradicts_existing && (
                      <p className="mt-1 text-xs text-rose-400">Contradiction: {c.contradicts_existing}</p>
                    )}
                  </div>
                  <div className="flex shrink-0 gap-1">
                    <button
                      onClick={() => setFactChoices((p) => ({ ...p, [c.id]: 'approve' }))}
                      className={`rounded px-2.5 py-1 text-xs font-medium ${
                        factChoices[c.id] === 'approve'
                          ? 'bg-emerald-600 text-white'
                          : 'bg-[#232732] text-[#9ca3af] hover:text-white'
                      }`}
                    >
                      Approve
                    </button>
                    <button
                      onClick={() => setFactChoices((p) => ({ ...p, [c.id]: 'reject' }))}
                      className={`rounded px-2.5 py-1 text-xs font-medium ${
                        factChoices[c.id] === 'reject'
                          ? 'bg-rose-600 text-white'
                          : 'bg-[#232732] text-[#9ca3af] hover:text-white'
                      }`}
                    >
                      Reject
                    </button>
                  </div>
                </div>
              ))}
            </section>
          )}

          {minors.length > 0 && (
            <section className="space-y-2">
              <div className="text-xs font-semibold uppercase tracking-wider text-[#9ca3af]">Minor Details</div>
              {minors.map((c) => (
                <div
                  key={c.id}
                  className="flex items-center justify-between gap-3 rounded-lg border border-[#242833] bg-[#12141a] px-3 py-2 text-xs"
                >
                  <div>
                    <span className="font-medium text-[#e2ded5]">{c.subject_name}</span> — {c.summary}
                  </div>
                  <div className="flex shrink-0 gap-1">
                    <button
                      onClick={() => setFactChoices((p) => ({ ...p, [c.id]: 'approve' }))}
                      className={`rounded px-2 py-0.5 ${
                        factChoices[c.id] === 'approve' ? 'bg-emerald-600 text-white' : 'bg-[#232732] text-[#9ca3af]'
                      }`}
                    >
                      Approve
                    </button>
                    <button
                      onClick={() => setFactChoices((p) => ({ ...p, [c.id]: 'reject' }))}
                      className={`rounded px-2 py-0.5 ${
                        factChoices[c.id] === 'reject' ? 'bg-rose-600 text-white' : 'bg-[#232732] text-[#9ca3af]'
                      }`}
                    >
                      Reject
                    </button>
                  </div>
                </div>
              ))}
            </section>
          )}

          {proposedVoiceRules.length > 0 && (
            <section className="space-y-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-sky-400">
                <Sparkles className="h-3.5 w-3.5" /> Learned Style Rules from Your Edits
              </div>
              {proposedVoiceRules.map((rule) => (
                <div
                  key={rule}
                  className="flex items-center justify-between gap-3 rounded-lg border border-sky-500/25 bg-sky-500/5 px-3 py-2 text-xs"
                >
                  <span className="text-sky-100">{rule}</span>
                  <div className="flex shrink-0 gap-1">
                    <button
                      onClick={() => setRuleChoices((p) => ({ ...p, [rule]: 'approve' }))}
                      className={`rounded px-2 py-0.5 ${
                        ruleChoices[rule] === 'approve' ? 'bg-sky-600 text-white' : 'bg-[#232732] text-[#9ca3af]'
                      }`}
                    >
                      Save Rule
                    </button>
                    <button
                      onClick={() => setRuleChoices((p) => ({ ...p, [rule]: 'reject' }))}
                      className={`rounded px-2 py-0.5 ${
                        ruleChoices[rule] === 'reject' ? 'bg-rose-600 text-white' : 'bg-[#232732] text-[#9ca3af]'
                      }`}
                    >
                      Decline
                    </button>
                  </div>
                </div>
              ))}
            </section>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-[#262a34] px-5 py-3">
          <button
            onClick={onClose}
            className="rounded-lg border border-[#2d313d] px-3 py-1.5 text-xs font-medium text-[#c4c0b7] hover:bg-[#232732]"
          >
            Cancel
          </button>
          <button
            onClick={handleConfirm}
            className="inline-flex items-center gap-1.5 rounded-lg bg-[#c9a25e] px-4 py-1.5 text-xs font-semibold text-[#111215] hover:bg-[#d8b473]"
          >
            <Check className="h-3.5 w-3.5" /> Commit to Neo4j &amp; Markdown
          </button>
        </div>
      </div>
    </div>
  )
}
