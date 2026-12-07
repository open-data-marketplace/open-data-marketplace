import { expect, test } from '../fixtures/browser.mjs'
import { dataProductPage } from '../fixtures/data-products.mjs'

const user = {
  id: 41,
  username: 'assistant-user',
  firstname: 'Assistant',
  lastname: 'User',
  email: 'assistant@example.test',
  role: 'guest',
  roles_and_responsibilities: [],
}

const products = [
  {
    id: 101,
    name: 'Customer Profile',
    definition: 'Reusable customer identities and segmentation for customer analytics.',
    domain_id: 2,
    data_product_owner_id: 41,
    type: 'subject-oriented',
    status: 'published',
    icon: 'database',
    certification_status: true,
    update_frequency: 'daily',
    last_updated: '2026-10-01T00:00:00Z',
  },
  {
    id: 102,
    name: 'Customer Interaction',
    definition: 'Customer contact and interaction history for analytics.',
    domain_id: 2,
    data_product_owner_id: 41,
    type: 'subject-oriented',
    status: 'published',
    icon: 'database',
    certification_status: false,
    update_frequency: 'daily',
    last_updated: '2026-10-02T00:00:00Z',
  },
]

async function prepare(page, { holdStream = false } = {}) {
  // All transport is deterministic so discovery tests never call a live provider.
  const conversations = new Map()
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
    if (path === '/api/data-products/discovery')
      return route.fulfill({ json: dataProductPage(products, url) })
    if (path === '/api/authorization/capabilities')
      return route.fulfill({ json: { resource_type: 'data_product', create: false } })
    if (path === '/api/authorization/capabilities/batch')
      return route.fulfill({ json: { resource_type: 'data_product', items: [] } })
    if (path.includes('/classifications/')) return route.fulfill({ json: [] })
    if (path === '/api/agent/conversations' && request.method() === 'POST') {
      const id = `chat-${++nextConversation}`
      const conversation = {
        id,
        title: 'Customer discovery',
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
      const id = path.split('/').at(-2)
      const conversation = conversations.get(id)
      const sources = products.map((product) => ({
        entity_type: 'data_product',
        entity_id: product.id,
        name: product.name,
        description: product.definition,
        domain: { id: product.domain_id, name: 'Customer' },
        status: product.status,
        url: `#products/${product.id}`,
        evidence: ['Matched the entity description and requested customer analytics context.'],
      }))
      const answer =
        'Customer Profile is the strongest match for reusable customer analytics [data_product:101]. Customer Interaction adds contact history [data_product:102].'
      const messageId = 'assistant-message-1'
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
        prompt: request.postDataJSON().message,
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
  await page.addInitScript((holdStream) => {
    // Deliver stream events progressively so the pending state is observable.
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
              await new Promise((resolve) => setTimeout(resolve, 100))
              controller.enqueue(encoder.encode(`${frame}\n\n`))
              // Keep retrieval pending until the browser has checked its visible progress and disabled composer.
              if (holdStream && frame.startsWith('event: tool_started'))
                await new Promise((resolve) => (window.releaseAssistantStream = resolve))
            }
            controller.close()
          },
        }),
        { headers: { 'Content-Type': 'text/event-stream' } },
      )
    }
  }, holdStream)
  await page.goto('/#products')
  await expect(page.locator('.data-product-detail-link')).toHaveCount(2)
}

test('discovers and opens a recommended product from the overview popup', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await prepare(page, { holdStream: true })

  const search = page.locator('#data-products-search')
  await search.fill('Customer')
  await expect(page.locator('.data-product-detail-link')).toHaveCount(2)
  const searchRouteBeforeOpening = await page.evaluate(() => location.hash)
  const launcher = page.getByRole('button', { name: 'Ask AI to find a data product' })
  await launcher.click()

  const dialog = page.getByRole('dialog', { name: 'AI Assistant' })
  await expect(dialog).toBeVisible()
  await expect(dialog.getByRole('heading', { name: 'AI Assistant' })).toBeInViewport()
  const composer = dialog.getByRole('textbox', { name: 'Ask about marketplace data' })
  await expect(composer).toBeFocused()
  await expect(dialog.getByRole('button', { name: /customer analytics/i })).toBeVisible()
  await page.screenshot({ path: 'test-results/data-product-assistant-empty.png' })
  await page.keyboard.press('Escape')
  await expect(dialog).not.toBeVisible()
  await expect(launcher).toBeFocused()
  await expect(search).toHaveValue('Customer')
  expect(await page.evaluate(() => location.hash)).toBe(searchRouteBeforeOpening)

  await launcher.click()
  await expect(dialog).toBeVisible()
  await expect(composer).toBeFocused()
  await composer.fill('I need customer data to analyze churn')
  await composer.press('Enter')
  await expect(dialog.getByText('Searching marketplace metadata...', { exact: true })).toBeVisible()
  await expect(composer).toBeDisabled()
  await page.evaluate(() => window.releaseAssistantStream())
  await expect(dialog.locator('.agent-result-card')).toHaveCount(2)
  await expect(dialog.locator('.agent-summary')).toContainText(
    'Customer Profile is the strongest match',
  )
  await expect(
    dialog.getByRole('link', { name: 'View data product: Customer Profile' }),
  ).toHaveAttribute('href', '#products/101')
  await expect(dialog.getByRole('button', { name: 'Stop response' })).toBeHidden()
  await page.screenshot({ path: 'test-results/data-product-assistant-results.png' })
  await dialog.getByRole('link', { name: 'View data product: Customer Profile' }).click()
  await expect(page).toHaveURL(/#products\/101$/)
})

for (const [name, width, height, theme] of [
  ['tablet-light', 768, 1024, 'light'],
  ['mobile-dark-320', 320, 700, 'dark'],
]) {
  test(`keeps the assistant usable and in-viewport at ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height })
    await prepare(page)
    await page.evaluate((mode) => {
      document.documentElement.dataset.theme = mode
    }, theme)
    const launcher = page.getByRole('button', { name: 'Ask AI to find a data product' })
    await launcher.click()
    const dialog = page.getByRole('dialog', { name: 'AI Assistant' })
    await expect(dialog).toBeVisible()
    const bounds = await dialog.boundingBox()
    expect(bounds).not.toBeNull()
    expect(bounds.x).toBeGreaterThanOrEqual(0)
    expect(bounds.y).toBeGreaterThanOrEqual(0)
    expect(bounds.x + bounds.width).toBeLessThanOrEqual(width)
    expect(bounds.y + bounds.height).toBeLessThanOrEqual(height)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    if (width === 320) {
      expect(bounds.width).toBeGreaterThanOrEqual(280)
      await page.screenshot({ path: 'test-results/data-product-assistant-mobile-320.png' })
    }
    await page.keyboard.press('Escape')
    await expect(dialog).not.toBeVisible()
    await expect(launcher).toBeFocused()
  })
}
