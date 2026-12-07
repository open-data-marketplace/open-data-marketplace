import { expect, test } from '../fixtures/browser.mjs'
import { dataProductPage } from '../fixtures/data-products.mjs'

const user = {
  id: 41,
  username: 'inspiration-user',
  firstname: 'Inspiration',
  lastname: 'User',
  email: 'inspiration@example.test',
  role: 'guest',
  roles_and_responsibilities: [],
}

const useCase = {
  id: 43,
  name: 'Customer Retention Analysis',
  description: 'Identify churn patterns and prioritize retention outreach.',
  business_objective: 'Improve policyholder retention using timely customer insights.',
  type: 'defensive',
  status: 'active',
  domain_id: 2,
  use_case_owner_id: 41,
  created_at: '2026-10-01T00:00:00Z',
  updated_at: '2026-10-02T00:00:00Z',
}

const dataProduct = {
  entity_type: 'data_product',
  entity_id: 101,
  name: 'Customer 360',
  description: 'Consolidated customer information for analytics.',
  domain: { id: 2, name: 'Customer' },
  status: 'published',
  url: '#products/101',
  evidence: ['Explicitly linked to the customer retention use case.'],
}

const useCaseSource = {
  entity_type: 'use_case',
  entity_id: useCase.id,
  name: useCase.name,
  description: useCase.description,
  domain: { id: 2, name: 'Customer' },
  status: useCase.status,
  url: `#use-cases/${useCase.id}`,
  evidence: ['Matches the customer retention objective.'],
}

async function prepare(page, { canCreate = false, searchCompletion = null } = {}) {
  const conversations = new Map()
  const messages = []
  let nextConversation = 0
  await page.route('**/api/**', async (route) => {
    const request = route.request()
    const url = new URL(request.url())
    const path = url.pathname
    if (path === '/api/config/public')
      return route.fulfill({
        json: { access_mode: 'private', authentication_enabled: true, registration_enabled: true },
      })
    if (path === '/api/auth/session') return route.fulfill({ json: user })
    if (path === '/api/agent/readiness')
      return route.fulfill({ json: { ready: true, reason: 'ready' } })
    if (path === '/api/marketplace-activities/recent') return route.fulfill({ json: [] })
    if (path === '/api/domains')
      return route.fulfill({
        json: [
          { id: 2, name: 'Customer', description: 'Customer domain', functional_owner_id: 41 },
        ],
      })
    if (path === '/api/data-products/discovery')
      return route.fulfill({ json: dataProductPage([], url) })
    if (path === '/api/use-cases/strategic-drivers') return route.fulfill({ json: [] })
    if (path === '/api/use-cases/overview')
      return route.fulfill({
        json: {
          items: [
            {
              ...useCase,
              domain_name: 'Customer',
              owner_name: 'Scenario owner',
              strategic_importance: null,
              strategic_drivers: [],
              business_value_summary: { type: 'unregistered', additional_benefits: 0 },
              linked_data_product_count: 0,
              data_quality_exposure: {
                status: 'no_data_products',
                label: 'No Data Products',
                total_data_products: 0,
                red_products: 0,
                amber_products: 0,
                green_products: 0,
                unmonitored_products: 0,
                monitoring_gap_products: 0,
              },
              data_quality_products: [],
            },
          ],
          total: 1,
          offset: 0,
          limit: 6,
          summary: {
            total_use_cases: 1,
            critical_use_cases: 0,
            critical_with_dq_risks: 0,
            expected_annual_value: {
              amount: null,
              currency: null,
              complete: false,
              eligible_benefits: 0,
              excluded_benefits: 0,
              use_cases_without_eligible_value: 1,
              reason: 'No yearly financial benefit registered',
            },
          },
        },
      })
    if (path === '/api/use-cases') return route.fulfill({ json: { items: [useCase], total: 1 } })
    if (path === '/api/authorization/capabilities')
      return route.fulfill({ json: { resource_type: 'use_case', create: canCreate } })
    if (path === '/api/agent/conversations' && request.method() === 'POST') {
      const id = `chat-${++nextConversation}`
      const conversation = {
        id,
        title: 'Use Case inspiration',
        created_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
        turns: [],
      }
      conversations.set(id, conversation)
      return route.fulfill({ status: 201, json: conversation })
    }
    if (path === '/api/agent/conversations' && request.method() === 'GET')
      return route.fulfill({ json: [] })
    if (path.endsWith('/messages')) {
      const body = request.postDataJSON()
      messages.push(body)
      const id = path.split('/').at(-2)
      const conversation = conversations.get(id)
      const sources = [useCaseSource, dataProduct]
      const answer =
        'Customer Retention Analysis focuses on timely policyholder insights [use_case:43]. Customer 360 is explicitly linked to the case [data_product:101].'
      const messageId = `assistant-message-${conversation.turns.length + 1}`
      const events = [
        { type: 'message_started' },
        { type: 'tool_started', tool: 'search_marketplace' },
        { type: 'tool_completed' },
        { type: 'sources_updated', sources },
        { type: 'answer_delta', text: answer },
        { type: 'message_completed', text: answer, sources },
      ].map((event, index) => ({
        conversation_id: id,
        message_id: messageId,
        sequence: index + 1,
        text: '',
        sources: [],
        degraded: false,
        ...event,
      }))
      conversation.turns.push({
        id: messageId,
        prompt: body.message,
        answer,
        status: 'completed',
        sources,
        degraded: false,
        created_at: new Date().toISOString(),
      })
      return route.fulfill({
        contentType: 'text/event-stream',
        body: events
          .map((event) => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`)
          .join(''),
      })
    }
    return route.fulfill({ json: [] })
  })
  // Hold the mock search open until the test has observed the live progress state.
  await page.exposeFunction('waitForUseCaseSearch', () => searchCompletion)
  await page.addInitScript(() => {
    const originalFetch = window.fetch
    window.fetch = async (...args) => {
      const response = await originalFetch(...args)
      if (!response.headers.get('content-type')?.includes('text/event-stream')) return response
      const frames = (await response.text()).split('\n\n').filter(Boolean)
      const encoder = new TextEncoder()
      return new Response(
        new ReadableStream({
          async start(controller) {
            for (const frame of frames) {
              if (frame.startsWith('event: tool_completed')) await window.waitForUseCaseSearch()
              controller.enqueue(encoder.encode(`${frame}\n\n`))
            }
            controller.close()
          },
        }),
        { headers: { 'Content-Type': 'text/event-stream' } },
      )
    }
  })
  await page.goto('/#use-cases')
  await expect(page.locator('.use-case-card h3', { hasText: useCase.name })).toBeVisible()
  return messages
}

for (const { width, height, theme } of [
  { width: 1440, height: 900, theme: 'light' },
  { width: 390, height: 844, theme: 'dark' },
]) {
  test(`Ask AI matches the Create height and Data Products styling at ${width}px in ${theme} mode`, async ({
    page,
  }, testInfo) => {
    // Users who can create Use Cases see both entry points in the same header.
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (appearance) => localStorage.setItem('marketplace-appearance', appearance),
      theme,
    )
    await prepare(page, { canCreate: true })
    const askAI = page.getByRole('button', { name: 'Ask AI for use case inspiration' })
    const create = page.getByRole('button', { name: 'Create new use case', exact: true })
    await expect(askAI).toBeVisible()
    await expect(create).toBeVisible()
    await page.locator('.use-cases-hero').screenshot({ path: testInfo.outputPath('hero.png') })
    const askAIHeight = await askAI.evaluate((button) => button.getBoundingClientRect().height)
    const createHeight = await create.evaluate((button) => button.getBoundingClientRect().height)
    expect(askAIHeight).toBe(createHeight)

    // Compare the rendered accent and button treatment with the Data Products launcher.
    const appearance = await askAI.evaluate((button) => {
      const style = getComputedStyle(button)
      return {
        color: style.color,
        background: style.backgroundColor,
        border: style.border,
        radius: style.borderRadius,
        padding: style.padding,
        iconWidth: button.querySelector('svg').getBoundingClientRect().width,
      }
    })
    await page.goto('/#products')
    const productLauncher = page.getByRole('button', { name: 'Ask AI to find a data product' })
    await expect(productLauncher).toBeVisible()
    await expect(productLauncher).toHaveCSS('color', appearance.color)
    await expect(productLauncher).toHaveCSS('background-color', appearance.background)
    await expect(productLauncher).toHaveCSS('border', appearance.border)
    await expect(productLauncher).toHaveCSS('border-radius', appearance.radius)
    await expect(productLauncher).toHaveCSS('padding', appearance.padding)
    await expect(productLauncher.locator('svg')).toHaveCSS('width', `${appearance.iconWidth}px`)
    await productLauncher.screenshot({ path: testInfo.outputPath('data-products-launcher.png') })
  })
}

test('inspires from existing use cases and opens only grounded entity sources', async ({
  page,
}) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const search = Promise.withResolvers()
  const messages = await prepare(page, { searchCompletion: search.promise })
  const launcher = page.getByRole('button', { name: 'Ask AI for use case inspiration' })
  const defaultBackground = await launcher.evaluate(
    (element) => getComputedStyle(element).backgroundColor,
  )
  await launcher.hover()
  expect(await launcher.evaluate((element) => getComputedStyle(element).backgroundColor)).not.toBe(
    defaultBackground,
  )
  await launcher.click()

  const dialog = page.getByRole('dialog', { name: 'AI Assistant' })
  await expect(dialog).toBeVisible()
  const composer = dialog.getByRole('textbox', { name: 'Ask about marketplace data' })
  await expect(composer).toBeFocused()
  await expect(dialog.getByRole('button', { name: /business value/i })).toBeVisible()
  await expect(dialog.getByRole('button', { name: 'Send question' })).toBeDisabled()
  await page.screenshot({ path: 'test-results/use-case-assistant-empty.png' })
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
  await expect(launcher).toBeFocused()
  expect(await launcher.evaluate((element) => element.matches(':focus-visible'))).toBe(true)
  expect(
    Number.parseFloat(await launcher.evaluate((element) => getComputedStyle(element).outlineWidth)),
  ).toBeGreaterThan(0)

  await launcher.click()
  await composer.fill('Find similar cases for policyholder retention')
  await composer.press('Enter')
  try {
    await expect(
      dialog.getByText('Searching marketplace metadata...', { exact: true }),
    ).toBeVisible()
    await expect(composer).toBeDisabled()
  } finally {
    search.resolve()
  }
  await expect(dialog.locator('.agent-result-card')).toHaveCount(2)
  await expect(dialog.locator('.agent-summary')).toContainText('Customer Retention Analysis')
  const regionBounds = await dialog.locator('.agent-message-region').boundingBox()
  const firstResultBounds = await dialog.locator('.agent-result-card').first().boundingBox()
  expect(firstResultBounds.y).toBeGreaterThanOrEqual(regionBounds.y)
  expect(messages).toEqual([
    {
      message: 'Find similar cases for policyholder retention',
      request_id: expect.any(String),
      scope: 'use_case_inspiration',
    },
  ])
  await expect(
    dialog.getByRole('link', { name: 'View use case: Customer Retention Analysis' }),
  ).toHaveAttribute('href', '#use-cases/43')
  await expect(
    dialog.getByRole('link', { name: 'View data product: Customer 360' }),
  ).toHaveAttribute('href', '#products/101')
  await expect(
    dialog.getByRole('button', {
      name: /Which Data Products are linked to Customer Retention Analysis/i,
    }),
  ).toBeVisible()
  await page.screenshot({ path: 'test-results/use-case-assistant-results.png' })
  await dialog
    .getByRole('button', {
      name: /Which Data Products are linked to Customer Retention Analysis/i,
    })
    .click()
  await expect(dialog.locator('.agent-result-card')).toHaveCount(4)
  await expect.poll(() => messages.length).toBe(2)
  expect(messages.every((message) => message.scope === 'use_case_inspiration')).toBe(true)
  await dialog
    .getByRole('link', { name: 'View use case: Customer Retention Analysis' })
    .first()
    .click()
  await expect(page).toHaveURL(/#use-cases\/43$/)
})

test('keeps the inspiration panel visible and usable on a narrow dark viewport', async ({
  page,
}, testInfo) => {
  const width = 320
  const height = 700
  await page.setViewportSize({ width, height })
  await prepare(page)
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  const launcher = page.getByRole('button', { name: 'Ask AI for use case inspiration' })
  await launcher.click()
  const dialog = page.getByRole('dialog', { name: 'AI Assistant' })
  const bounds = await dialog.boundingBox()
  expect(bounds).not.toBeNull()
  expect(bounds.width).toBeGreaterThanOrEqual(260)
  expect(bounds.x).toBeGreaterThanOrEqual(0)
  expect(bounds.y).toBeGreaterThanOrEqual(0)
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
  expect(bounds.y + bounds.height).toBeLessThanOrEqual(height)
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: testInfo.outputPath('use-case-assistant-mobile-dark.png') })
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
})
