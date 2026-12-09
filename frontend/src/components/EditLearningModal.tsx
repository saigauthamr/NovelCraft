import { useState } from 'react'
import { Check, Sparkles, Star, X } from 'lucide-react'

export interface ProposedRuleItem {
  rule_text: string
  category?: string
  evidence?: string
}

export interface StandoutExcerpt {
  title: string
  excerpt: string
  mood_tags?: string[]
}

export function EditLearningModal({
  diffSummary,
  proposedRules,
  standoutExcerpts,
  onSubmit,
  onClose,
}: {
  diffSummary: Record<string, unknown>
  proposedRules: ProposedRuleItem[]
  standoutExcerpts: StandoutExcerpt[]
  onSubmit: (payload: {
    approved_rules: string[]
    rejected_rules: string[]
    starred_excerpts: StandoutExcerpt[]
  }) => void
  onClose: () => void
}) {
  const [ruleChoices, setRuleChoices] = useState<Record<string, 'approve' | 'reject'>>(() =>
    Object.fromEntries(proposedRules.map((r) => [r.rule_text, 'approve'])),
  )
  const [starred, setStarred] = useState<Record<number, boolean>>(() =>
    Object.fromEntries(standoutExcerpts.map((_, i) => [i, true])),
  )

  const handleConfirm = () => {
    onSubmit({
      approved_rules: proposedRules.filter((r) => ruleChoices[r.rule_text] === 'approve').map((r) => r.rule_text),
      rejected_rules: proposedRules.filter((r) => ruleChoices[r.rule_text] === 'reject').map((r) => r.rule_text),
      starred_excerpts: standoutExcerpts.filter((_, i) => starred[i]),
    })
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4 backdrop-blur-sm">
      <div className="flex max-h-[85vh] w-full max-w-2xl flex-col overflow-hidden rounded-xl border border-[#2d313d] bg-[#16181e] shadow-2xl">
        <div className="flex items-center justify-between border-b border-[#262a34] px-5 py-4">
          <div>
            <h2 className="flex items-center gap-1.5 text-base font-semibold text-[#f3efe6]">
              <Sparkles className="h-4 w-4 text-sky-400" /> Learn Style Rules from Your Edits
            </h2>
            <p className="mt-0.5 text-xs text-[#9ca3af]">
              Confirmed rules are saved to Neo4j and `kb/styles/voice.md`. Declined rules are remembered and never
              proposed again.
            </p>
          </div>
          <button onClick={onClose} className="rounded p-1 text-[#9ca3af] hover:bg-[#232732] hover:text-white">
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="flex-1 space-y-5 overflow-y-auto px-5 py-4">
          {Boolean(diffSummary.changed) && (
            <div className="rounded-lg border border-[#262a34] bg-[#12141a] p-3 text-xs text-[#c4c0b7]">
              Word delta: <strong className="text-[#f3efe6]">{String(diffSummary.total_word_delta ?? 0)}</strong> ·
              Similarity:{' '}
              <strong className="text-[#f3efe6]">
                {Math.round(Number(diffSummary.similarity_ratio ?? 1) * 100)}%
              </strong>
            </div>
          )}

          {proposedRules.length > 0 && (
            <section className="space-y-2">
              <div className="text-xs font-semibold uppercase tracking-wider text-sky-400">
                Proposed Learned Style Rules
              </div>
              {proposedRules.map((item) => (
                <div
                  key={item.rule_text}
                  className="flex items-start justify-between gap-3 rounded-lg border border-sky-500/25 bg-sky-500/5 p-3 text-xs"
                >
                  <div>
                    <div className="font-medium text-sky-100">{item.rule_text}</div>
                    {item.evidence && <p className="mt-0.5 text-[11px] text-[#9ca3af]">{item.evidence}</p>}
                  </div>
                  <div className="flex shrink-0 gap-1">
                    <button
                      onClick={() => setRuleChoices((p) => ({ ...p, [item.rule_text]: 'approve' }))}
                      className={`rounded px-2.5 py-1 font-medium ${
                        ruleChoices[item.rule_text] === 'approve'
                          ? 'bg-sky-600 text-white'
                          : 'bg-[#232732] text-[#9ca3af]'
                      }`}
                    >
                      Save Rule
                    </button>
                    <button
                      onClick={() => setRuleChoices((p) => ({ ...p, [item.rule_text]: 'reject' }))}
                      className={`rounded px-2.5 py-1 font-medium ${
                        ruleChoices[item.rule_text] === 'reject'
                          ? 'bg-rose-600 text-white'
                          : 'bg-[#232732] text-[#9ca3af]'
                      }`}
                    >
                      Decline
                    </button>
                  </div>
                </div>
              ))}
            </section>
          )}

          {standoutExcerpts.length > 0 && (
            <section className="space-y-2">
              <div className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-[#c9a25e]">
                <Star className="h-3.5 w-3.5" /> Star Standout Passages as Style Exemplars
              </div>
              {standoutExcerpts.map((ex, idx) => (
                <label
                  key={idx}
                  className="flex cursor-pointer items-start gap-3 rounded-lg border border-[#2b2f3b] bg-[#12141a] p-3 text-xs"
                >
                  <input
                    type="checkbox"
                    checked={Boolean(starred[idx])}
                    onChange={(e) => setStarred((p) => ({ ...p, [idx]: e.target.checked }))}
                    className="mt-1 accent-[#c9a25e]"
                  />
                  <div>
                    <div className="font-semibold text-[#f3efe6]">{ex.title}</div>
                    <p className="font-prose mt-1 text-sm text-[#e2ded5]">{ex.excerpt}</p>
                  </div>
                </label>
              ))}
            </section>
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-[#262a34] px-5 py-3">
          <button
            onClick={onClose}
            className="rounded-lg border border-[#2d313d] px-3 py-1.5 text-xs text-[#c4c0b7] hover:bg-[#232732]"
          >
            Cancel
          </button>
          <button
            onClick={handleConfirm}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-4 py-1.5 text-xs font-semibold text-white hover:bg-sky-500"
          >
            <Check className="h-3.5 w-3.5" /> Save Style Lessons
          </button>
        </div>
      </div>
    </div>
  )
}
