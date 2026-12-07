import { mkdir } from 'node:fs/promises'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

const user = {
  id: 7,
  username: 'alex',
  firstname: 'Alex',
  lastname: 'Example',
  email: 'alex@example.test',
  role: 'admin',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const domain = {
  id: 2,
  name: 'Customer',
  description: 'Customer relationships.',
  icon: 'users',
  functional_owner_id: 7,
}

for (const [width, height, theme] of [
  [1536, 1024, 'light'],
  [768, 1024, 'light'],
  [390, 844, 'dark'],
]) {
  test(`unconfigured assistance preserves manual editing at ${width}px ${theme}`, async ({
    page,
  }) => {
    // Transport fixtures model a server without credentials; generation must never be requested.
    const errors = []
    const generation = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.setViewportSize({ width, height })
    await page.emulateMedia({ colorScheme: theme })
    await page.route('**/api/**', async (route) => {
      const path = new URL(route.request().url()).pathname.replace('/api', '')
      let body = []
      if (path === '/auth/session') body = user
      else if (path === '/agent/readiness') body = { ready: false, reason: 'missing_credentials' }
      else if (path.startsWith('/agent/conversations') || /suggest|validate-context/.test(path))
        generation.push(path)
      else if (path === '/domains') body = [domain]
      else if (path === '/domains/2') body = domain
      else if (path === '/users/identities') body = [user]
      else if (path === '/glossaries')
        body = [
          {
            id: 20,
            name: 'Customer glossary',
            description: 'Customer terms.',
            domain_id: 2,
            glossary_owner_id: 7,
          },
        ]
      else if (path === '/use-cases/42')
        body = {
          id: 42,
          name: 'Customer retention',
          description: 'Understand cancellations.',
          business_objective: 'Prioritise outreach.',
          type: 'offensive',
          status: 'active',
          domain_id: 2,
          use_case_owner_id: 7,
          domain,
          owner: user,
          business_terms: [],
          created_at: '2026-10-01T10:00:00',
          updated_at: '2026-10-02T10:00:00',
        }
      else if (path === '/data-use-contracts') body = { items: [], total: 0, page: 1, page_size: 5 }
      else if (path.endsWith('/contract-data-products'))
        body = { items: [], total: 0, offset: 0, limit: 10 }
      else if (path === '/authorization/capabilities')
        body = { create: true, edit: true, manage_ownership: true }
      else if (path === '/authorization/capabilities/domains')
        body = {
          items: [
            { resource_id: 2, capabilities: { create: true, edit: true, manage_ownership: true } },
          ],
        }
      await route.fulfill({ json: body })
    })
    await mkdir('test-results/agent-availability', { recursive: true })
    await privateAccessMode(page)
    await page.goto('/#use-cases/create')
    await expect(page.locator('#use-case-name')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Generate from context' })).toHaveCount(0)
    await expect(page.getByLabel('Ask the Agent', { exact: true })).toHaveCount(0)
    await page.locator('#use-case-name').fill('Manual use case')
    await page.screenshot({
      path: `test-results/agent-availability/use-case-${width}-${theme}.png`,
      fullPage: true,
    })
    await privateAccessMode(page)
    await page.goto('/#glossary/20/business-terms/create')
    // The previous form was intentionally edited; leave only after acknowledging its draft guard.
    await page
      .getByRole('dialog', { name: 'Discard unsaved changes?' })
      .getByRole('button', { name: 'Discard changes', exact: true })
      .click()
    await expect(page.locator('#business-term-definition')).toBeVisible()
    await expect(page.getByRole('button', { name: 'Suggest with AI' })).toHaveCount(0)
    await page.locator('#business-term-definition').fill('A manually entered definition.')
    await page.screenshot({
      path: `test-results/agent-availability/term-${width}-${theme}.png`,
      fullPage: true,
    })
    await privateAccessMode(page)
    await page.goto('/#use-cases/42')
    await page
      .getByRole('dialog', { name: 'Discard unsaved changes?' })
      .getByRole('button', { name: 'Discard changes', exact: true })
      .click()
    await expect(page.getByRole('heading', { name: 'Business value', exact: true })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Propose with AI' })).toHaveCount(0)
    await page.getByRole('button', { name: 'Add value', exact: true }).click()
    await expect(page.locator('#bv-name')).toBeVisible()
    await expect(page.locator('#bv-ai-prompt')).toHaveCount(0)
    await page.screenshot({
      path: `test-results/agent-availability/benefit-${width}-${theme}.png`,
      fullPage: true,
    })
    await page.getByRole('button', { name: 'Cancel', exact: true }).click()
    await privateAccessMode(page)
    await page.goto('/#ask-the-agent')
    await expect(page.getByRole('heading', { name: 'Page not found' })).toBeVisible()
    await expect(page.locator('.agent-page')).toHaveCount(0)
    expect(generation).toEqual([])
    expect(errors).toEqual([])
  })
}
