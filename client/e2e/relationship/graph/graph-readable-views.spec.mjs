import { mkdir } from 'node:fs/promises'
import { test, expect } from '../../fixtures/browser.mjs'
import {
  diagramAttribute,
  diagramFixture,
  diagramRelationship,
} from '../../../src/components/logical_data_model/logicalDiagramFixtures.ts'
import brandingDefaults from '../../../src/services/generated/branding_defaults.json' with { type: 'json' }

const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/marketplace-readable-graphs'
const user = {
  id: 1,
  username: 'reader',
  firstname: 'Catalogue',
  lastname: 'Reader',
  email: 'reader@example.test',
  role: 'admin',
  is_disabled: false,
  roles_and_responsibilities: [],
}

function populatedDiagram(modelId) {
  // Match the reported eight-Entity datasets, with 59 or 67 readable Attribute rows.
  const diagram = diagramFixture(modelId)
  const attributeCount = modelId === 1 ? 59 : 67
  diagram.nodes = Array.from({ length: 8 }, (_, index) => ({
    ...diagram.nodes[0],
    id: `entity:${index + 1}`,
    logical_entity_id: index + 1,
    name: `Entity ${index + 1}`,
    code: `ENTITY_${index + 1}`,
    ordinal: index,
    attributes: Array.from(
      { length: Math.floor(attributeCount / 8) + (index < attributeCount % 8 ? 1 : 0) },
      (_, row) => diagramAttribute(index * 100 + row + 1, `Business attribute ${row + 1}`),
    ),
  }))
  diagram.edges = diagram.nodes.slice(1).map((node, index) =>
    diagramRelationship({
      id: `relationship:${index + 1}`,
      logical_relationship_id: index + 1,
      source_node_id: diagram.nodes[index].id,
      target_node_id: node.id,
      source_handle: null,
      target_handle: null,
      source_attribute: null,
      target_attribute: null,
    }),
  )
  diagram.summary = {
    ...diagram.summary,
    model_entity_count: 8,
    model_attribute_count: attributeCount,
    node_count: 8,
    returned_attribute_count: attributeCount,
    edge_count: 7,
  }
  if (modelId === 9) {
    // Catalogue order need not begin with the leftmost Entity in the relationship topology.
    const [account] = diagram.nodes.splice(3, 1)
    account.name = 'Bank Account'
    diagram.nodes.unshift(account)
  }
  return diagram
}

async function catalogue(page) {
  // Exercise the actual layout workers and Vue Flow transforms without writing catalogue data.
  const domains = Array.from({ length: 10 }, (_, index) => ({
    id: index + 1,
    name: `Application domain ${String(index + 1).padStart(2, '0')}`,
    description: 'Applications supporting this business activity.',
    application_domain_owner_id: 1,
    parent_application_domain_id: null,
    source_system_count: 1,
  }))
  const sources = domains.map((domain) => ({
    id: domain.id,
    code: `SOURCE_${domain.id}`,
    name: `Source for ${domain.name}`,
    source_type: 'mysql',
    is_active: true,
    application_domain_id: domain.id,
    application_domain_name: domain.name,
    data_domain_id: null,
    data_domain_name: null,
    application_owner_id: null,
    asset_count: 0,
  }))
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api/public/', '/api/')
    if (path === '/api/branding/public')
      return route.fulfill({ json: { ...brandingDefaults, revision: 1 } })
    if (path === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'public', authentication_enabled: true, registration_enabled: true },
      })
    if (path === '/api/auth/session') return route.fulfill({ json: user })
    if (path === '/api/application-domains' || path === '/api/admin/application-domains')
      return route.fulfill({ json: domains })
    if (path === '/api/users/identities') return route.fulfill({ json: [user] })
    if (path === '/api/source-systems')
      return route.fulfill({ json: { items: sources, total: sources.length } })
    if (path.includes('/authorization/capabilities'))
      return route.fulfill({
        json: { resource_type: 'platform_administration', manage: true, edit: true, create: true },
      })
    const model = path.match(/^\/api\/logical-data-models\/(1|4|9)\/diagram$/)
    if (model) return route.fulfill({ json: populatedDiagram(Number(model[1])) })
    return route.fulfill({ json: [] })
  })
}

async function scale(canvas) {
  // Measure the screen transform, since nominal CSS font sizes alone missed the original defect.
  return canvas
    .locator('.vue-flow__transformationpane')
    .evaluate((element) => new DOMMatrix(getComputedStyle(element).transform).a)
}

for (const [width, height] of [
  [1440, 900],
  [1920, 1080],
  [768, 1024],
  [390, 844],
]) {
  for (const theme of ['light', 'dark']) {
    test(`diagram entry starts at the graph origin at ${width} ${theme}`, async ({
      page,
    }, testInfo) => {
      // Opening a middle Entity first must not clip the preceding cards or their connections.
      await page.setViewportSize({ width, height })
      await page.addInitScript(
        (value) => localStorage.setItem('marketplace-appearance', value),
        theme,
      )
      await catalogue(page)
      await page.goto('/#logical-data-models/9/diagram')
      const canvas = page.locator('.logical-diagram-canvas')
      const readable = page.getByRole('button', { name: 'Readable view', exact: true })
      await expect(readable).toBeEnabled()
      const assertOrigin = async () => {
        const viewport = await canvas.boundingBox()
        const caption = await canvas.locator('.logical-diagram-canvas__caption').boundingBox()
        const cards = await canvas.locator('.logical-entity-node').evaluateAll((elements) =>
          elements.map((element) => {
            const box = element.getBoundingClientRect()
            return { left: box.left, top: box.top }
          }),
        )
        expect(Math.min(...cards.map((card) => card.left))).toBeGreaterThanOrEqual(viewport.x + 16)
        expect(Math.min(...cards.map((card) => card.top))).toBeGreaterThanOrEqual(
          caption.y + caption.height + 16,
        )
        expect(await scale(canvas)).toBe(1)
      }
      await page.screenshot({
        path: testInfo.outputPath(`initial-${width}-${theme}.png`),
        fullPage: true,
      })
      await assertOrigin()
      await page.getByRole('button', { name: 'Fit to view', exact: true }).click()
      await expect.poll(() => scale(canvas)).toBeLessThan(1)
      await readable.click()
      await assertOrigin()
      await page.reload()
      await expect(readable).toBeEnabled()
      await assertOrigin()
    })
  }
}

for (const [width, height] of [
  [1440, 900],
  [1920, 1080],
  [2560, 1440],
  [768, 1024],
  [390, 844],
]) {
  for (const theme of ['light', 'dark']) {
    for (const route of [
      'application-domains',
      'admin/application-domains',
      'logical-data-models/1/diagram',
      'logical-data-models/4/diagram',
    ]) {
      test(`readable graph ${route} at ${width} ${theme}`, async ({ page }) => {
        await page.setViewportSize({ width, height })
        await page.emulateMedia({ colorScheme: theme, reducedMotion: 'reduce' })
        await page.addInitScript(
          (value) => localStorage.setItem('marketplace-appearance', value),
          theme,
        )
        await catalogue(page)
        const errors = []
        page.on('pageerror', (error) => errors.push(error.message))
        await page.goto(`/#${route}`)
        const logical = route.startsWith('logical-')
        const canvas = page.locator(
          logical ? '.logical-diagram-canvas' : '.application-domain-explorer__canvas',
        )
        await expect(canvas).toBeVisible()
        if (logical)
          await expect(page.getByRole('button', { name: 'Fit to view', exact: true })).toBeEnabled()
        else await expect(page.getByText('Arranging hierarchy...', { exact: true })).toHaveCount(0)
        await expect.poll(() => scale(canvas)).toBe(1)
        const label = canvas
          .locator(logical ? '.logical-entity-node__name' : '.application-domain-node__copy strong')
          .first()
        await expect(label).toBeVisible()
        expect(
          await label.evaluate((element) => parseFloat(getComputedStyle(element).fontSize)),
        ).toBeGreaterThanOrEqual(13)
        const card = canvas
          .locator(logical ? '.logical-entity-node__header' : '.application-domain-node')
          .first()
        const box = await card.boundingBox()
        const viewport = await canvas.boundingBox()
        expect(box.x + box.width / 2).toBeGreaterThan(viewport.x)
        expect(box.x + box.width / 2).toBeLessThan(viewport.x + viewport.width)
        expect(box.y).toBeGreaterThanOrEqual(viewport.y)
        expect(box.y).toBeLessThan(viewport.y + viewport.height)
        if (logical) {
          const caption = await canvas.locator('.logical-diagram-canvas__caption').boundingBox()
          expect(box.y).toBeGreaterThanOrEqual(caption.y + caption.height)
        }
        await mkdir(directory, { recursive: true })
        await page.screenshot({
          path: `${directory}/${route.replaceAll('/', '-')}-${width}-${theme}.png`,
          fullPage: true,
        })

        // Fit all can shrink the network; a keyboard-operated Readable view restores full-size text.
        await page
          .getByRole('button', { name: logical ? 'Fit to view' : 'Fit map to screen', exact: true })
          .click()
        await expect.poll(() => scale(canvas)).toBeLessThan(1)
        await expect
          .poll(() =>
            canvas.evaluate((element, logical) => {
              const viewport = element.getBoundingClientRect()
              return [
                ...element.querySelectorAll(
                  logical ? '.logical-entity-node' : '.application-domain-node',
                ),
              ].every((card) => {
                const box = card.getBoundingClientRect()
                return (
                  box.left >= viewport.left - 1 &&
                  box.right <= viewport.right + 1 &&
                  box.top >= viewport.top - 1 &&
                  box.bottom <= viewport.bottom + 1
                )
              })
            }, logical),
          )
          .toBe(true)
        const readable = page.getByRole('button', { name: 'Readable view', exact: true })
        await readable.focus()
        await readable.press('Enter')
        await expect.poll(() => scale(canvas)).toBe(1)
        await expect(readable).toBeFocused()
        // Dragging the background still pans the readable focus without changing its label scale.
        await canvas.scrollIntoViewIfNeeded()
        const panBox = await canvas.boundingBox()
        const pane = canvas.locator('.vue-flow__transformationpane')
        const beforePan = await pane.getAttribute('style')
        await page.mouse.move(panBox.x + 8, panBox.y + panBox.height / 2)
        await page.mouse.down()
        await page.mouse.move(panBox.x + 48, panBox.y + panBox.height / 2 + 20, { steps: 4 })
        await page.mouse.up()
        await expect(pane).not.toHaveAttribute('style', beforePan)
        expect(await scale(canvas)).toBe(1)
        await page.getByRole('button', { name: 'Zoom out', exact: true }).click()
        await expect.poll(() => scale(canvas)).toBeLessThan(1)
        await page.getByRole('button', { name: 'Zoom in', exact: true }).click()
        await expect.poll(() => scale(canvas)).toBe(1)
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        expect(
          await page
            .locator('.marketplace-page-container')
            .first()
            .evaluate((element) => element.getBoundingClientRect().width),
        ).toBeLessThanOrEqual(1680)
        expect(errors).toEqual([])
      })
    }
  }
}
