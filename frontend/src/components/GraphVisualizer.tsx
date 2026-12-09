import { useMemo } from 'react'

interface GraphNode {
  id: string
  label: string
  kind: string
  summary: string
}

interface GraphEdge {
  source: string
  target: string
  type: string
  summary: string
}

const KIND_COLORS: Record<string, string> = {
  Character: '#c9a25e',
  Location: '#34d399',
  Faction: '#60a5fa',
  Item: '#f472b6',
  WorldRule: '#a78bfa',
  Event: '#fb923c',
}

export function GraphVisualizer({
  nodes,
  edges,
  selectedId,
  onSelect,
}: {
  nodes: GraphNode[]
  edges: GraphEdge[]
  selectedId: string | null
  onSelect: (id: string) => void
}) {
  const positioned = useMemo(() => {
    const cx = 480
    const cy = 280
    const rx = Math.min(310, 120 + nodes.length * 14)
    const ry = Math.min(205, 95 + nodes.length * 9)
    return nodes.map((n, i) => {
      const angle = (2 * Math.PI * i) / Math.max(1, nodes.length) - Math.PI / 2
      const cos = Math.cos(angle)
      const sin = Math.sin(angle)
      const x = nodes.length === 1 ? cx : cx + rx * cos
      const y = nodes.length === 1 ? cy : cy + ry * sin
      // Place labels radially outward so 15-30+ entity graphs stay legible
      const lx = nodes.length === 1 ? 0 : cos * 30
      const ly = nodes.length === 1 ? 30 : sin * 28 + 4
      const anchor: 'start' | 'middle' | 'end' = Math.abs(cos) < 0.25 ? 'middle' : cos > 0 ? 'start' : 'end'
      return { ...n, x, y, lx, ly, anchor }
    })
  }, [nodes])

  const byId = useMemo(() => Object.fromEntries(positioned.map((n) => [n.id, n])), [positioned])

  if (nodes.length === 0) {
    return (
      <div className="flex h-[520px] items-center justify-center rounded-xl border border-[#242833] bg-[#12141a] text-sm text-[#7f8696]">
        No entities matching filter. Accept a scene or add an entity to populate the Story Bible graph.
      </div>
    )
  }

  return (
    <div className="overflow-hidden rounded-xl border border-[#242833] bg-[#101217]">
      <svg viewBox="0 0 960 560" className="h-[520px] w-full">
        {edges.map((e, idx) => {
          const a = byId[e.source]
          const b = byId[e.target]
          if (!a || !b) return null
          const highlighted = selectedId === e.source || selectedId === e.target
          const mx = (a.x + b.x) / 2
          const my = (a.y + b.y) / 2
          return (
            <g key={`${e.source}-${e.target}-${idx}`}>
              <line
                x1={a.x}
                y1={a.y}
                x2={b.x}
                y2={b.y}
                stroke={highlighted ? '#c9a25e' : '#2e3342'}
                strokeOpacity={highlighted ? 0.9 : 0.65}
                strokeWidth={highlighted ? 2 : 1.2}
              />
              {(highlighted || edges.length <= 8) && (
                <text x={mx} y={my - 4} textAnchor="middle" fill={highlighted ? '#f0d295' : '#8b92a3'} fontSize={10}>
                  {e.type}
                </text>
              )}
            </g>
          )
        })}

        {positioned.map((n) => {
          const color = KIND_COLORS[n.kind] || '#94a3b8'
          const active = n.id === selectedId
          const label = n.label.length > 26 ? `${n.label.slice(0, 24)}…` : n.label
          return (
            <g
              key={n.id}
              transform={`translate(${n.x}, ${n.y})`}
              onClick={() => onSelect(n.id)}
              className="cursor-pointer"
            >
              <circle
                r={active ? 21 : 16}
                fill="#16181e"
                stroke={color}
                strokeWidth={active ? 3 : 2}
              />
              <text y={3} textAnchor="middle" fill={color} fontSize={9} fontWeight={600}>
                {n.kind.slice(0, 3).toUpperCase()}
              </text>
              <text
                x={n.lx}
                y={n.ly}
                textAnchor={n.anchor}
                fill={active ? '#ffffff' : '#dfd9cc'}
                fontSize={11}
                fontWeight={active ? 600 : 500}
              >
                {label}
              </text>
            </g>
          )
        })}
      </svg>
    </div>
  )
}
