import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const titles = ['Review the validation rule', 'Correct the transformation', 'Validate the result']
const suggestions = [
  {
    title: titles[0],
    assigned_to_id: 2,
    assigned_to_name: 'Example planner',
    estimated_working_days: 1,
    target_date: '2026-11-16',
  },
  {
    title: titles[1],
    assigned_to_id: 3,
    assigned_to_name: 'Example steward',
    estimated_working_days: 3,
    target_date: '2026-11-18',
  },
  {
    title: titles[2],
    assigned_to_id: null,
    assigned_to_name: null,
    estimated_working_days: 5,
    target_date: '2026-11-20',
  },
]

async function planningFixture(page) {
  // Isolate browser evidence from real records and prevent any live generation or plan mutation.
  await uxCatalogue(page)
  const issue = {
    id: 7,
    reference: 'DI-AI-ACTIONS-PREVIEW',
    title: 'Review data validity',
    status: 'TRIAGE',
    category: 'QUALITY',
    quality_dimension: 'VALIDITY',
    closure_outcome: null,
    severity: 'medium',
    priority: 'high',
    owner: { id: 2, name: 'Example planner' },
    data_domain: { id: 11, name: 'Example domain' },
    primary_subject: {
      id: 1,
      subject_type: 'asset',
      subject_id: 20,
      role: 'PRIMARY',
      name: 'Example asset',
    },
    target_at: '2026-11-24T12:00:00Z',
    created_at: '2026-10-29T08:00:00Z',
    updated_at: '2026-10-29T09:00:00Z',
    blocked: false,
    overdue: false,
    version: 6,
    allowed_actions: ['plan'],
    description: 'Example concern for browser validation.',
    expected_state: 'Values meet the agreed rule.',
    business_impact: 'Consumer validation requires review.',
    reporter: { id: 2, name: 'Example planner' },
    suggested_assignee_id: null,
    origin: 'MANUAL',
    root_cause: null,
    acceptance_criteria: null,
    resolution_summary: null,
    blocked_reason: null,
    verified_at: null,
    closed_at: null,
    duplicate_of_id: null,
    risk_acceptance_rationale: null,
    risk_review_at: null,
    subjects: [],
  }
  const state = { generations: [], saves: [], fail: false, hold: false, release: null }
  await page.route('**/api/users/identities?**', (route) =>
    route.fulfill({ json: [{ id: 2, name: 'Example planner' }] }),
  )
  await page.route('**/api/data-issues/7**', async (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/suggest-actions')) {
      state.generations.push(route.request().postDataJSON())
      if (state.fail)
        return route.fulfill({ status: 503, json: { detail: 'AI is temporarily unavailable' } })
      if (state.hold)
        await new Promise((resolve) => {
          state.release = resolve
        })
      return route.fulfill({ json: { actions: suggestions } })
    }
    if (path.endsWith('/complete-planning')) {
      state.saves.push(route.request().postDataJSON())
      Object.assign(issue, { status: 'PLANNED', version: 8, allowed_actions: ['start'] })
      return route.fulfill({ json: issue })
    }
    if (path.endsWith('/actions') || path.endsWith('/evidence') || path.endsWith('/external-links'))
      return route.fulfill({ json: [] })
    if (path.endsWith('/events')) return route.fulfill({ json: { items: [], next_cursor: null } })
    return route.fulfill({ json: issue })
  })
  await page.goto('/#data-issues/7')
  await page.getByRole('button', { name: 'Start planning', exact: true }).click()
  return state
}

for (const viewport of [
  { width: 1440, height: 900 },
  { width: 1920, height: 1080 },
  { width: 768, height: 1024 },
  { width: 390, height: 844 },
]) {
  for (const theme of ['light', 'dark']) {
    test(`AI action suggestions ${viewport.width}x${viewport.height} ${theme}`, async ({
      page,
    }, testInfo) => {
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await page.setViewportSize(viewport)
      const state = await planningFixture(page)
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const dialog = page.getByRole('dialog', { name: 'Plan remediation', exact: true })
      const generate = dialog.getByRole('button', { name: 'Generate actions with AI', exact: true })
      const inputs = dialog.locator('.planning-action-row input')
      await expect(inputs).toHaveCount(2)
      await generate.scrollIntoViewIfNeeded()
      await generate.focus()
      await expect(generate).toBeFocused()
      await generate.hover()
      await page.screenshot({ path: testInfo.outputPath('ai-actions-before.png') })
      await generate.click()
      await expect(inputs).toHaveCount(3)
      await expect(dialog.getByRole('status')).toContainText('3 AI suggestions')
      expect(state.generations).toEqual([{ expected_version: 6 }])
      expect(state.saves).toEqual([])
      expect(
        await inputs.evaluateAll((elements) => elements.map((element) => element.value)),
      ).toEqual(titles)
      await expect(inputs.first()).toBeFocused()
      await expect(dialog.locator('#planning-action-owner-3')).toContainText('Example planner')
      await expect(dialog.locator('#planning-action-owner-4')).toContainText('Example steward')
      await expect(dialog.locator('#planning-action-target-3')).toContainText('16')
      await inputs.first().fill('Review the agreed validity rule')
      await page.screenshot({ path: testInfo.outputPath('ai-actions-generated.png') })
      // Header wrapping and action controls must remain within the dialog in both themes.
      expect(
        await dialog.evaluate((element) => element.scrollWidth <= element.clientWidth + 1),
      ).toBe(true)
      const bounds = await generate.boundingBox()
      expect(bounds.x).toBeGreaterThanOrEqual(0)
      expect(bounds.x + bounds.width).toBeLessThanOrEqual(viewport.width)
      await dialog.getByRole('button', { name: 'Save for Planned', exact: true }).click()
      await expect(dialog).toHaveCount(0)
      expect(state.saves).toHaveLength(1)
      expect(state.saves[0].actions).toEqual(
        ['Review the agreed validity rule', ...titles.slice(1)].map((title, index) => ({
          id: null,
          title,
          assigned_to_id: suggestions[index].assigned_to_id,
          assigned_team_name: null,
          target_at: new Date(`${suggestions[index].target_date}T12:00:00`).toISOString(),
        })),
      )
      expect(errors).toEqual([])
    })
  }
}

test('AI errors keep actions editable and retryable', async ({ page }, testInfo) => {
  const state = await planningFixture(page)
  state.fail = true
  const dialog = page.getByRole('dialog', { name: 'Plan remediation', exact: true })
  const generate = dialog.getByRole('button', { name: 'Generate actions with AI', exact: true })
  await dialog.locator('.planning-action-row input').first().fill('My reviewed action')
  await generate.click()
  await expect(dialog.getByRole('alert')).toHaveText('AI is temporarily unavailable')
  await expect(dialog.locator('.planning-action-row input').first()).toHaveValue(
    'My reviewed action',
  )
  await expect(generate).toBeEnabled()
  await page.screenshot({ path: testInfo.outputPath('ai-actions-error.png') })
  expect(state.saves).toEqual([])
  state.fail = false
  state.hold = true
  await generate.click()
  const pending = dialog.getByRole('button', { name: 'Generating actions…', exact: true })
  await expect(pending).toBeVisible()
  await expect(pending).toBeDisabled()
  await expect(
    dialog.getByRole('button', { name: 'Add remediation action', exact: true }),
  ).toBeDisabled()
  await expect(dialog.getByRole('button', { name: 'Save for Planned', exact: true })).toBeDisabled()
  await page.screenshot({ path: testInfo.outputPath('ai-actions-loading.png') })
  await expect.poll(() => state.release !== null).toBe(true)
  state.release()
  await expect(dialog.getByRole('alert')).toHaveCount(0)
  await expect(dialog.locator('.planning-action-row')).toHaveCount(3)
  await dialog.getByRole('button', { name: 'Cancel', exact: true }).click()
  await expect(dialog).toHaveCount(0)
  expect(state.saves).toEqual([])
})
