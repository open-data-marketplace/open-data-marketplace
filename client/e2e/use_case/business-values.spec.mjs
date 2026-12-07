import { readFile, mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'

// Exercise the real development application, API and database; only the SDK provider is deterministic.
test('Business Value API, reviewed proposals, CRUD and responsive screenshots', async ({
  page,
}) => {
  test.skip(
    !process.env.BUSINESS_VALUE_PREVIEW_CREDENTIALS,
    'Requires the isolated preview documented in docs/business-values.md',
  )
  test.setTimeout(120000)
  const credentials = JSON.parse(
    await readFile(process.env.BUSINESS_VALUE_PREVIEW_CREDENTIALS, 'utf8'),
  )
  const useCaseId = Number(process.env.BUSINESS_VALUE_PREVIEW_USE_CASE_ID)
  expect(useCaseId).toBeGreaterThan(0)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => {
    if (message.type() === 'error') errors.push(message.text())
  })
  const login = await page.request.post('/api/auth/login', {
    data: credentials,
    headers: { 'X-Marketplace-CSRF': '1' },
  })
  expect(login.ok(), await login.text()).toBe(true)
  const output = process.env.BUSINESS_VALUE_SCREENSHOT_DIR ?? '../docs/design'
  await mkdir(output, { recursive: true })
  await page.emulateMedia({ colorScheme: 'light' })
  await page.setViewportSize({ width: 1536, height: 1120 })
  await page.goto(`/#use-cases/${useCaseId}`)
  const card = page.getByRole('region', { name: 'Business value', exact: true })
  await expect(card.getByText('€350K/year', { exact: true })).toBeVisible()
  await expect(card.getByText('€90K (one-off)', { exact: true })).toBeVisible()
  await expect(card.getByText('Qualitative', { exact: true })).toBeVisible()
  await expect(card.locator('tbody tr')).toHaveCount(3)
  const related = page.getByRole('region', { name: 'Related information' })
  expect((await card.boundingBox()).y).toBeLessThan((await related.boundingBox()).y)
  await page.screenshot({
    path: `${output}/business-value-details.png`,
    fullPage: true,
    animations: 'disabled',
  })
  await card.getByRole('button', { name: 'Add value' }).click()
  const dialog = page.getByRole('dialog', { name: 'Business value', exact: true })
  await expect(dialog.getByRole('heading', { name: 'Current benefits (3)' })).toBeVisible()
  await dialog.locator('#bv-name').fill('Application rationalisation savings')
  await dialog.locator('#bv-estimated-value').fill('120000.00')
  await dialog.locator('#bv-category').click()
  await dialog.getByRole('option', { name: 'Cost reduction', exact: true }).click()
  await dialog.getByRole('radio', { name: 'Recurring', exact: true }).check()
  await dialog
    .locator('#bv-description')
    .fill('Avoid duplicated licensing and maintenance costs. Draft estimate for review.')
  await page.screenshot({ path: `${output}/business-value-popup.png`, animations: 'disabled' })
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(card.getByRole('button', { name: 'Add value' })).toBeFocused()
  await card.getByRole('button', { name: 'Propose with AI' }).click()
  await expect(dialog.locator('#bv-ai-prompt')).toBeFocused()
  await dialog.getByRole('button', { name: 'Suggest with AI', exact: true }).click()
  await expect(dialog.getByRole('button', { name: /Portfolio review time savings/ })).toBeVisible()
  const readValues = async () =>
    (await page.request.get(`/api/use-cases/${useCaseId}/business-values`)).json()
  expect((await readValues()).length).toBe(3)
  await dialog.getByRole('button', { name: /Portfolio review time savings/ }).click()
  await expect(dialog.locator('#bv-name')).toHaveValue('Portfolio review time savings')
  await expect(dialog.locator('#bv-estimated-value')).toHaveValue('1200.00')
  await expect(dialog.getByText('AI-assisted', { exact: true })).toBeVisible()
  await page.screenshot({
    path: `${output}/business-value-ai-suggestions.png`,
    animations: 'disabled',
  })
  // The selected suggestion is first persisted by this explicit footer action.
  await dialog.getByRole('button', { name: 'Add benefit', exact: true }).click()
  await expect(dialog.getByRole('heading', { name: 'Current benefits (4)' })).toBeVisible()
  expect(
    (await readValues()).find((value) => value.name === 'Portfolio review time savings').source,
  ).toBe('AI_GENERATED')
  async function remove(name) {
    // Inline confirmation avoids nested dialogs while retaining optimistic concurrency.
    await dialog.getByRole('button', { name: `Delete ${name}`, exact: true }).click()
    await dialog
      .getByRole('group', { name: 'Confirm benefit deletion' })
      .getByRole('button', { name: 'Delete benefit', exact: true })
      .click()
    await expect(dialog.getByRole('heading', { name: 'Current benefits (3)' })).toBeVisible()
  }
  await remove('Portfolio review time savings')
  await dialog.locator('#bv-name').fill('Improved team alignment')
  await dialog.getByRole('radio', { name: 'Qualitative', exact: true }).check()
  await expect(dialog.locator('#bv-estimated-value')).toHaveCount(0)
  await dialog.getByRole('button', { name: 'Add benefit', exact: true }).click()
  await expect(dialog.getByRole('heading', { name: 'Current benefits (4)' })).toBeVisible()
  await dialog.getByRole('button', { name: 'Edit Improved team alignment', exact: true }).click()
  await dialog.locator('#bv-name').fill('Improved collaboration')
  await dialog.getByRole('button', { name: 'Save changes', exact: true }).click()
  await expect(dialog.getByText('Improved collaboration', { exact: true })).toBeVisible()
  const edited = (await readValues()).find((value) => value.name === 'Improved collaboration')
  expect(edited.source).toBe('MANUAL')
  expect(edited.row_version).toBe(2)
  expect(edited.estimated_value).toBeNull()
  expect(edited.unit).toBeNull()
  expect(edited.recurrence_period).toBeNull()
  await remove('Improved collaboration')
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1536, 768, 390]) {
      await page.setViewportSize({ width, height: width === 390 ? 844 : 1120 })
      expect(await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      )
      expect(
        await dialog
          .locator('.bv-dialog__content')
          .evaluate((element) => element.scrollWidth <= element.clientWidth),
      ).toBe(true)
      if (process.env.BUSINESS_VALUE_EXTRA_SCREENSHOTS) {
        await mkdir(process.env.BUSINESS_VALUE_EXTRA_SCREENSHOTS, { recursive: true })
        await page.screenshot({
          path: `${process.env.BUSINESS_VALUE_EXTRA_SCREENSHOTS}/business-value-${theme}-${width}.png`,
          animations: 'disabled',
        })
      }
      await dialog.locator('#bv-name').fill('Reviewed benefit draft')
      await dialog.locator('#bv-name').focus()
      await page.keyboard.press('Tab')
      expect(await dialog.evaluate((element) => element.contains(document.activeElement))).toBe(
        true,
      )
      if (width === 390 && theme === 'light') {
        await dialog.locator('#bv-name').scrollIntoViewIfNeeded()
        await page.screenshot({
          path: `${output}/business-value-mobile.png`,
          animations: 'disabled',
        })
      }
    }
  }
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
  expect(errors).toEqual([])
})
