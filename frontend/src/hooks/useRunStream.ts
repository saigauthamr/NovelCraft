import { useEffect, useState } from 'react'
import { api } from '../api/client'
import type { RunRecord } from '../types'

export interface StreamEvent {
  type: string
  node?: string
  text?: string
  failed_model?: string
  replacement_model?: string
  failure_kind?: string
  will_repack_context?: boolean
  payload?: Record<string, unknown>
  output?: Record<string, unknown>
  error?: string
  [key: string]: unknown
}

export function useRunStream(runId: string | null) {
  const [run, setRun] = useState<RunRecord | null>(null)
  const [events, setEvents] = useState<StreamEvent[]>([])
  const [activeNode, setActiveNode] = useState<string | null>(null)
  const [fallbacks, setFallbacks] = useState<StreamEvent[]>([])
  const [streamedText, setStreamedText] = useState<string>('')

  useEffect(() => {
    if (!runId) {
      setRun(null)
      setEvents([])
      setActiveNode(null)
      setFallbacks([])
      setStreamedText('')
      return
    }

    let closed = false
    api.getRun(runId).then((r) => {
      if (!closed) setRun(r)
    }).catch(() => {})

    const es = new EventSource(`/api/runs/${runId}/stream`)

    const handle = (ev: MessageEvent) => {
      try {
        const data = JSON.parse(ev.data) as StreamEvent
        setEvents((prev) => [...prev, data])
        if (data.type === 'node.start' && data.node) {
          setActiveNode(data.node)
          if (data.node === 'draft_scene' || data.node === 'auto_revise') {
            setStreamedText('')
          }
        }
        if (data.type === 'token' && typeof data.text === 'string') {
          setStreamedText((prev) => prev + data.text)
        }
        if (data.type === 'model.fallback') setFallbacks((prev) => [...prev, data])
        if (
          data.type === 'interrupt.required' ||
          data.type === 'run.completed' ||
          data.type === 'run.error' ||
          data.type === 'run.cancelled'
        ) {
          setActiveNode(null)
          api.getRun(runId).then((r) => {
            if (!closed) setRun(r)
          }).catch(() => {})
        }
      } catch {
        // ignore non-json keepalives
      }
    }

    const types = [
      'node.start',
      'node.end',
      'token',
      'model.fallback',
      'checks.deterministic',
      'critique.findings',
      'interrupt.required',
      'run.completed',
      'run.error',
      'run.cancelled',
      'run.snapshot',
    ]
    types.forEach((t) => es.addEventListener(t, handle as EventListener))
    es.onmessage = handle

    return () => {
      closed = true
      es.close()
    }
  }, [runId])

  const refreshRun = async () => {
    if (!runId) return
    const r = await api.getRun(runId)
    setRun(r)
  }

  return { run, events, activeNode, fallbacks, streamedText, refreshRun }
}
