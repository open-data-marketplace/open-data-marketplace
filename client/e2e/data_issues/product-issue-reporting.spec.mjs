import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { buttonContrasts } from '../fixtures/button-contrast.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

async function setup(page, candidateCount = 1, reference = 'DI-BROWSER-CONFIRMED') {
  // Catalogue recordings isolate failures; database-backed API tests verify real persistence separately.
  await uxCatalogue(page)
  const submissions = []
  let fail = false,
    hold = false,
    release
  const people = [
    {
      id: 122,
      name: 'Emma van Dijk',
      role: 'Product owner, Data steward',
      domain_kind: 'data_product',
      contexts: ['Product owner · Customer Master', 'Data steward · Customer'],
      suggested: true,
    },
  ]
  // A full candidate page exercises the same overflow users encounter in larger Domains.
  people.push(
    ...Array.from({ length: candidateCount - 1 }, (_, index) => ({
      id: 200 + index,
      name: `Candidate ${String(index + 2).padStart(2, '0')}`,
      role: 'Data steward',
      domain_kind: 'data_domain',
      contexts: ['Data steward · Customer'],
      suggested: false,
    })),
  )
  await page.route('**/api/data-issues**', async (route) => {
    if (route.request().method() === 'GET') {
      const query = new URL(route.request().url()).searchParams.get('search') ?? ''
      return route.fulfill({ json: !query || /emma|steward/i.test(query) ? people : [] })
    }
    submissions.push(route.request().postDataJSON())
    if (hold)
      await new Promise((resolve) => {
        release = resolve
      })
    return route.fulfill({
      status: fail ? 503 : 201,
      json: fail
        ? { detail: 'Reporting is temporarily unavailable. Try again.' }
        : { id: 72, reference, data_domain: { id: 11, name: 'Customer' } },
    })
  })
  await page.goto('/#products/1')
  await expect(page.getByRole('button', { name: 'Actions' })).toBeVisible()
  return {
    submissions,
    fail: (value) => {
      fail = value
    },
    hold: (value) => {
      hold = value
    },
    release: () => release?.(),
  }
}
async function open(page) {
  // Native modal focus starts at the first required field.
  await page.getByRole('button', { name: 'Actions' }).click()
  await page.getByTestId('report-product-issue').click()
  await expect(page.getByRole('dialog', { name: 'Report an issue' })).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'What is wrong?' })).toBeFocused()
}
async function fill(page) {
  // Meaningful prose exercises the same input mapping as manual reporting.
  await page.getByRole('textbox', { name: 'What is wrong?' }).fill('Required dataset is missing')
  await page
    .getByRole('textbox', { name: 'Describe the issue' })
    .fill('The renewal dataset is missing from this product.')
}

async function resetAssigneeScroll(list) {
  // Paint the reset before grabbing the native thumb, whose position updates outside the DOM.
  await list.evaluate(async (element) => {
    element.scrollTop = 0
    await new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve)))
  })
  await expect.poll(() => list.evaluate((element) => element.scrollTop)).toBe(0)
}

async function completeNativeScroll(list, gesture) {
  // Native track clicks animate after returning; finish them before resetting or grabbing the thumb.
  await list.evaluate((element) => {
    element.dataset.scrollState = 'scrolling'
    element.addEventListener(
      'scrollend',
      () => {
        element.dataset.scrollState = 'idle'
      },
      { once: true },
    )
  })
  await gesture()
  await expect(list).toHaveAttribute('data-scroll-state', 'idle')
}

test('validates, retains failures, confirms, resets and coalesces duplicate clicks', async ({
  page,
}) => {
  const flow = await setup(page)
  await open(page)
  await expect(page.locator('.issue-context')).toContainText('Customer')
  await page.getByTestId('submit-product-issue').click()
  await expect(page.locator('.issue-field-error')).toHaveCount(2)
  expect(flow.submissions).toHaveLength(0)
  await fill(page)
  flow.fail(true)
  await page.getByTestId('submit-product-issue').click()
  await expect(
    page
      .getByRole('dialog', { name: 'Report an issue' })
      .getByRole('alert')
      .filter({ hasText: 'temporarily unavailable' }),
  ).toBeVisible()
  await expect(page.getByRole('textbox', { name: 'What is wrong?' })).toHaveValue(
    'Required dataset is missing',
  )
  flow.fail(false)
  flow.hold(true)
  await page.getByTestId('submit-product-issue').dblclick()
  await expect(page.getByTestId('submit-product-issue')).toBeDisabled()
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: 'Report an issue' })).toBeVisible()
  await expect.poll(() => flow.submissions.length).toBe(2)
  flow.release()
  await expect(page.getByRole('dialog', { name: 'Report an issue' })).toHaveCount(0)
  await expect(page.getByRole('status').filter({ hasText: 'DI-BROWSER-CONFIRMED' })).toContainText(
    'Customer triage',
  )
  expect(flow.submissions[1]).toMatchObject({
    category: null,
    suggested_assignee_id: null,
    subjects: [{ subject_type: 'data_product', subject_id: 1, role: 'PRIMARY' }],
  })
  await expect(page.getByRole('button', { name: 'Actions' })).toBeFocused()
  await page.getByRole('button', { name: 'Dismiss issue confirmation' }).click()
  await expect(page.locator('.issue-report-confirmation')).toHaveCount(0)
  await open(page)
  await expect(page.getByRole('textbox', { name: 'What is wrong?' })).toHaveValue('')
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: 'Report an issue' })).toHaveCount(0)
})

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1440, 900, 'dark'],
  [1920, 1080, 'light'],
  [768, 1024, 'dark'],
  [390, 844, 'light'],
  [390, 844, 'dark'],
]) {
  test(`layout and keyboard ${width} ${theme}`, async ({ page }, testInfo) => {
    const evidence = testInfo.outputPath()
    await mkdir(evidence, { recursive: true })
    const reference = 'DI-6CD3C9F421B345329C3B24B0515BA573'
    const flow = await setup(page, 1, reference)
    await page.setViewportSize({ width, height })
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await page.screenshot({ path: `${evidence}/header-${width}-${theme}.png` })
    await open(page)
    // Verify the existing darker Orange theme token against actual computed foreground and surface colors.
    const submit = page.getByTestId('submit-product-issue')
    const contrasts = await buttonContrasts(page, '[data-testid="submit-product-issue"]')
    expect(contrasts[0].ratio).toBeGreaterThanOrEqual(4.5)
    await submit.hover()
    expect(
      (await buttonContrasts(page, '[data-testid="submit-product-issue"]'))[0].ratio,
    ).toBeGreaterThanOrEqual(4.5)
    await submit.focus()
    await page.keyboard.press('Tab')
    expect(
      await page
        .locator('.issue-report-dialog')
        .evaluate((dialog) => dialog.contains(document.activeElement)),
    ).toBe(true)
    await page.getByRole('textbox', { name: 'What is wrong?' }).focus()
    await page.screenshot({ path: `${evidence}/modal-${width}-${theme}.png` })
    expect((await page.getByTestId('submit-product-issue').boundingBox()).y).toBeLessThan(height)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.getByRole('combobox', { name: 'Suggested assignee' }).click()
    await page.clock.runFor(300)
    await expect(page.getByRole('option', { name: /Emma van Dijk/ })).toBeVisible()
    await page.screenshot({ path: `${evidence}/picker-${width}-${theme}.png` })
    const menu = await page.locator('.app-select__menu').boundingBox()
    const pickerWidth = (
      await page.getByRole('combobox', { name: 'Suggested assignee' }).boundingBox()
    ).width
    expect(Math.abs(menu.width - pickerWidth)).toBeLessThan(1)
    expect(menu.y).toBeGreaterThanOrEqual(0)
    expect(menu.y + menu.height).toBeLessThanOrEqual(height)
    expect(menu.y + menu.height).toBeLessThanOrEqual(
      (await page.locator('.issue-report-dialog .tag-dialog__footer').boundingBox()).y,
    )
    await page.getByRole('searchbox', { name: 'Search names or roles' }).fill('steward')
    await page.clock.runFor(300)
    await expect(page.getByRole('option', { name: /Emma van Dijk/ })).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(page.locator('.app-select__menu')).toHaveCount(0)
    await expect(page.getByRole('dialog', { name: 'Report an issue' })).toBeVisible()
    await page.getByRole('combobox', { name: 'Suggested assignee' }).click()
    await page.clock.runFor(300)
    await page.getByRole('option', { name: /Emma van Dijk/ }).click()
    // Clearing a suggestion restores triage routing; keyboard selection can choose the person again.
    await page.getByRole('combobox', { name: 'Suggested assignee' }).click()
    await page.clock.runFor(300)
    await page.getByRole('option', { name: /Let domain triage decide/ }).click()
    await expect(page.getByRole('combobox', { name: 'Suggested assignee' })).toContainText(
      'Let domain triage decide',
    )
    await page.getByRole('combobox', { name: 'Suggested assignee' }).click()
    await page.clock.runFor(300)
    await expect(page.getByRole('option', { name: /Emma van Dijk/ })).toBeVisible()
    await page.keyboard.press('ArrowDown')
    await page.keyboard.press('Enter')
    await expect(page.getByRole('combobox', { name: 'Suggested assignee' })).toContainText(
      'Emma van Dijk',
    )
    await fill(page)
    await page.getByTestId('submit-product-issue').click()
    await expect(page.getByRole('dialog', { name: 'Report an issue' })).toHaveCount(0)
    const confirmation = page.locator('.issue-report-confirmation')
    await expect(confirmation).toContainText(reference)
    await expect(confirmation).toContainText('Customer triage')
    const box = await confirmation.boundingBox()
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.y).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(width)
    expect(box.y + box.height).toBeLessThanOrEqual(height)
    expect(box.width).toBeLessThanOrEqual(420)
    await page.screenshot({ path: `${evidence}/confirmation-${width}-${theme}.png` })
    const dismiss = page.getByRole('button', { name: 'Dismiss issue confirmation' })
    await dismiss.hover()
    await page.screenshot({ path: `${evidence}/confirmation-hover-${width}-${theme}.png` })
    await dismiss.focus()
    await expect(dismiss).toBeFocused()
    await page.screenshot({ path: `${evidence}/confirmation-focus-${width}-${theme}.png` })
    await page.keyboard.press('Enter')
    await expect(confirmation).toHaveCount(0)
    expect(flow.submissions[0].suggested_assignee_id).toBe(122)
    expect(flow.submissions[0]).not.toHaveProperty('owner_id')
  })
}

test('picker empty, failure, recovery and dirty-form confirmation', async ({ page }) => {
  // A failed person lookup must not block an unassigned report or discard the user's draft.
  await setup(page)
  await open(page)
  const picker = page.getByRole('combobox', { name: 'Suggested assignee' })
  await picker.click()
  await page.getByRole('searchbox', { name: 'Search names or roles' }).fill('no-such-person')
  await page.clock.runFor(300)
  await expect(
    page.getByText('No matching responsibility holders.', { exact: false }),
  ).toBeVisible()
  await expect(page.getByRole('option', { name: /Let domain triage decide/ })).toBeVisible()
  await page.keyboard.press('Escape')
  await page.route('**/api/data-issues/assignment-candidates?**', (route) =>
    route.fulfill({ status: 503, json: { detail: 'Directory unavailable' } }),
  )
  await picker.click()
  await page.clock.runFor(300)
  await expect(page.getByText('Options could not be loaded. Your search is kept.')).toBeVisible()
  await expect(page.getByRole('option', { name: /Let domain triage decide/ })).toBeVisible()
  await page.unroute('**/api/data-issues/assignment-candidates?**')
  await page
    .getByRole('dialog', { name: 'Report an issue' })
    .getByRole('button', { name: 'Retry', exact: true })
    .click()
  await page.getByRole('searchbox', { name: 'Search names or roles' }).fill('Emma')
  await page.clock.runFor(300)
  await expect(page.getByRole('option', { name: /Emma van Dijk/ })).toBeVisible()
  await page.keyboard.press('Escape')
  await fill(page)
  await page.keyboard.press('Escape')
  await expect(page.getByRole('dialog', { name: 'Discard unsaved changes?' })).toBeVisible()
  await page.getByRole('button', { name: 'Continue editing' }).click()
  await expect(page.getByRole('textbox', { name: 'What is wrong?' })).toHaveValue(
    'Required dataset is missing',
  )
  await page.getByRole('button', { name: 'Cancel', exact: true }).click()
  await page.getByRole('button', { name: 'Discard changes' }).click()
  await expect(page.getByRole('dialog', { name: 'Report an issue' })).toHaveCount(0)
})

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1440, 900, 'dark'],
  [390, 844, 'light'],
  [390, 844, 'dark'],
]) {
  test(`native assignee scrolling ${width} ${theme}`, async ({
    playwright,
    baseURL,
    launchOptions,
  }, testInfo) => {
    const evidence = testInfo.outputPath()
    // Headless Chromium hides native scrollbars; expose the actual track and thumb for this regression.
    const browser = await playwright.chromium.launch({
      ...launchOptions,
      ignoreDefaultArgs: ['--hide-scrollbars'],
    })
    try {
      const page = await browser.newPage({ baseURL, viewport: { width, height } })
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await setup(page, 20)
      await page.clock.resume()
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await open(page)
      await page.getByRole('combobox', { name: 'Suggested assignee' }).click()
      await expect(page.getByRole('option', { name: /Candidate 20/ })).toHaveCount(1)
      const list = page.getByRole('listbox', { name: 'Suggested assignee' })
      await list.hover()
      await completeNativeScroll(list, () => page.mouse.wheel(0, 500))
      await expect.poll(() => list.evaluate((element) => element.scrollTop)).toBeGreaterThan(100)
      // Clicking the native track must scroll instead of closing the picker or jumping to the top.
      await resetAssigneeScroll(list)
      const bounds = await list.boundingBox()
      await completeNativeScroll(list, () =>
        page.mouse.click(bounds.x + bounds.width - 3, bounds.y + bounds.height - 30),
      )
      await expect(list).toBeVisible()
      await expect.poll(() => list.evaluate((element) => element.scrollTop)).toBeGreaterThan(0)
      await expect(page.getByRole('searchbox', { name: 'Search names or roles' })).toBeFocused()
      // Drag the thumb, then select a person well beyond the initially visible candidates.
      await resetAssigneeScroll(list)
      await page.mouse.move(bounds.x + bounds.width - 3, bounds.y + 24)
      await page.mouse.down()
      await page.mouse.move(bounds.x + bounds.width - 3, bounds.y + bounds.height - 30, {
        steps: 10,
      })
      await page.mouse.up()
      await expect.poll(() => list.evaluate((element) => element.scrollTop)).toBeGreaterThan(100)
      await mkdir(evidence, { recursive: true })
      await page.screenshot({ path: `${evidence}/scrolling-picker-${width}-${theme}.png` })
      await page.getByRole('option', { name: /Candidate 20/ }).scrollIntoViewIfNeeded()
      await page.getByRole('option', { name: /Candidate 20/ }).click()
      await expect(page.getByRole('combobox', { name: 'Suggested assignee' })).toContainText(
        'Candidate 20',
      )
      expect(errors).toEqual([])
    } finally {
      await browser.close()
    }
  })
}
