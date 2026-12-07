import { mount } from '@vue/test-utils'
import { zoomTransform } from 'd3-zoom'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import RelationshipGraphCanvas from './RelationshipGraphCanvas.vue'
import type { GraphDisplay } from './graphModel'

// A normal Collection-sized network must open with readable names before anyone presses Zoom in.
const network = (root = true): GraphDisplay => ({
  nodes: Array.from({ length: 22 }, (_, index) => ({
    key: `term:${index + 1}`,
    kind: 'term',
    termId: index + 1,
    conceptKind: 'business_term',
    label: `Customer relationship business concept ${index + 1}`,
    glossaryName: 'Customer',
    isRoot: root && index === 0,
    isExternalContext: false,
    expansion: 'complete',
    remaining: 0,
  })),
  hubs: [],
  segments: [],
})
let resize: () => void
let width = 800

beforeEach(() => {
  // Resize callbacks exercise the same initially-hidden/tab-revealed canvas contract as the browser.
  width = 800
  vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockImplementation(() => width)
  vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(380)
  vi.stubGlobal('matchMedia', () => ({ matches: true }))
  vi.stubGlobal(
    'ResizeObserver',
    class {
      constructor(callback: ResizeObserverCallback) {
        resize = () => callback([], this)
      }
      observe() {}
      unobserve() {}
      disconnect() {}
    },
  )
})
afterEach(() => {
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

// Keep each fixture independent so the force layout cannot retain positions across cases.
const createCanvas = (selectedTermId: number | null = 1, root = true) =>
  mount(RelationshipGraphCanvas, {
    props: {
      display: network(root),
      mode: root ? 'term_neighborhood' : 'glossary_model',
      selectedTermId,
      matchedTermIds: new Set<number>(),
    },
  })

it('opens a dense network at full label size around its root and keeps Fit all available', () => {
  const wrapper = createCanvas()
  const svg = wrapper.get<SVGSVGElement>('.relationship-graph__svg').element
  expect(zoomTransform(svg).k).toBe(1)
  expect(zoomTransform(svg).apply([0, 0])).toEqual([400, 190])
  wrapper.vm.fit()
  expect(zoomTransform(svg).k).toBeLessThan(1)
  wrapper.vm.readableView()
  expect(zoomTransform(svg).k).toBe(1)
  wrapper.unmount()
})

it('centres a selected glossary term, or a real first term when no selection exists', () => {
  // Glossary networks have no root: avoid opening onto empty space between disconnected terms.
  for (const selection of [17, null]) {
    const wrapper = createCanvas(selection, false)
    const svg = wrapper.get<SVGSVGElement>('.relationship-graph__svg').element
    const node = wrapper.get(`[data-term-id="${selection ?? 1}"]`)
    const coordinates =
      node
        .attributes('transform')
        ?.match(/-?[\d.]+/g)
        ?.map(Number) ?? []
    const centre = zoomTransform(svg).apply([coordinates[0], coordinates[1]])
    expect(centre[0]).toBeCloseTo(400)
    expect(centre[1]).toBeCloseTo(190)
    wrapper.unmount()
  }
})

it('retains the chosen automatic view on resize and preserves manual zoom afterwards', () => {
  const wrapper = createCanvas()
  const svg = wrapper.get<SVGSVGElement>('.relationship-graph__svg').element
  width = 320
  resize()
  expect(zoomTransform(svg).k).toBe(1)
  wrapper.vm.fit()
  resize()
  expect(zoomTransform(svg).k).toBeLessThan(1)
  wrapper.vm.zoomIn()
  const manual = zoomTransform(svg)
  width = 1000
  resize()
  expect(zoomTransform(svg)).toEqual(manual)
  wrapper.unmount()
})
