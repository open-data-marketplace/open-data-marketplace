import { privateAccessMode } from '../fixtures/browser.mjs'
import { expect, test } from '@playwright/test'

// Request-review evidence follows the same project-root output policy as other browser checks.
const evidence = process.env.E2E_ARTIFACT_DIR ?? '../test-results/access-request'

const review = {
  id: 8,
  request_key: '5dcf5ef9-0113-4c70-b355-0add56dca920',
  state: 'review_required',
  information: {
    use_case_activity_id: 51,
    data_product_ids: [3],
    purpose: 'Analyze customer retention',
    justification: 'Improve customer outcomes with approved usage',
    start_date: '2026-10-21',
    end_date: '2027-10-21',
  },
  summary: {
    use_case_id: 7,
    use_case_activity_id: 51,
    use_case_activity_name: 'Validate source data',
    use_case_name: 'Customer retention',
    products: [{ id: 3, name: 'Customer 360', owner_id: 2, owner_name: 'Customer Data Owner' }],
  },
  review_url: '#access-requests/8',
  contract_id: null,
  reference: null,
  status: null,
  contract_url: null,
  access_provisioned: false,
}

async function prepare(page, { failLoad = false, uncertain = false } = {}) {
  // Transport fixtures test human review and retry behavior; MySQL tests verify atomic creation.
  let saved = structuredClone(review)
  let submissions = 0
  let loads = 0
  const keys = []
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname.replace('/api', '')
    // Saved agent answers remain available when generation is configured.
    if (path === '/agent/readiness')
      return route.fulfill({ json: { ready: true, reason: 'ready' } })
    if (path === '/auth/session')
      return route.fulfill({
        json: {
          id: 41,
          username: 'requester',
          firstname: 'Review',
          lastname: 'User',
          email: 'review@example.test',
          role: 'guest',
          roles_and_responsibilities: [],
        },
      })
    if (path === '/agent/conversations' || path === '/agent/conversations/review-chat') {
      const conversation = {
        id: 'review-chat',
        title: 'Request Customer 360 access',
        created_at: '2026-10-21T10:00:00',
        updated_at: '2026-10-21T10:00:00',
        turns: [
          {
            id: 'review-message',
            prompt: 'Request access for customer retention',
            answer: 'Review the saved request and select Submit request [access_request:8].',
            status: 'completed',
            degraded: false,
            created_at: '2026-10-21T10:00:00',
            sources: [
              {
                entity_type: 'access_request',
                entity_id: 8,
                name: 'Access request for Customer retention',
                description: 'Review before submitting for owner approval.',
                status: 'review_required',
                url: '#access-requests/8',
              },
            ],
          },
        ],
      }
      return route.fulfill({
        json: path === '/agent/conversations' ? [conversation] : conversation,
      })
    }
    if (path === '/data-use-contract-access-requests/8') {
      loads++
      if (failLoad && loads === 1) return route.fulfill({ status: 503 })
      await new Promise((resolve) => setTimeout(resolve, 100))
      return route.fulfill({ json: saved })
    }
    if (path === '/data-use-contract-access-requests/8/submit') {
      submissions++
      const body = route.request().postDataJSON()
      keys.push(body.request_key)
      expect(body).toEqual({ request_key: review.request_key, confirmed: true })
      saved = {
        ...saved,
        state: 'submitted',
        contract_id: 42,
        reference: 'DUC-0042',
        status: 'proposed',
        contract_url: '#data-use-contracts/42',
      }
      await new Promise((resolve) => setTimeout(resolve, 200))
      if (uncertain && submissions === 1) return route.fulfill({ status: 503 })
      return route.fulfill({ json: saved })
    }
    return route.fulfill({ json: [] })
  })
  return {
    get submissions() {
      return submissions
    },
    keys,
    errors,
  }
}

for (const [name, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['tablet-light', 900, 1100, 'light'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`agent access request requires human review: ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    const calls = await prepare(page)
    await privateAccessMode(page)
    await page.goto('/#ask-the-agent')
    await page.evaluate((theme) => {
      document.documentElement.dataset.theme = theme
    }, theme)
    // Open the saved request after the standalone assistant starts a fresh chat.
    await expect(page.getByRole('heading', { name: 'Ask your data marketplace' })).toBeVisible()
    const history = page.getByRole('button', { name: 'History', exact: true })
    if (await history.isVisible()) await history.click()
    await page.getByRole('button', { name: /^Request Customer 360 access/ }).click()
    await expect(
      page.getByRole('link', { name: 'Review access request', exact: true }),
    ).toBeVisible()
    await page.getByRole('link', { name: 'Review access request', exact: true }).click()
    await expect(
      page.getByRole('heading', { name: 'Review access request', exact: true }),
    ).toBeVisible()
    await expect(page.getByText('Customer Data Owner', { exact: false })).toBeVisible()
    await expect(page.getByText('Analyze customer retention', { exact: true })).toBeVisible()
    expect(calls.submissions).toBe(0)
    const submit = page.getByRole('button', { name: 'Submit request', exact: true })
    await submit.focus()
    await expect(submit).toBeFocused()
    await submit.hover()
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true)
    await page.screenshot({ path: `${evidence}/access-review-${name}.png`, fullPage: true })
    await submit.click()
    await expect(page.getByRole('button', { name: 'Submitting…' })).toBeDisabled()
    await expect(page.getByText('Request submitted: DUC-0042')).toBeVisible()
    expect(calls.submissions).toBe(1)
    await expect(page.getByRole('link', { name: 'View Data Use Contract' })).toHaveAttribute(
      'href',
      '#data-use-contracts/42',
    )
    await page.screenshot({ path: `${evidence}/access-submitted-${name}.png`, fullPage: true })
    await page.reload()
    await expect(page.getByText('Request submitted: DUC-0042')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Submit request', exact: true })).toHaveCount(0)
    expect(calls.submissions).toBe(1)
    expect(calls.errors).toEqual([])
  })
}

test('unavailable reviews and uncertain submissions can be retried safely', async ({ page }) => {
  // A lost response reuses the reviewed key, including when the first request already saved.
  const calls = await prepare(page, { failLoad: true, uncertain: true })
  await privateAccessMode(page)
  await page.goto('/#access-requests/8')
  await expect(page.getByRole('alert')).toContainText('could not be loaded')
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await page.getByRole('button', { name: 'Submit request', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Retry uses the same request')
  await page.getByRole('button', { name: 'Submit request', exact: true }).click()
  await expect(page.getByText('Request submitted: DUC-0042')).toBeVisible()
  expect(calls.keys).toEqual([review.request_key, review.request_key])
  expect(calls.errors).toEqual([])
})
