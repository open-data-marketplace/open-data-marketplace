import { expect, test } from '@playwright/test'
import { mkdir, writeFile } from 'node:fs/promises'

const assetType = { id: 4, code: 'table', name: 'Table', icon: null }
const sourceSystem = {
  id: 3,
  code: 'warehouse',
  name: 'Customer warehouse',
  source_type: 'snowflake',
  environment: null,
  is_active: true,
}
const rootAsset = {
  id: 5,
  asset_type_id: 4,
  name: 'accounts',
  display_name: 'Customer accounts',
  description: 'Customer account records.',
  status: 'active',
  origin: 'discovered',
  source_system_id: 3,
  external_id: 'accounts',
  external_qualified_name: 'warehouse.analytics.accounts',
  external_url: null,
  metadata_json: null,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
  first_discovered_at: null,
  last_seen_at: null,
  metadata_updated_at: null,
  asset_type: assetType,
  source_system: sourceSystem,
  attributes: { items: [], missing_required_codes: [] },
  relationships: null,
  data_product: null,
}
const catalog = { id: 1, name: 'customer_analytics', display_name: 'Customer Analytics' }
const schema = { id: 2, name: 'bronze_crm', display_name: 'Bronze CRM' }
const makeNode = (
  id: number,
  name: string,
  direction: 'root' | 'upstream' | 'downstream',
  distance: number,
) => ({
  id,
  name,
  display_name: null,
  asset_type: assetType,
  status: 'active',
  source_system: sourceSystem,
  external_qualified_name: `warehouse.customer_analytics.bronze_crm.${name}`,
  catalog,
  schema,
  table: null,
  distance,
  direction,
})
const lineage = {
  root_asset_id: rootAsset.id,
  root_asset_type: 'table',
  root_asset: {
    id: rootAsset.id,
    name: rootAsset.name,
    display_name: rootAsset.display_name,
    asset_type: assetType,
    external_qualified_name: rootAsset.external_qualified_name,
  },
  level: 'table',
  direction: 'both',
  depth: 3,
  truncated: false,
  nodes: [
    makeNode(2, 'crm_accounts', 'upstream', 1),
    makeNode(5, 'accounts', 'root', 0),
    makeNode(8, 'account_summary', 'downstream', 1),
    makeNode(9, 'account_events', 'downstream', 1),
    makeNode(10, 'customer_dashboard', 'downstream', 2),
  ],
  edges: [
    {
      id: 11,
      source_asset_id: 2,
      target_asset_id: 5,
      relationship_type: 'data_flow',
      metadata: null,
    },
    {
      id: 12,
      source_asset_id: 5,
      target_asset_id: 8,
      relationship_type: 'data_flow',
      metadata: null,
    },
    {
      id: 13,
      source_asset_id: 5,
      target_asset_id: 9,
      relationship_type: 'data_flow',
      metadata: null,
    },
    {
      id: 14,
      source_asset_id: 8,
      target_asset_id: 10,
      relationship_type: 'data_flow',
      metadata: null,
    },
  ],
}

test('renders a compact, aligned lineage canvas and preserves graph inspection', async ({
  page,
}) => {
  const consoleErrors: string[] = []
  page.on('console', (message) => {
    if (message.type() === 'error') consoleErrors.push(message.text())
  })
  page.on('pageerror', (error) => consoleErrors.push(error.message))
  await page.setViewportSize({ width: 1536, height: 1024 })
  await page.route('**/api/**', async (route) => {
    const { pathname } = new URL(route.request().url())
    let body: unknown = {}
    if (pathname.startsWith('/api/assets/5/lineage')) {
      body = lineage
    } else if (pathname.startsWith('/api/assets/5/relationships')) {
      body = { items: [], total: 0 }
    }
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify(body),
    })
  })

  // Large graph layouts must run in a dedicated worker instead of blocking Marketplace interactions.
  const layoutWorker = page.waitForEvent('worker')
  await page.goto('/e2e/fixtures/technical-lineage.html')
  expect((await layoutWorker).url()).toContain('elk-worker.min.js')
  const canvas = page.getByTestId('technical-lineage-canvas')
  await expect(canvas.locator('.lineage-asset-card')).toHaveCount(5)
  // Physical Assets retain Data Asset identity while their glyphs show the table subtype.
  await expect(
    canvas.locator('[data-entity-type="data_asset"][data-entity-icon="table"]'),
  ).toHaveCount(5)
  await page.evaluate(() => document.fonts.ready)
  await page.addStyleTag({
    content: '* { animation: none !important; transition: none !important; }',
  })

  const flow = canvas.locator('.lineage-flow')
  const flowBounds = await flow.boundingBox()
  expect(flowBounds).not.toBeNull()
  const cards = await canvas.locator('.vue-flow__node').evaluateAll((elements) =>
    elements.map((element) => {
      const rect = element.getBoundingClientRect()
      return {
        assetId: Number(element.querySelector('[data-asset-id]')?.getAttribute('data-asset-id')),
        x: rect.x,
        y: rect.y,
        width: rect.width,
        height: rect.height,
      }
    }),
  )
  const lanes = await canvas.locator('.lineage-lane').evaluateAll((elements) =>
    elements.map((element) => {
      const rect = element.getBoundingClientRect()
      return { x: rect.x, width: rect.width, bottom: rect.bottom }
    }),
  )
  const columns = [...new Set(cards.map((card) => card.x))].sort((left, right) => left - right)
  const laneCenters = lanes.map((lane) => lane.x + lane.width / 2)
  const nodeCenters = columns.map(
    (columnX) => columnX + cards.find((card) => card.x === columnX)!.width / 2,
  )

  expect(cards.every((card) => card.width >= 172 && card.width <= 190)).toBe(true)
  expect(
    cards.every(
      (card) => card.x >= flowBounds!.x && card.x + card.width <= flowBounds!.x + flowBounds!.width,
    ),
  ).toBe(true)
  expect(
    cards.every(
      (card) =>
        card.y >= flowBounds!.y && card.y + card.height <= flowBounds!.y + flowBounds!.height,
    ),
  ).toBe(true)
  expect(cards.find((card) => card.assetId === 5)!.x).toBeLessThan(
    cards.find((card) => card.assetId === 8)!.x,
  )
  expect(cards.find((card) => card.assetId === 8)!.x).toBeLessThan(
    cards.find((card) => card.assetId === 10)!.x,
  )
  expect(
    Math.abs(
      cards.find((card) => card.assetId === 5)!.y - cards.find((card) => card.assetId === 8)!.y,
    ),
  ).toBeGreaterThan(20)
  expect(nodeCenters).toHaveLength(laneCenters.length)
  nodeCenters.forEach((center, index) =>
    expect(Math.abs(center - laneCenters[index])).toBeLessThan(3),
  )
  const firstNodeY = Math.min(...cards.map((card) => card.y))
  expect(firstNodeY - lanes[0].bottom).toBeGreaterThanOrEqual(24)
  expect(firstNodeY - lanes[0].bottom).toBeLessThanOrEqual(44)
  await expect(canvas.locator('[data-asset-id="5"]')).toHaveClass(/lineage-asset-card--focused/)
  await expect(canvas.getByText(/data flow/i)).toHaveCount(0)
  await expect(canvas.locator('.lineage-edge--muted')).toHaveCount(4)
  await expect(canvas.getByRole('heading', { name: 'Direct downstream' })).toBeVisible()
  await expect(canvas.getByRole('heading', { name: 'Downstream consumers' })).toBeVisible()

  await test.info().attach('technical-lineage-canvas', {
    body: await canvas.screenshot(),
    contentType: 'image/png',
  })
  await test.info().attach('technical-lineage-workspace', {
    body: await page.locator('.lineage-workspace').screenshot(),
    contentType: 'image/png',
  })

  // Reuse this topology to certify existing VueFlow geometry at the audited desktop widths.
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [2560, 1440],
  ]) {
    await page.setViewportSize({ width, height })
    await expect
      .poll(() =>
        canvas.evaluate((element) => {
          const area = element.querySelector('.lineage-flow')!.getBoundingClientRect()
          return [...element.querySelectorAll('.vue-flow__node')].every((node) => {
            const r = node.getBoundingClientRect()
            return (
              r.left >= area.left - 1 &&
              r.right <= area.right + 1 &&
              r.top >= area.top - 1 &&
              r.bottom <= area.bottom + 1
            )
          })
        }),
      )
      .toBe(true)
    const directory = process.env.E2E_ARTIFACT_DIR
    if (directory) {
      await mkdir(directory, { recursive: true })
      await page
        .locator('.lineage-workspace')
        .screenshot({ path: `${directory}/technical-lineage-${width}.png` })
      const geometry = await canvas.evaluate((element) => {
        const rect = (node: Element) => {
          const r = node.getBoundingClientRect()
          return { x: r.x, y: r.y, width: r.width, height: r.height }
        }
        return {
          viewport: { width: innerWidth, height: innerHeight },
          canvas: rect(element),
          nodes: [...element.querySelectorAll('.vue-flow__node')].map(rect),
          documentWidth: document.documentElement.scrollWidth,
        }
      })
      await writeFile(
        `${directory}/technical-lineage-${width}.json`,
        JSON.stringify(geometry, null, 2),
      )
    }
  }

  await canvas.locator('[data-asset-id="8"]').click()
  await expect(page.locator('#lineage-panel-details h3')).toHaveText('account_summary')
  await expect(canvas.locator('.lineage-edge--highlighted')).toHaveCount(1)
  await page.getByLabel('Search graph').fill('customer_dashboard')
  await expect(canvas.locator('.lineage-asset-card')).toHaveCount(1)
  await page.getByLabel('Search graph').fill('')
  await expect(canvas.locator('.lineage-asset-card')).toHaveCount(5)
  // Filtering preserves physical subtype glyphs as well as the shared Data Asset identity.
  await expect(
    canvas.locator('[data-entity-type="data_asset"][data-entity-icon="table"]'),
  ).toHaveCount(5)
  await page.setViewportSize({ width: 390, height: 844 })
  await expect
    .poll(() =>
      canvas.evaluate((element) => {
        const canvasBounds = element.getBoundingClientRect()
        const rootBounds = element
          .querySelector('[data-asset-id="5"]')!
          .closest('.vue-flow__node')!
          .getBoundingClientRect()
        return rootBounds.left >= canvasBounds.left && rootBounds.right <= canvasBounds.right
      }),
    )
    .toBe(true)
  const mobileGeometry = await canvas.evaluate((element) => {
    const flowBounds = element.querySelector('.lineage-flow')!.getBoundingClientRect()
    return {
      flowWidth: flowBounds.width,
      nodeCount: element.querySelectorAll('.vue-flow__node').length,
      scrollWidth: element.scrollWidth,
      clientWidth: element.clientWidth,
      detailsTop: element
        .closest('.lineage-layout')!
        .querySelector('.lineage-details')!
        .getBoundingClientRect().top,
      graphBottom: element.closest('.lineage-graph-panel')!.getBoundingClientRect().bottom,
    }
  })
  expect(mobileGeometry.clientWidth).toBeLessThanOrEqual(390)
  expect(mobileGeometry.scrollWidth).toBeGreaterThan(mobileGeometry.clientWidth)
  expect(mobileGeometry.flowWidth).toBeGreaterThan(mobileGeometry.clientWidth)
  expect(mobileGeometry.nodeCount).toBe(5)
  expect(mobileGeometry.detailsTop).toBe(mobileGeometry.graphBottom)
  await test.info().attach('technical-lineage-mobile', {
    body: await canvas.screenshot(),
    contentType: 'image/png',
  })
  await page.locator('html').evaluate((element) => element.setAttribute('data-theme', 'dark'))
  await test.info().attach('technical-lineage-mobile-dark', {
    body: await canvas.screenshot(),
    contentType: 'image/png',
  })
  expect(consoleErrors).toEqual([])
})

test('technical lineage retains distinct loading and empty states', async ({ page }) => {
  // A controlled delayed read does not create or remove any lineage records.
  let release!: () => void
  await page.route('**/api/**', async (route) => {
    if (route.request().url().includes('/assets/5/lineage')) {
      await new Promise<void>((resolve) => {
        release = resolve
      })
      return route.fulfill({ json: { ...lineage, nodes: [], edges: [] } })
    }
    return route.fulfill({ json: { items: [], total: 0 } })
  })
  await page.goto('/e2e/fixtures/technical-lineage.html')
  await expect(
    page.getByRole('status', { name: '' }).filter({ hasText: 'Loading technical lineage' }),
  ).toBeVisible()
  await expect.poll(() => typeof release).toBe('function')
  release()
  await expect(page.getByRole('heading', { name: 'No technical lineage recorded' })).toBeVisible()
  await expect(page.locator('.vue-flow__node')).toHaveCount(0)
})
