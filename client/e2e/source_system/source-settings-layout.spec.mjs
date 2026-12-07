import { test, expect } from '../fixtures/browser.mjs'
import { sourceScanHistoryFixture } from '../fixtures/sourceScanHistory.mjs'

const settingsUrl = '/#admin/technical-metadata/source-systems/42/settings'
const lineageScheduleUrl = '**/api/source-systems/42/lineage/schedule'
const savedSchedule = { source_system_id: 42, is_enabled: false, interval_minutes: 60 }

for (const [width, height] of [
  [390, 844],
  [768, 1024],
  [1440, 900],
  [1920, 1080],
]) {
  for (const theme of ['light', 'dark']) {
    test(`Unity Catalog Settings layout ${width} ${theme}`, async ({ page }, testInfo) => {
      // Use the same Source System for every theme and size so layout differences are visible.
      const pageErrors = []
      page.on('pageerror', (error) => pageErrors.push(error.message))
      await sourceScanHistoryFixture(page)
      await page.route(lineageScheduleUrl, (route) => route.fulfill({ json: savedSchedule }))
      await page.setViewportSize({ width, height })
      await page.emulateMedia({ colorScheme: theme })
      await page.goto('/#admin/technical-metadata/source-systems/42')
      const navigation = page.getByRole('navigation', { name: 'Source system sections' })
      const settings = navigation.getByRole('link', { name: 'Settings', exact: true })
      await expect(settings).toBeVisible()
      await expect(navigation.getByRole('link').last()).toHaveText('Settings')
      await settings.click()
      await expect(page).toHaveURL(/\/settings$/)
      await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
      const lineage = page.getByRole('region', { name: 'Lineage', exact: true })
      await expect(lineage.getByRole('button', { name: 'Run lineage' })).toBeDisabled()
      await expect(lineage.getByRole('switch')).toBeDisabled()
      await expect(lineage.getByText('No run scheduled')).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({ path: testInfo.outputPath('settings.png'), fullPage: true })

      const viewDetails = page.getByRole('button', { name: 'View details for General information' })
      await viewDetails.click()
      const drawer = page.getByRole('dialog', { name: 'General information' })
      await expect(drawer.getByText('Shared data ownership')).toBeVisible()
      await expect(drawer.getByRole('button', { name: 'Close details' })).toBeFocused()
      await page.screenshot({ path: testInfo.outputPath('general-information-drawer.png') })
      // Desktop permits light dismissal. Escape also works with a full-width drawer on mobile.
      if (width >= 1440) await page.mouse.click(10, height / 2)
      else await page.keyboard.press('Escape')
      await expect(drawer).toBeHidden()
      await expect(viewDetails).toBeFocused()
      expect(pageErrors).toEqual([])
    })
  }
}

test('lineage schedule exposes loading and retry, then saves independently', async ({ page }) => {
  // A recoverable schedule read must preserve access to provider actions and the saved interval.
  await sourceScanHistoryFixture(page)
  await page.route('**/api/source-systems/42/lineage-settings', (route) =>
    route.fulfill({
      json: { import_lineage: true, provider: 'native', capability: { supported: true } },
    }),
  )
  let reads = 0
  let release
  const pause = new Promise((resolve) => (release = resolve))
  await page.route(lineageScheduleUrl, async (route) => {
    if (route.request().method() === 'PUT') {
      expect(route.request().postDataJSON()).toEqual({ is_enabled: true, interval_minutes: 45 })
      await route.fulfill({ json: { ...savedSchedule, is_enabled: true, interval_minutes: 45 } })
    } else if (++reads === 1) {
      await pause
      await route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
    } else {
      await route.fulfill({ json: savedSchedule })
    }
  })
  await page.goto(settingsUrl)
  await expect(page.getByText('Loading lineage schedule…')).toBeVisible()
  release()
  await page.getByRole('button', { name: 'Retry lineage schedule' }).click()
  const toggle = page.getByRole('switch', { name: 'Enable automatic lineage extraction' })
  await expect(toggle).toBeEnabled()
  await toggle.check()
  await page.getByRole('spinbutton', { name: 'Lineage interval (minutes)' }).fill('45')
  await page.getByRole('button', { name: 'Save lineage schedule' }).click()
  await expect(page.getByText('Lineage schedule saved.')).toBeVisible()
  await expect(page.getByRole('button', { name: 'Test lineage' })).toBeEnabled()
  await page.getByRole('button', { name: 'Configure providers' }).click()
  await expect(page).toHaveURL(/\/edit$/)
})
