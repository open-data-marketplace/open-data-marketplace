import { test, expect } from '@playwright/test'
import { mkdir, writeFile, readFile } from 'node:fs/promises'
import { privateAccessMode } from '../fixtures/browser.mjs'

const output = process.env.E2E_ARTIFACT_DIR ?? '../test-results/external-apps-redesign'
const baseline = process.env.CAPTURE_EXTERNAL_APPS_BASELINE === '1'

async function openSettings(page, { large = false, qualityPublisher = false } = {}) {
  // Read the deployed catalogue while every application/credential mutation stays in an isolated browser fixture.
  const schema = await (await page.request.get('/api/openapi.json')).json()
  const catalogue = structuredClone(schema['x-application-permission-groups'])
  if (large)
    for (let group = 0; group < 8; group++)
      catalogue.push({
        code: `fixture-area-${group}`,
        label: `Additional governance area ${group + 1}`,
        permissions: ['read', 'write', 'publish', 'approve'].flatMap((action) =>
          Array.from({ length: 3 }, (_, index) => ({
            code: `fixture-${group}-${action}-${index}`,
            label: `Long ${action} capability for additional business evidence ${index + 1}`,
            description: 'Isolated visual fixture; never part of production authorization.',
            action,
            available: index !== 2,
            requires: [],
            operations: [{ method: 'GET', path: `/fixture-only/${group}/${action}/${index}` }],
          })),
        ),
      })
  const now = '2026-12-09T12:00:00'
  const token = {
    id: 7,
    token_prefix: 'fixture_prefix',
    created_by_id: 7,
    expires_at: null,
    revoked_at: null,
    created_at: now,
    updated_at: now,
  }
  let records = [
    {
      id: 40,
      name: 'Finance reporting integration',
      description: 'Read governed financial metadata for reporting.',
      domain_id: 2,
      enabled: true,
      api_permissions: qualityPublisher
        ? ['data_quality_result_publish']
        : [
            'asset_read',
            'asset_metadata_write',
            'data_product_get',
            'glossary_read',
            'domain_responsibility_read',
          ],
      access: 'data_product_publication',
      tokens: [token],
      created_at: now,
      updated_at: now,
    },
  ]
  let nextId = 41
  let nextToken = 8
  const writes = []
  await page.route('**/api/**', async (route) => {
    const request = route.request(),
      path = new URL(request.url()).pathname,
      method = request.method()
    if (path === '/api/openapi.json') return route.fulfill({ json: schema })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'alex',
          firstname: 'Alex',
          lastname: 'Example',
          email: 'alex@example.test',
          role: 'admin',
          roles_and_responsibilities: [],
        },
      })
    if (path === '/api/domains')
      return route.fulfill({
        json: [
          { id: 2, name: 'Finance', description: 'Finance', functional_owner_id: 7 },
          { id: 3, name: 'Customer service', description: 'Service', functional_owner_id: 7 },
        ],
      })
    if (path === '/api/admin/external-applications/permissions')
      return route.fulfill({ json: catalogue })
    const base = '/api/admin/external-applications'
    if (path === base && method === 'GET') return route.fulfill({ json: records })
    if (path.startsWith(base) && method !== 'GET') {
      writes.push({ method, path, body: request.postData() ? request.postDataJSON() : undefined })
      if (path === base && method === 'POST') {
        const record = {
          ...request.postDataJSON(),
          id: nextId++,
          access: 'data_product_publication',
          tokens: [],
          created_at: now,
          updated_at: now,
        }
        records.push(record)
        return route.fulfill({ status: 201, json: record })
      }
      const parts = path.slice(base.length + 1).split('/'),
        id = Number(parts[0]),
        record = records.find((item) => item.id === id)
      if (parts.length === 1 && method === 'PUT') {
        Object.assign(record, request.postDataJSON())
        return route.fulfill({ json: record })
      }
      if (parts.length === 1 && method === 'DELETE') {
        records = records.filter((item) => item.id !== id)
        return route.fulfill({ status: 204 })
      }
      if (parts[1] === 'tokens') {
        const existing = record.tokens.find((item) => item.id === Number(parts[2]))
        if ((parts.length === 2 || parts[3] === 'rotate') && method === 'POST') {
          if (existing) existing.revoked_at = now
          const fresh = {
            ...token,
            id: nextToken++,
            token_prefix: `fixture_${nextToken}`,
            revoked_at: null,
            expires_at: existing?.expires_at ?? request.postDataJSON()?.expires_at ?? null,
          }
          record.tokens.push(fresh)
          return route.fulfill({
            status: 201,
            json: { ...fresh, token: 'fixture-only-new-secret' },
          })
        }
        if (method === 'PATCH') {
          Object.assign(existing, request.postDataJSON())
          return route.fulfill({ json: existing })
        }
        if (parts[3] === 'expire') {
          existing.expires_at = '2020-01-01T00:00:00'
          return route.fulfill({ json: existing })
        }
        if (method === 'DELETE') {
          if (parts[3] === 'entry')
            record.tokens = record.tokens.filter((item) => item.id !== existing.id)
          else existing.revoked_at = now
          return route.fulfill({ status: 204 })
        }
      }
    }
    if (path === '/api/authorization/capabilities') return route.fulfill({ json: {} })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#discover')
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await page
    .getByRole('complementary', { name: 'Settings navigation' })
    .getByRole('button', { name: 'External apps', exact: true })
    .click()
  const panel = page.locator('section[aria-labelledby="external-applications-title"]')
  await expect(
    panel.getByRole('heading', { name: 'Register an external application', exact: true }),
  ).toBeVisible()
  return { panel, catalogue, writes, records: () => records }
}

// Capture the original geometry before changing any UI, then reuse identical viewports for the redesign.
test('External apps layout and configuration', async ({ page }) => {
  test.setTimeout(120000)
  await mkdir(output, { recursive: true })
  const state = await openSettings(page)
  const geometry = []
  for (const [width, height] of [
    [1920, 1080],
    [1600, 900],
    [1440, 900],
    [1280, 800],
    [900, 1100],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await state.panel.evaluate((element) => {
        element.scrollTop = 0
      })
      geometry.push(
        await page.evaluate(
          ({ width, height, theme }) => {
            const rect = (selector) => {
              const node = document.querySelector(selector)
              const box = node.getBoundingClientRect()
              return {
                x: box.x,
                y: box.y,
                width: box.width,
                height: box.height,
                scrollHeight: node.scrollHeight,
                clientHeight: node.clientHeight,
                scrollWidth: node.scrollWidth,
                clientWidth: node.clientWidth,
              }
            }
            return {
              width,
              height,
              theme,
              dialog: rect('dialog.server-settings'),
              sidebar: rect('.settings-sidebar'),
              content: rect('section[aria-labelledby="external-applications-title"]'),
              form: rect('section[aria-labelledby="external-applications-title"] form'),
            }
          },
          { width, height, theme },
        ),
      )
      await page.screenshot({
        path: `${output}/registration-${width}-${theme}.png`,
        animations: 'disabled',
      })
      if (!baseline && width === 390) {
        // The existing mobile navigation precedes the form; also inspect the form after ordinary scrolling.
        await state.panel
          .locator('#external-application-name')
          .evaluate((node) => node.scrollIntoView({ block: 'center' }))
        // Playwright can programmatically scroll an overflow-hidden ancestor; keep the unchanged Settings header in frame.
        await page.locator('dialog.server-settings').evaluate((node) => {
          node.scrollTop = 0
        })
        await page.screenshot({
          path: `${output}/registration-fields-${width}-${theme}.png`,
          animations: 'disabled',
        })
        await state.panel
          .getByRole('button', { name: 'Register application', exact: true })
          .scrollIntoViewIfNeeded()
        await page.screenshot({
          path: `${output}/registration-footer-${width}-${theme}.png`,
          animations: 'disabled',
        })
      }
    }
  }
  await page.setViewportSize({ width: 1600, height: 900 })
  await state.panel.getByRole('button', { name: 'Edit application', exact: true }).click()
  await expect(
    state.panel.getByRole('heading', { name: 'Edit external application', exact: true }),
  ).toBeVisible()
  await state.panel.evaluate((element) => {
    element.scrollTop = 0
  })
  await page.locator('dialog.server-settings').evaluate((node) => {
    node.scrollTop = 0
    node.querySelector('.settings-layout').scrollTop = 0
  })
  await page.screenshot({ path: `${output}/editing-1600.png`, animations: 'disabled' })
  await writeFile(`${output}/geometry.json`, JSON.stringify(geometry, null, 2))
  if (baseline) return
  const original = JSON.parse(
    await readFile('../test-results/external-apps-redesign/baseline/geometry.json', 'utf8'),
  )
  for (const measured of geometry) {
    const before = original.find(
      (entry) =>
        entry.width === measured.width &&
        entry.height === measured.height &&
        entry.theme === measured.theme,
    )
    expect(measured.dialog.width).toBe(before.dialog.width)
    expect(measured.dialog.height).toBe(before.dialog.height)
    expect(measured.sidebar.width).toBe(before.sidebar.width)
    expect(measured.content.scrollWidth).toBeLessThanOrEqual(measured.content.clientWidth)
    if (measured.width >= 1280) expect(measured.form.height).toBeLessThan(before.form.height * 0.65)
  }
})

async function enterDetails(page, panel, name) {
  // Use the ordinary controls rather than bypassing form validation or the domain selector.
  await panel.locator('#external-application-name').fill(name)
  await panel.locator('#external-application-description').fill('Governed reporting integration.')
  await panel.locator('#external-application-domain').click()
  await page.getByRole('option', { name: 'Finance', exact: true }).click()
}

test('selects application lineage writes explicitly with required reads', async ({ page }) => {
  // The live catalogue exposes the new write while presets and existing selections acquire no implicit grant.
  await mkdir(output, { recursive: true })
  const { panel, writes } = await openSettings(page)
  const write = panel.locator('input[value="lineage_write"]')
  await expect(write).toBeEnabled()
  await expect(write).not.toBeChecked()
  await panel.getByRole('button', { name: 'Catalogue reader', exact: true }).click()
  await expect(write).not.toBeChecked()
  await write.check()
  await expect(panel.locator('input[value="lineage_read"]')).toBeChecked()
  await expect(panel.locator('input[value="asset_read"]')).toBeChecked()
  await panel.getByRole('button', { name: 'View affected APIs for Lineage', exact: true }).click()
  const details = page.getByRole('dialog', { name: 'Lineage API access', exact: true })
  await expect(details).toContainText('/application/lineage/edges')
  await expect(details).toContainText('unassigned')
  await details.getByRole('button', { name: 'Done', exact: true }).click()
  for (const [width, height] of [
    [1600, 900],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await write.scrollIntoViewIfNeeded()
      // Reveal the Write checkbox beside the frozen business-area column on narrow screens.
      await write.evaluate((input) => {
        const scroller = input.closest('.capability-matrix__scroll')
        const heading = input.closest('tr').querySelector('th')
        const overlap =
          heading.getBoundingClientRect().right - input.getBoundingClientRect().left + 8
        if (overlap > 0) scroller.scrollLeft -= overlap
      })
      await write.click({ trial: true })
      await page.screenshot({ path: `${output}/lineage-write-${width}-${theme}.png` })
    }
  }
  expect(writes).toEqual([])
})

test('shows existing Quality Result publication under Publish without changing its grant', async ({
  page,
}) => {
  // Read the deployed classification and isolate the saved application's update from real registrations.
  await mkdir(output, { recursive: true })
  const { panel, writes } = await openSettings(page, { qualityPublisher: true })
  await panel
    .getByRole('article', { name: 'Finance reporting integration', exact: true })
    .getByRole('button', { name: 'Edit application', exact: true })
    .click()
  const matrix = panel.getByRole('region', { name: 'API permission matrix', exact: true })
  const row = matrix
    .getByRole('row')
    .filter({ has: page.getByRole('rowheader', { name: 'Data Quality', exact: true }) })
  const publisher = row.locator('input[value="data_quality_result_publish"]')
  await expect(
    row.getByRole('cell').nth(1).locator('input[value="data_quality_result_publish"]'),
  ).toHaveCount(0)
  await expect(
    row.getByRole('cell').nth(2).locator('input[value="data_quality_result_publish"]'),
  ).toBeChecked()
  await expect(publisher).toBeChecked()
  expect(writes).toEqual([])
  for (const [width, height] of [
    [1600, 900],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await publisher.scrollIntoViewIfNeeded()
      // Narrow matrices scroll horizontally; keep the checkbox clear of the frozen business-area column.
      await publisher.evaluate((input) => {
        const scroller = input.closest('.capability-matrix__scroll')
        const heading = input.closest('tr').querySelector('th')
        const overlap =
          heading.getBoundingClientRect().right - input.getBoundingClientRect().left + 8
        if (overlap > 0) scroller.scrollLeft -= overlap
      })
      await publisher.click({ trial: true })
      await page.screenshot({ path: `${output}/quality-publish-${width}-${theme}.png` })
    }
  }
  await panel.getByRole('button', { name: 'Save changes', exact: true }).click()
  expect(writes.at(-1).body.api_permissions).toEqual(['data_quality_result_publish'])
})

test('registers without grants and preserves saved configuration through presets and API inspection', async ({
  page,
}) => {
  test.skip(baseline, 'Baseline captures do not mutate fixture registrations')
  await mkdir(output, { recursive: true })
  const state = await openSettings(page)
  const { panel } = state
  await expect(panel.getByRole('button', { name: 'Custom', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  for (const checkbox of await panel.locator('input[name="api_permissions"]').all())
    await expect(checkbox).not.toBeChecked()
  await enterDetails(page, panel, 'Zero-grant integration')
  await panel.getByRole('button', { name: 'Register application', exact: true }).click()
  expect(state.writes.at(-1).body.api_permissions).toEqual([])
  await expect(panel.getByRole('article', { name: 'Zero-grant integration' })).toContainText(
    'No catalogue API permissions granted',
  )
  const saved = panel.getByRole('article', { name: 'Finance reporting integration', exact: true })
  const original = [...state.records()[0].api_permissions]
  await saved.getByRole('button', { name: 'Edit application', exact: true }).click()
  for (const code of original) await expect(panel.locator(`input[value="${code}"]`)).toBeChecked()
  expect(state.writes.filter((write) => write.method === 'PUT')).toHaveLength(0)
  await panel.getByRole('button', { name: 'Catalogue reader', exact: true }).click()
  await expect(panel.locator('input[value="data_product_publish"]')).not.toBeChecked()
  await expect(panel.locator('input[value="asset_metadata_write"]')).not.toBeChecked()
  await panel.locator('input[value="asset_metadata_write"]').check()
  await expect(panel.getByRole('button', { name: 'Custom', exact: true })).toHaveAttribute(
    'aria-pressed',
    'true',
  )
  const selection = await panel
    .locator('input[name="api_permissions"]:checked')
    .evaluateAll((nodes) => nodes.map((node) => node.value).sort())
  await panel.locator('#external-application-name').fill('Unsaved reporting name')
  const trigger = panel.getByRole('button', { name: 'View affected APIs for Assets', exact: true })
  await trigger.click()
  const details = page.getByRole('dialog', { name: 'Assets API access', exact: true })
  await expect(details).toBeVisible()
  const assetGroup = state.catalogue.find((group) => group.code === 'assets')
  for (const permission of assetGroup.permissions)
    for (const operation of permission.operations)
      await expect(details).toContainText(operation.path)
  await expect(details.getByRole('link', { name: 'Developer portal' })).toHaveAttribute(
    'target',
    '_blank',
  )
  await page.screenshot({ path: `${output}/affected-apis-1600-light.png`, animations: 'disabled' })
  // The shared dialog traps focus and remains within the viewport, including narrow dark-mode inspection.
  await details.getByRole('button', { name: 'Done', exact: true }).focus()
  await page.keyboard.press('Tab')
  await expect(
    details.getByRole('button', { name: 'Close Assets API access', exact: true }),
  ).toBeFocused()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  expect(await details.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true)
  await page.screenshot({ path: `${output}/affected-apis-390-dark.png`, animations: 'disabled' })
  await page.keyboard.press('Escape')
  await expect(details).not.toBeVisible()
  await expect(trigger).toBeFocused()
  await expect(panel.locator('#external-application-name')).toHaveValue('Unsaved reporting name')
  expect(
    await panel
      .locator('input[name="api_permissions"]:checked')
      .evaluateAll((nodes) => nodes.map((node) => node.value).sort()),
  ).toEqual(selection)
  await page.setViewportSize({ width: 1600, height: 900 })
  await panel.getByRole('button', { name: 'Save changes', exact: true }).click()
  expect(state.records().find((record) => record.id === 40).api_permissions).toEqual(selection)
  await panel
    .getByRole('article', { name: 'Unsaved reporting name', exact: true })
    .getByRole('button', { name: 'Edit application', exact: true })
    .click()
  for (const code of selection) await expect(panel.locator(`input[value="${code}"]`)).toBeChecked()
  await panel.locator('#external-application-name').fill('Do not save this')
  const updates = state.writes.length
  await panel.getByRole('button', { name: 'Cancel editing', exact: true }).click()
  await page.getByRole('button', { name: 'Discard changes', exact: true }).click()
  expect(state.writes).toHaveLength(updates)
  expect(state.records().find((record) => record.id === 40).name).toBe('Unsaved reporting name')
})

test('preserves enablement and the complete credential lifecycle', async ({ page }) => {
  test.skip(baseline, 'Baseline captures do not mutate fixture credentials')
  const state = await openSettings(page)
  const { panel } = state
  const card = panel.getByRole('article', { name: 'Finance reporting integration', exact: true })
  await card.getByRole('button', { name: 'Edit application', exact: true }).click()
  await panel.getByRole('switch', { name: 'Application enabled', exact: true }).uncheck()
  await panel.getByRole('button', { name: 'Save changes', exact: true }).click()
  expect(state.records()[0].enabled).toBe(false)
  await expect(card.getByRole('button', { name: 'Generate token', exact: true })).toBeDisabled()
  await card.getByRole('button', { name: 'Edit application', exact: true }).click()
  await panel.getByRole('switch', { name: 'Application enabled', exact: true }).check()
  await panel.getByRole('button', { name: 'Save changes', exact: true }).click()
  await card.getByRole('button', { name: 'Generate token', exact: true }).click()
  const editor = panel.locator('.settings-expiry-editor')
  await editor.locator('#application-token-lifetime').selectOption('permanent')
  await editor.getByRole('button', { name: 'Generate token', exact: true }).click()
  await expect(panel.locator('.settings-secret')).toContainText('fixture-only-new-secret')
  await expect(card).not.toContainText('fixture-only-new-secret')
  await panel.getByRole('button', { name: 'Dismiss token', exact: true }).click()
  const generated = card.locator('[aria-label="Token fixture_9"]')
  await generated.getByRole('button', { name: 'Change expiry', exact: true }).click()
  await editor.locator('#application-token-lifetime').selectOption('temporary')
  await editor.locator('#application-token-expiry').fill('2099-01-01T00:00')
  await editor.getByRole('button', { name: 'Save expiry', exact: true }).click()
  expect(state.writes.find((write) => write.method === 'PATCH').body.expires_at).toBe(
    new Date('2099-01-01T00:00').toISOString(),
  )
  await generated.getByRole('button', { name: 'Revoke token', exact: true }).click()
  await panel.getByRole('button', { name: 'Confirm revoke', exact: true }).click()
  await expect(generated).toContainText('Revoked')
  const original = card.locator('[aria-label="Token fixture_prefix"]')
  await original.getByRole('button', { name: 'Rotate token', exact: true }).click()
  await panel.getByRole('button', { name: 'Confirm rotate', exact: true }).click()
  await expect(original).toContainText('Revoked')
  await panel.getByRole('button', { name: 'Dismiss token', exact: true }).click()
  const rotated = card.locator('[aria-label="Token fixture_10"]')
  await rotated.getByRole('button', { name: 'Expire now', exact: true }).click()
  await panel.getByRole('button', { name: 'Confirm expire', exact: true }).click()
  await expect(rotated).toContainText('Expired')
  await rotated.getByRole('button', { name: 'Delete token entry', exact: true }).click()
  await panel.getByRole('button', { name: 'Confirm delete token', exact: true }).click()
  await expect(rotated).not.toBeVisible()
})

test('supports a larger future catalogue without dropping filtered selections', async ({
  page,
}) => {
  test.skip(baseline, 'Large catalogues are isolated redesign fixtures')
  await mkdir(output, { recursive: true })
  const { panel } = await openSettings(page, { large: true })
  await expect(panel.getByRole('columnheader', { name: 'Approve', exact: true })).toBeVisible()
  await expect(panel.locator('input[value="fixture-0-read-2"]')).toBeDisabled()
  await panel.locator('input[value="fixture-0-read-0"]').check()
  await panel
    .getByRole('searchbox', { name: 'Search API permissions', exact: true })
    .fill('Additional governance area 1')
  await panel.getByRole('checkbox', { name: 'Selected only', exact: true }).check()
  await expect(panel.locator('input[value="fixture-0-read-0"]')).toBeChecked()
  await expect(panel.getByRole('rowheader', { name: 'Assets', exact: true })).not.toBeVisible()
  await panel.getByRole('button', { name: 'Clear filters', exact: true }).click()
  await expect(panel.locator('input[value="fixture-0-read-0"]')).toBeChecked()
  await panel
    .getByRole('button', {
      name: 'View affected APIs for Additional governance area 1',
      exact: true,
    })
    .click()
  const details = page.getByRole('dialog', {
    name: 'Additional governance area 1 API access',
    exact: true,
  })
  await expect(details).toContainText('/fixture-only/0/read/0')
  await page.screenshot({ path: `${output}/large-catalogue-details.png`, animations: 'disabled' })
  await details.getByRole('button', { name: 'Done', exact: true }).click()
  for (const [width, height] of [
    [1600, 900],
    [900, 1100],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await panel
        .getByRole('button', {
          name: 'View affected APIs for Additional governance area 1',
          exact: true,
        })
        .scrollIntoViewIfNeeded()
      expect(await panel.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: `${output}/large-catalogue-${width}-${theme}.png`,
        animations: 'disabled',
      })
    }
  }
})

test('adapts to supported branding presets and keeps unrelated Settings unchanged', async ({
  page,
}) => {
  test.skip(baseline, 'Branding checks belong to the redesigned UI')
  const { panel } = await openSettings(page)
  await page.setViewportSize({ width: 1600, height: 900 })
  for (const brand of ['blue', 'orange', 'teal', 'purple', 'slate'])
    for (const theme of ['light', 'dark']) {
      await page.evaluate(
        ({ brand, theme }) => {
          document.documentElement.dataset.brand = brand
          document.documentElement.dataset.theme = theme
        },
        { brand, theme },
      )
      await panel.getByRole('button', { name: 'Catalogue reader', exact: true }).click()
      await panel.evaluate((element) => {
        element.scrollTop = 0
      })
      await page.screenshot({
        path: `${output}/branding-${brand}-${theme}.png`,
        animations: 'disabled',
      })
    }
  await page
    .getByRole('complementary', { name: 'Settings navigation' })
    .getByRole('button', { name: 'Overview', exact: true })
    .click()
  await page.getByRole('button', { name: 'Discard changes', exact: true }).click()
  await expect(
    page.getByRole('heading', { name: 'Welcome to Settings', exact: true }),
  ).toBeVisible()
  await page.screenshot({ path: `${output}/settings-overview.png`, animations: 'disabled' })
})

test('keeps keyboard-focused permissions above the footer and retains rejected registration input', async ({
  page,
}) => {
  test.skip(baseline, 'Regression coverage for the redesigned form')
  const { panel } = await openSettings(page)
  await enterDetails(page, panel, 'Retry registration')
  await panel.getByRole('searchbox', { name: 'Search API permissions', exact: true }).focus()
  let inspected = 0
  for (let step = 0; step < 100; step++) {
    // Ordinary Tab navigation must scroll each grant clear of the sticky actions without another vertical scroller.
    await page.keyboard.press('Tab')
    if (
      await panel
        .getByRole('button', { name: 'Register application', exact: true })
        .evaluate((node) => node === document.activeElement)
    )
      break
    const position = await panel.evaluate((node) => {
      const focused = document.activeElement
      if (!focused?.matches('input[name="api_permissions"]')) return null
      const box = focused.getBoundingClientRect()
      return {
        top: box.top,
        bottom: box.bottom,
        panelTop: node.getBoundingClientRect().top,
        footerTop: node.querySelector('.application-config__footer').getBoundingClientRect().top,
      }
    })
    if (position) {
      expect(position.top).toBeGreaterThanOrEqual(position.panelTop)
      expect(position.bottom).toBeLessThanOrEqual(position.footerTop)
      inspected++
    }
  }
  expect(inspected).toBeGreaterThan(15)
  await page.route('**/api/admin/external-applications', async (route) => {
    // Server validation failures retain the draft and remain visible without touching real registrations.
    if (route.request().method() === 'POST')
      return route.fulfill({ status: 422, json: { detail: 'Registration could not be saved.' } })
    return route.fallback()
  })
  await panel.getByRole('button', { name: 'Register application', exact: true }).click()
  await expect(panel.getByRole('alert')).toContainText('Registration could not be saved.')
  await expect(panel.locator('#external-application-name')).toHaveValue('Retry registration')
  await expect(panel.locator('#external-application-description')).toHaveValue(
    'Governed reporting integration.',
  )
  await panel.getByRole('alert').scrollIntoViewIfNeeded()
  await page.screenshot({ path: `${output}/registration-error.png`, animations: 'disabled' })
})
