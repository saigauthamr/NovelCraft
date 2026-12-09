import { useEffect, useState } from 'react'
import { Plus } from 'lucide-react'
import { api } from '../api/client'
import type { PromiseRecord } from '../types'

const STATUSES = ['all', 'planned', 'planted', 'advancing', 'paid', 'dropped'] as const

const BADGE: Record<string, string> = {
  planned: 'bg-slate-700/60 text-slate-200',
  planted: 'bg-amber-500/20 text-amber-300',
  advancing: 'bg-sky-500/20 text-sky-300',
  paid: 'bg-emerald-500/20 text-emerald-300',
  dropped: 'bg-rose-500/20 text-rose-300',
}

export function PromiseLedgerPage({ projectId }: { projectId: string }) {
  const [promises, setPromises] = useState<PromiseRecord[]>([])
  const [filter, setFilter] = useState<string>('all')
  const [desc, setDesc] = useState('')
  const [plantedIn, setPlantedIn] = useState('Ch 1')

  const load = () => api.listPromises(projectId).then(setPromises).catch(() => {})

  useEffect(() => {
    load()
  }, [projectId])

  const filtered = filter === 'all' ? promises : promises.filter((p) => p.status === filter)

  const handleAdd = async () => {
    if (!desc.trim()) return
    const code = `P${String(promises.length + 1).padStart(2, '0')}`
    await api.upsertPromise(projectId, { code, description: desc.trim(), planted_in: plantedIn, status: 'planted' })
    setDesc('')
    load()
  }

  const handleStatusChange = async (p: PromiseRecord, status: PromiseRecord['status']) => {
    await api.upsertPromise(projectId, { ...p, status })
    load()
  }

  return (
    <div className="flex h-full flex-col gap-4 overflow-y-auto p-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-base font-semibold text-[#f3efe6]">Promise Ledger</h2>
          <p className="text-xs text-[#8c93a3]">
            Synced bidirectionally between Neo4j Promise nodes and `work/spec/promise-ledger.md`.
          </p>
        </div>
        <div className="flex flex-wrap gap-1">
          {STATUSES.map((st) => (
            <button
              key={st}
              onClick={() => setFilter(st)}
              className={`rounded-md px-2.5 py-1 text-xs capitalize ${
                filter === st ? 'bg-[#c9a25e] font-semibold text-[#111215]' : 'bg-[#1c1f28] text-[#a8afbe]'
              }`}
            >
              {st}
            </button>
          ))}
        </div>
      </div>

      {/* Add Promise Bar */}
      <div className="flex gap-2 rounded-xl border border-[#242833] bg-[#15171e] p-3">
        <input
          value={desc}
          onChange={(e) => setDesc(e.target.value)}
          placeholder="New narrative promise (e.g., Girl in yellow jacket goes overboard)..."
          className="flex-1 rounded-lg border border-[#2b2f3b] bg-[#101217] px-3 py-1.5 text-xs text-white"
        />
        <input
          value={plantedIn}
          onChange={(e) => setPlantedIn(e.target.value)}
          placeholder="Where planted"
          className="w-32 rounded-lg border border-[#2b2f3b] bg-[#101217] px-2.5 py-1.5 text-xs text-white"
        />
        <button
          onClick={handleAdd}
          className="inline-flex items-center gap-1 rounded-lg bg-[#c9a25e] px-3 py-1.5 text-xs font-semibold text-[#111215]"
        >
          <Plus className="h-3.5 w-3.5" /> Add
        </button>
      </div>

      {/* Ledger Table */}
      <div className="overflow-hidden rounded-xl border border-[#242833] bg-[#15171e]">
        <table className="w-full text-left text-xs">
          <thead className="border-b border-[#242833] bg-[#12141a] text-[11px] uppercase tracking-wider text-[#8c93a3]">
            <tr>
              <th className="px-4 py-2.5">Code</th>
              <th className="px-4 py-2.5">Promise</th>
              <th className="px-4 py-2.5">Planted</th>
              <th className="px-4 py-2.5">Payoff</th>
              <th className="px-4 py-2.5">Status</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#20242e]">
            {filtered.length === 0 ? (
              <tr>
                <td colSpan={5} className="px-4 py-6 text-center text-[#737a8b]">
                  No promises matching filter "{filter}".
                </td>
              </tr>
            ) : (
              filtered.map((p) => (
                <tr key={p.code} className="hover:bg-[#191c25]">
                  <td className="px-4 py-2.5 font-mono text-[#c9a25e]">{p.code}</td>
                  <td className="px-4 py-2.5 text-[#eceae4]">{p.description}</td>
                  <td className="px-4 py-2.5 text-[#9ca3af]">{p.planted_in || '—'}</td>
                  <td className="px-4 py-2.5 text-[#9ca3af]">{p.payoff || '—'}</td>
                  <td className="px-4 py-2.5">
                    <select
                      value={p.status}
                      onChange={(e) => handleStatusChange(p, e.target.value as PromiseRecord['status'])}
                      className={`rounded px-2 py-0.5 text-[11px] font-medium ${BADGE[p.status] || ''}`}
                    >
                      {STATUSES.filter((s) => s !== 'all').map((s) => (
                        <option key={s} value={s} className="bg-[#16181e] text-white">
                          {s}
                        </option>
                      ))}
                    </select>
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}
