import { describe, expect, it } from 'vitest'
import { routedEdgeGeometry } from './routedEdge'

describe('Explorer routed edges', () => {
  it('renders supplied ELK bend points and keeps the label on the between-tier segment', () => {
    // The route must not be replaced by Vue Flow's default edge geometry.
    const geometry = routedEdgeGeometry(
      [
        {
          id: 'route',
          startPoint: { x: 20, y: 200 },
          bendPoints: [
            { x: 20, y: 150 },
            { x: 200, y: 150 },
          ],
          endPoint: { x: 200, y: 100 },
        },
      ],
      [{ x: 0, y: 0 }],
    )
    expect(geometry.path).toBe('M 20 200 L 20 150 L 200 150 L 200 100')
    expect(geometry.labelPosition).toEqual({ x: 110, y: 150 })
  })
})
