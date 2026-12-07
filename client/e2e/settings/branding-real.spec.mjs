import { test, expect } from '@playwright/test'
import { mkdir } from 'node:fs/promises'

// Opt in only against the disposable, seeded branding test installation described in docs/branding.md.
test.skip(
  process.env.BRANDING_REAL !== '1',
  'Requires disposable branding MySQL/API and fixture images',
)
const evidence = process.env.E2E_ARTIFACT_DIR ?? '../test-results/branding-evidence'

test('Default branding and saved alternate organization across the real application', async ({
  page,
  browser,
}) => {
  test.setTimeout(180000)
  await mkdir(evidence, { recursive: true })
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto('/')
  expect(
    (
      await page.request.post('/api/auth/login', {
        headers: { 'X-Marketplace-CSRF': '1' },
        data: { username: 'branding_admin', password: 'BrandingValidation123!' },
      })
    ).status(),
  ).toBe(200)
  // Make repeated runs deterministic only inside this explicitly disposable installation.
  const initial = await (await page.request.get('/api/admin/branding')).json()
  if (initial.current.preset !== 'orange') {
    expect(
      (
        await page.request.put('/api/admin/branding', {
          headers: { 'X-Marketplace-CSRF': '1' },
          data: { ...initial.defaults, revision: initial.current.revision },
        })
      ).status(),
    ).toBe(200)
  }
  await page.reload()
  const openSettings = async () => {
    await page.locator('.profile-menu summary').click()
    await page.getByRole('link', { name: 'Settings', exact: true }).click()
    await page.getByRole('button', { name: 'Branding & appearance', exact: true }).first().click()
    await page.getByLabel('Organization full name').waitFor()
  }
  const screenshot = async (name) => page.screenshot({ path: `${evidence}/${name}.png` })
  const baseline = {}
  for (const route of ['discover', 'products', 'use-cases', 'assets']) {
    await page.goto(`/#${route}`)
    await page.locator('h1').first().waitFor()
    await page.waitForTimeout(350)
    baseline[route] = await page
      .locator('.hero, section.entity-hero')
      .first()
      .evaluate((element) => ({
        image: getComputedStyle(element).backgroundImage,
        text: element.innerText,
      }))
    await screenshot(`default-${route}`)
  }
  await openSettings()
  await expect(
    page.getByRole('button', { name: 'Save changes', exact: true }).last(),
  ).toBeDisabled()
  await page.getByRole('tab', { name: 'Theme', exact: true }).click()
  await screenshot('default-settings-theme')
  await page.getByRole('button', { name: 'teal', exact: true }).click()
  expect(await page.evaluate(() => document.documentElement.dataset.brand)).toBe('orange')
  const saveButton = page.getByRole('button', { name: 'Save changes', exact: true }).last()
  expect(await saveButton.evaluate((e) => getComputedStyle(e).backgroundColor)).toBe(
    'rgb(204, 76, 0)',
  )
  await page.getByRole('button', { name: 'Discard changes', exact: true }).click()
  expect((await page.request.get('/api/branding/public')).ok()).toBeTruthy()
  await page.getByRole('tab', { name: 'Identity', exact: true }).click()
  await page.getByLabel('Organization full name').fill('Acme Research Organization')
  await page.getByLabel('Organization short name').fill('Acme')
  await page.getByLabel('Application name', { exact: true }).fill('Acme Data Exchange')
  await page.getByLabel('Browser title', { exact: true }).fill('Acme Data Exchange — Research')
  await page.getByLabel('Logo alternative text').fill('Acme research logo')
  await page.getByLabel('Upload or replace logo', { exact: true }).setInputFiles({
    name: 'unsafe.svg',
    mimeType: 'image/svg+xml',
    buffer: Buffer.from('<svg onload="alert(1)"/>'),
  })
  await expect(page.getByRole('alert')).toContainText('SVG')
  await page
    .getByLabel('Upload or replace logo', { exact: true })
    .setInputFiles('/tmp/branding-fixtures/logo.png')
  await expect(page.getByRole('alert')).toHaveCount(0)
  await page
    .getByLabel('Upload or replace favicon', { exact: true })
    .setInputFiles('/tmp/branding-fixtures/favicon.png')
  await page.getByRole('tab', { name: 'Landing page', exact: true }).click()
  await page.getByLabel('Hero headline', { exact: true }).fill('Discover research data at Acme')
  await page
    .getByLabel('Hero introduction', { exact: true })
    .fill('Find trusted research data for better decisions.')
  await page
    .getByLabel('Upload or replace hero', { exact: true })
    .setInputFiles('/tmp/branding-fixtures/hero.png')
  await page.getByRole('tab', { name: 'Theme', exact: true }).click()
  await page.getByRole('button', { name: 'teal', exact: true }).click()
  await screenshot('alternate-unsaved-preview')
  await saveButton.click()
  await expect(page.getByRole('status')).toContainText('Branding saved for everyone.')
  expect(await page.evaluate(() => document.documentElement.dataset.brand)).toBe('teal')
  await screenshot('alternate-settings-saved')
  await page.getByRole('button', { name: 'Reset to defaults', exact: true }).click()
  expect((await (await page.request.get('/api/branding/public')).json()).preset).toBe('teal')
  expect(await page.evaluate(() => document.documentElement.dataset.brand)).toBe('teal')
  await page.getByRole('button', { name: 'Discard changes', exact: true }).click()
  await page.getByRole('button', { name: 'Close settings' }).click()
  await page.goto('/#discover')
  await expect(page.locator('.brand-title')).toHaveText('Acme Data Exchange')
  await expect(page.locator('h1').first()).toHaveText('Discover research data at Acme')
  await expect(page).toHaveTitle('Acme Data Exchange — Research')
  expect(await page.locator('link[rel="icon"]').getAttribute('href')).toContain(
    '/api/branding/assets/',
  )
  await page.reload()
  await expect(page.locator('.brand-title')).toHaveText('Acme Data Exchange')
  const profile = await (await page.request.get('/api/branding/public')).json()
  expect((await page.request.get(`/api/branding/assets/${profile.logo}`)).status()).toBe(200)
  for (const route of ['discover', 'products', 'use-cases', 'assets']) {
    await page.goto(`/#${route}`)
    await page.locator('h1').first().waitFor()
    await page.waitForTimeout(350)
    if (route !== 'discover') {
      const current = await page
        .locator('.hero, section.entity-hero')
        .first()
        .evaluate((e) => ({ image: getComputedStyle(e).backgroundImage, text: e.innerText }))
      expect(current).toEqual(baseline[route])
    }
    expect(
      await page.evaluate(() =>
        getComputedStyle(document.documentElement).getPropertyValue('--action-bg').trim(),
      ),
    ).toBe('#0f766e')
    expect(
      await page.evaluate(() =>
        getComputedStyle(document.documentElement).getPropertyValue('--status-warning').trim(),
      ),
    ).toBe('#a96100')
    await screenshot(`alternate-${route}`)
  }
  await page.goto('/#users/1')
  await page.locator('h1').first().waitFor()
  await screenshot('alternate-user-detail')
  await page.goto('/#discover')
  await openSettings()
  for (const [width, height, theme] of [
    [1600, 1000, 'dark'],
    [768, 1024, 'light'],
    [390, 844, 'light'],
    [390, 844, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    await page.getByRole('tab', { name: 'Theme', exact: true }).click()
    const area = await page.locator('.branding-columns').boundingBox()
    expect(area.height).toBeGreaterThan(100)
    await screenshot(`alternate-settings-${width}-${theme}`)
  }
  await page.setViewportSize({ width: 1600, height: 1000 })
  await page.evaluate(() => (document.documentElement.dataset.theme = 'light'))
  await page.getByRole('tab', { name: 'Identity', exact: true }).click()
  await page.getByLabel('Organization full name').fill('Unsaved edit')
  await page.getByRole('button', { name: 'Close settings' }).click()
  await expect(page.getByRole('dialog').last()).toContainText('unsaved changes')
  await screenshot('alternate-unsaved-confirmation')
  // A fresh browser session renders saved public identity without relying on the editor's local state.
  const fresh = await browser.newContext()
  const publicPage = await fresh.newPage()
  await publicPage.goto(process.env.E2E_BASE_URL ?? 'http://127.0.0.1:8084')
  await expect(publicPage.locator('.brand-title')).toHaveText('Acme Data Exchange')
  await publicPage.screenshot({ path: `${evidence}/alternate-public-fresh.png` })
  await publicPage.goto(
    (process.env.E2E_BASE_URL ?? 'http://127.0.0.1:8084') + '/?auth_error=validation',
  )
  await publicPage.locator('#username').waitFor()
  await expect(publicPage.locator('.login-brand__name')).toHaveText('Acme Data Exchange')
  await expect(publicPage.locator('#auth-title')).toHaveText('Welcome to Acme Data Exchange')
  await publicPage.screenshot({ path: `${evidence}/alternate-login.png` })
  await fresh.close()
  // The real reader session cannot bypass administrator authorization with a direct request.
  const reader = await browser.newContext({
    baseURL: process.env.E2E_BASE_URL ?? 'http://127.0.0.1:8084',
  })
  expect(
    (
      await reader.request.post('/api/auth/login', {
        headers: { 'X-Marketplace-CSRF': '1' },
        data: { username: 'branding_reader', password: 'BrandingValidation123!' },
      })
    ).status(),
  ).toBe(200)
  expect(
    (
      await reader.request.put('/api/admin/branding', {
        headers: { 'X-Marketplace-CSRF': '1' },
        data: { revision: profile.revision },
      })
    ).status(),
  ).toBe(403)
  await reader.close()
  expect(errors).toEqual([])
})
