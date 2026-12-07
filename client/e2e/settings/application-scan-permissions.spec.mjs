import { mkdir } from 'node:fs/promises'
import { test, expect } from '@playwright/test'
import { privateAccessMode } from '../fixtures/browser.mjs'

test('configures independent application scanning grants across responsive themes', async ({
  page,
}) => {
  // This deterministic visual test exercises the actual Settings UI; backend authorization has separate MySQL coverage.
  const directory = process.env.E2E_ARTIFACT_DIR ?? '/tmp/application-scan-settings'
  await mkdir(directory, { recursive: true })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  let applications = []
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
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
          {
            id: 2,
            name: 'Scan acceptance domain',
            description: 'Isolated fixture',
            functional_owner_id: 7,
          },
        ],
      })
    if (path === '/api/admin/external-applications' && route.request().method() === 'GET')
      return route.fulfill({ json: applications })
    if (path === '/api/admin/external-applications' && route.request().method() === 'POST') {
      const input = route.request().postDataJSON()
      const saved = {
        ...input,
        id: 41,
        access: 'data_product_publication',
        tokens: [],
        created_at: '2026-11-10T12:00:00',
        updated_at: '2026-11-10T12:00:00',
      }
      applications = [saved]
      return route.fulfill({ status: 201, json: saved })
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
  const grants = panel.getByRole('group', { name: 'Catalog scanning permissions' })
  await expect(grants.getByRole('checkbox')).toHaveCount(3)
  for (const checkbox of await grants.getByRole('checkbox').all())
    await expect(checkbox).not.toBeChecked()
  await page.locator('#external-application-name').fill('Isolated scan acceptance pipeline')
  await page
    .locator('#external-application-description')
    .fill('Scan authorized metadata before validating a Product declaration.')
  await page.locator('#external-application-domain').click()
  await page.getByRole('option', { name: 'Scan acceptance domain', exact: true }).click()
  await grants.getByRole('checkbox', { name: 'Read authorized catalog scope' }).check()
  await grants.getByRole('checkbox', { name: 'Submit catalog scans' }).focus()
  await page.keyboard.press('Space')
  await grants.getByRole('checkbox', { name: 'Read own scan job status' }).check()
  await panel.getByRole('button', { name: 'Create application', exact: true }).click()
  await expect(panel.getByRole('article')).toContainText(
    'Read authorized catalog scope, Submit catalog scans, Read own scan job status',
  )
  expect(applications[0].scan_permissions).toEqual([
    'catalog_scan_scope_read',
    'catalog_scan_submit',
    'catalog_scan_job_read',
  ])
  await panel.getByRole('button', { name: 'Edit application', exact: true }).click()
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [900, 1100],
    [390, 844],
  ]) {
    for (const theme of ['light', 'dark']) {
      await page.setViewportSize({ width, height })
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await grants.scrollIntoViewIfNeeded()
      await expect(grants.getByRole('checkbox', { name: 'Submit catalog scans' })).toBeChecked()
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
      ).toBe(true)
      await page.screenshot({
        path: `${directory}/permissions-${width}-${theme}.png`,
        animations: 'disabled',
      })
    }
  }
  expect(errors).toEqual([])
})
