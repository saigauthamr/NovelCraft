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
    const cx = 320
    const cy = 210
    const r = Math.min(165, 70 + nodes.length * 10)
    return nodes.map((n, i) => {
      const angle = (2 * Math.PI * i) / Math.max(1, nodes.length) - Math.PI / 2
      return {
        ...n,
        x: nodes.length === 1 ? cx : cx + r * Math.cos(angle),
        y: nodes.length === 1 ? cy : cy + r * Math.sin(angle),
      }
    })
  }, [nodes])

  const byId = useMemo(() => Object.fromEntries(positioned.map((n) => [n.id, n])), [positioned])

  if (nodes.length === 0) {
    return (
      <div className="flex h-[420px] items-center justify-center rounded-xl border border-[#242833] bg-[#12141a] text-sm text-[#7f8696]">
        No entities in Neo4j yet. Accept a scene or add an entity to populate the Story Bible graph.
      </div>
    )
  }

  return (
    <div className="overflow-hidden rounded-xl border border-[#242833] bg-[#101217]">
      <svg viewBox="0 0 640 420" className="h-[420px] w-full">
        {edges.map((e, idx) => {
          const a = byId[e.source]
          const b = byId[e.target]
          if (!a || !b) return null
          const mx = (a.x + b.x) / 2
          const my = (a.y + b.y) / 2
          return (
            <g key={`${e.source}-${e.target}-${idx}`}>
              <line x1={a.x} y1={a.y} x2={b.x} y2={b.y} stroke="#363c4c" strokeWidth={1.5} />
              <text x={mx} y={my - 4} textAnchor="middle" fill="#8b92a3" fontSize={9}>
                {e.type}
              </text>
            </g>
          )
        })}

        {positioned.map((n) => {
          const color = KIND_COLORS[n.kind] || '#94a3b8'
          const active = n.id === selectedId
          return (
            <g
              key={n.id}
              transform={`translate(${n.x}, ${n.y})`}
              onClick={() => onSelect(n.id)}
              className="cursor-pointer"
            >
              <circle
                r={active ? 22 : 17}
                fill="#16181e"
                stroke={color}
                strokeWidth={active ? 3 : 2}
              />
              <text y={3} textAnchor="middle" fill={color} fontSize={9} fontWeight={600}>
                {n.kind.slice(0, 3).toUpperCase()}
              </text>
              <text y={32} textAnchor="middle" fill="#eceae4" fontSize={11} fontWeight={500}>
                {n.label}
              </text>
            </g>
          )
        })}
      </svg>
    </div>
  )
}
