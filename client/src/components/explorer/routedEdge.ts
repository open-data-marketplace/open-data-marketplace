import type { ElkEdgeSection } from 'elkjs/lib/elk-api.js'

type EdgePoint = { x: number; y: number }

export function routedEdgeGeometry(sections: ElkEdgeSection[] | undefined, fallback: EdgePoint[]) {
  // Render ELK's actual routed segments rather than recalculating a default smooth-step path.
  const routes = sections?.length
    ? sections.map((section) => [
        section.startPoint,
        ...(section.bendPoints ?? []),
        section.endPoint,
      ])
    : [fallback]
  const path = routes
    .map((points) =>
      points.map((point, index) => `${index ? 'L' : 'M'} ${point.x} ${point.y}`).join(' '),
    )
    .join(' ')
  let labelPosition = fallback[0],
    longest = -1
  for (const points of routes) {
    for (let index = 1; index < points.length; index++) {
      const from = points[index - 1],
        to = points[index]
      // Prefer horizontal between-tier segments, keeping labels away from card handles.
      const score =
        Math.abs(to.x - from.x) + Math.abs(to.y - from.y) + (from.y === to.y ? 10000 : 0)
      if (score > longest) {
        longest = score
        labelPosition = { x: (from.x + to.x) / 2, y: (from.y + to.y) / 2 }
      }
    }
  }
  return { path, labelPosition }
}
