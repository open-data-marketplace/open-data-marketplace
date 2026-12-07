import { privateAccessMode } from '../fixtures/browser.mjs'
import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

// Welcome orientation and shortcuts share the same sections as the persistent Settings navigation.
test('opens on the settings overview and reaches every section across themes and viewports', async ({
  page,
}) => {
  const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/settings-overview-screenshots'
  await mkdir(directory, { recursive: true })
  const errors = []
  const methods = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    methods.push(route.request().method())
    if (path === '/api/branding/public')
      return route.fulfill({ json: { ...brandingDefaults, revision: 1 } })
    if (path === '/api/admin/branding')
      return route.fulfill({
        json: {
          current: { ...brandingDefaults, revision: 1 },
          defaults: brandingDefaults,
          updated_at: null,
          updated_by: null,
        },
      })
    if (path === '/api/auth/session')
      return route.fulfill({
        json: {
          id: 7,
          username: 'alex',
          firstname: 'Alex',
          lastname: 'Morgan',
          email: 'alex@example.test',
          role: 'admin',
          roles_and_responsibilities: [],
        },
      })
    if (path === '/api/admin/experience-scopes')
      return route.fulfill({
        json: { application: { settings: {}, version: 'fixture' }, domains: [] },
      })
    if (path === '/api/admin/domain-statistics')
      return route.fulfill({
        json: {
          checked_at: '2026-10-22T12:00:00Z',
          domains: [],
          totals: {
            users: 0,
            data_products: 0,
            use_cases: 0,
            glossaries: 0,
            business_terms: 0,
            data_use_contracts: 0,
          },
        },
      })
    if (path === '/api/admin/semantic-services')
      return route.fulfill({
        json: {
          checked_at: '2026-10-22T12:00:00Z',
          embedding_loaded_in_api: false,
          embedding: {
            state: 'not_configured',
            live: false,
            can_start: false,
            detail: 'No embedding configuration is present.',
          },
          indexing: {
            state: 'stopped',
            live: false,
            can_start: false,
            detail: 'No indexing worker is live.',
          },
          statistics: {
            data_products: 0,
            use_cases: 0,
            business_terms: 0,
            data_issues: 0,
            pending_jobs: 0,
            processing_jobs: 0,
            failed_jobs: 0,
          },
          active_model: null,
          model_revision: null,
          active_workers: 0,
          last_heartbeat_at: null,
          vector_store_ready: false,
        },
      })
    if (path === '/api/admin/audit-log/records')
      return route.fulfill({
        json: {
          filters: {},
          items: [],
          statistics: {
            event_count: 0,
            subjects_changed: 0,
            unique_actors: 0,
            latest_event_at: null,
          },
          next_cursor: null,
          snapshot: 'fixture',
          date_from: '2026-10-01T00:00:00Z',
          date_to: '2026-11-01T00:00:00Z',
        },
      })
    if (['/api/admin/audit-log', '/api/admin/mcp-log'].includes(path))
      return route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 100 } })
    if (path === '/api/authorization/capabilities') return route.fulfill({ json: {} })
    return route.fulfill({ json: [] })
  })
  await privateAccessMode(page)
  await page.goto('/#discover')
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  const dialog = page.getByRole('dialog', { name: 'Settings', exact: true })
  const nav = dialog.getByRole('complementary', { name: 'Settings navigation' })
  const overview = dialog.getByRole('region', { name: 'Welcome to Settings', exact: true })
  await expect(nav.getByRole('button', { name: 'Overview', exact: true })).toHaveAttribute(
    'aria-current',
    'page',
  )
  await expect(overview).toBeVisible()
  await expect(nav.getByRole('button', { name: 'Server settings', exact: true })).toHaveCount(0)
  await expect(
    overview.getByRole('group', { name: 'Settings sections' }).getByRole('button'),
  ).toHaveCount(9)
  // Every welcome shortcut opens its corresponding section and preserves the dialog.
  for (const label of [
    'Branding & appearance',
    'External agents',
    'External apps',
    'Semantic services',
    'Domain statistics',
    'Allow contributions',
    'Audit log',
    'Audit explorer',
    'MCP log',
  ]) {
    await overview.getByRole('button', { name: label, exact: true }).click()
    await expect(nav.getByRole('button', { name: label, exact: true })).toHaveAttribute(
      'aria-current',
      'page',
    )
    const region = label === 'Allow contributions' ? 'Domain feature scope' : label
    await expect(dialog.getByRole('region', { name: region, exact: true })).toBeVisible()
    await nav.getByRole('button', { name: 'Overview', exact: true }).click()
    await expect(overview).toBeVisible()
  }
  // Retain the reference's two-column directory on desktop and readable stacked cards on narrower screens.
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [1024, 1024],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await overview.evaluate((element) => {
        element.scrollTop = 0
      })
      const first = overview.getByRole('button', { name: 'External agents', exact: true })
      await first.hover()
      await first.press('Tab')
      await first.focus()
      expect(
        await first.evaluate((element) => getComputedStyle(element, '::after').outlineStyle),
      ).not.toBe('none')
      expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      expect(await overview.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      // Short labels share one row height; longer labels retain the same left-aligned text column.
      const navigation = await nav.locator('button').evaluateAll((buttons) =>
        buttons.map((button) => {
          const label = button.querySelector('span')
          const icon = button.querySelector('svg')
          return {
            height: button.getBoundingClientRect().height,
            labelHeight: label.getBoundingClientRect().height,
            labelLeft: label.getBoundingClientRect().left,
            iconLeft: icon.getBoundingClientRect().left,
            textAlign: getComputedStyle(button).textAlign,
          }
        }),
      )
      for (const item of navigation) {
        expect(item.height - item.labelHeight).toBeCloseTo(
          navigation[0].height - navigation[0].labelHeight,
          1,
        )
        expect(item.labelLeft).toBeCloseTo(navigation[0].labelLeft, 1)
        expect(item.iconLeft).toBeCloseTo(navigation[0].iconLeft, 1)
        expect(item.textAlign).toBe('left')
      }
      await overview.evaluate((element) => {
        element.scrollTop = 0
      })
      await page.screenshot({ path: `${directory}/settings-overview-${theme}-${width}.png` })
      await overview.getByRole('button', { name: 'MCP log', exact: true }).click()
      await expect(dialog.getByRole('region', { name: 'MCP log', exact: true })).toBeVisible()
      await nav.getByRole('button', { name: 'Overview', exact: true }).click()
    }
  }
  // The native dialog keeps keyboard focus inside and returns to its opener on close.
  await dialog.getByRole('button', { name: 'Close settings' }).focus()
  await page.keyboard.press('Shift+Tab')
  expect(await dialog.evaluate((element) => element.contains(document.activeElement))).toBe(true)
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
  await page.locator('summary[aria-label="alex\'s profile"]').click()
  await page.getByRole('link', { name: 'Settings', exact: true }).click()
  await expect(overview).toBeVisible()
  await dialog.getByRole('button', { name: 'Close settings' }).click()
  await expect(dialog).not.toBeVisible()
  expect(errors).toEqual([])
  expect(methods.every((method) => method === 'GET')).toBe(true)
})
