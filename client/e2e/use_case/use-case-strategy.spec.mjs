import { mkdir } from 'node:fs/promises'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

// Deterministic UI evidence isolates strategy from unrelated catalogue and AI services.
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
  name: 'Risk',
  description: 'Enterprise risk management',
  functional_owner_id: 7,
  icon: 'shield',
}
const drivers = [
  ['regulatory_compliance', 'Regulatory & Compliance'],
  ['operational_resilience', 'Operational Resilience'],
  ['financial_performance', 'Financial Performance'],
  ['customer_experience', 'Customer Experience'],
  ['risk_management', 'Risk Management'],
  ['strategic_transformation', 'Strategic Transformation'],
  ['competitive_advantage', 'Competitive Advantage'],
].map(([code, name], index) => ({ id: index + 1, code, name }))
const record = {
  id: 42,
  name: 'Country Regulatory Reporting',
  description: 'Provide accurate and timely regulatory reports across country operations.',
  business_objective: 'Meet statutory reporting obligations and maintain lawful operations.',
  type: 'defensive',
  status: 'active',
  domain_id: 2,
  use_case_owner_id: 7,
  owner: user,
  domain,
  business_terms: [],
  created_at: '2026-10-01T10:00:00Z',
  updated_at: '2026-11-01T10:00:00Z',
  strategic_importance: 'critical',
  strategic_drivers: ['regulatory_compliance', 'risk_management'],
  strategic_justification:
    'Essential to statutory reporting obligations. Failure could lead to severe regulatory consequences.',
  strategic_assessed_at: '2026-11-01T10:00:00Z',
  strategic_assessed_by_user_id: 7,
  strategic_assessed_by: user,
}
async function setup(page, options = {}) {
  const writes = []
  await page.route('**/api/**', async (route) => {
    const p = new URL(route.request().url()).pathname.replace('/api', '')
    let body = []
    if (p === '/auth/session') body = user
    else if (p === '/agent/readiness') body = { ready: false, reason: 'disabled' }
    else if (p === '/domains') body = [domain]
    else if (p === '/users/identities') body = [user]
    else if (p === '/authorization/capabilities')
      body = {
        resource_type: 'use_case',
        create: true,
        edit: !options.readOnly,
        manage_ownership: true,
      }
    else if (p === '/authorization/capabilities/domains')
      body = {
        resource_type: 'use_case',
        items: [{ resource_id: 2, capabilities: { create: true, manage_ownership: true } }],
      }
    else if (p === '/use-cases/strategic-drivers') {
      if (options.catalogueFailed)
        return route.fulfill({ status: 503, json: { detail: 'Catalogue unavailable' } })
      body = drivers
    } else if (p === '/use-cases/42' && route.request().method() === 'GET')
      body = options.unclassified
        ? {
            ...record,
            strategic_importance: null,
            strategic_drivers: [],
            strategic_justification: null,
            strategic_assessed_at: null,
            strategic_assessed_by: null,
            strategic_assessed_by_user_id: null,
          }
        : record
    else if (['POST', 'PUT'].includes(route.request().method()) && p.startsWith('/use-cases')) {
      writes.push(route.request().postDataJSON())
      if (options.rejected)
        return route.fulfill({
          status: 422,
          json: { detail: 'Strategic justification must explain the regulatory obligation.' },
        })
      body = { ...record, ...writes.at(-1) }
    } else if (p === '/use-cases/42/contract-data-products') body = { items: [], total: 0 }
    else if (p === '/data-use-contracts')
      body = { items: [], total: 0, page: 1, page_size: 5, total_pages: 0 }
    else if (p === '/comments/entities/use_case/42')
      body = { items: [], total: 0, comment_count: 0, can_post: false, viewer_id: 7 }
    else if (p.startsWith('/tags/entities/'))
      body = p.endsWith('permissions')
        ? { can_assign: false, contexts: [] }
        : { items: [], total: 0 }
    return route.fulfill({ json: body })
  })
  await privateAccessMode(page)
  return writes
}

for (const viewport of [
  { name: 'desktop', width: 1440, height: 1100 },
  { name: 'tablet', width: 820, height: 1180 },
  { name: 'mobile', width: 390, height: 844 },
]) {
  for (const theme of ['light', 'dark']) {
    test(`strategic assessment detail and editor ${viewport.name} ${theme}`, async ({ page }) => {
      await page.setViewportSize(viewport)
      await setup(page)
      await page.addInitScript((selected) => {
        localStorage.setItem('marketplace-appearance', selected)
        document.documentElement.dataset.theme = selected
      }, theme)
      await page.goto('/#use-cases/42')
      await page.evaluate((selected) => {
        document.documentElement.dataset.theme = selected
      }, theme)
      const panel = page.getByRole('region', { name: 'Strategic importance', exact: true })
      await expect(panel).toContainText('Critical')
      await expect(panel).toContainText('Regulatory & Compliance')
      await expect(panel).toContainText('Alex Example')
      await expect(page.getByRole('heading', { name: 'Business value', exact: true })).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await mkdir('test-results/use-case-strategy', { recursive: true })
      await page.screenshot({
        path: `test-results/use-case-strategy/detail-${viewport.name}-${theme}.png`,
        fullPage: true,
      })
      await page.goto('/#use-cases/42/edit')
      await expect(page.locator('#use-case-strategic-justification')).toHaveValue(
        record.strategic_justification,
      )
      await expect(
        page.getByRole('checkbox', { name: 'Risk Management', exact: true }),
      ).toBeChecked()
      await page.getByRole('checkbox', { name: 'Risk Management', exact: true }).focus()
      await page.keyboard.press('Space')
      await expect(
        page.getByRole('checkbox', { name: 'Risk Management', exact: true }),
      ).not.toBeChecked()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: `test-results/use-case-strategy/editor-${viewport.name}-${theme}.png`,
        fullPage: true,
      })
    })
  }
}

test('create validates justification, supports multiple drivers and preserves rejected input', async ({
  page,
}) => {
  const writes = await setup(page, { rejected: true })
  await page.goto('/#use-cases/create')
  await page.locator('#use-case-name').fill(record.name)
  await page.locator('#use-case-description').fill(record.description)
  await page.locator('#use-case-business-objective').fill(record.business_objective)
  await page.locator('#use-case-domain').click()
  await page.getByRole('option', { name: /^Risk/ }).click()
  await page.locator('#use-case-strategic-importance').click()
  await page.getByRole('option', { name: /^High/ }).click()
  await page.getByRole('checkbox', { name: 'Risk Management', exact: true }).check()
  await page.getByRole('checkbox', { name: 'Customer Experience', exact: true }).check()
  await page.getByRole('button', { name: 'Create use case', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('High or Critical')
  expect(writes).toHaveLength(0)
  await page.locator('#use-case-strategic-justification').fill('Enterprise risk reduction')
  await page.getByRole('button', { name: 'Create use case', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('regulatory obligation')
  expect(writes).toHaveLength(1)
  expect(writes[0].strategic_drivers).toEqual(['risk_management', 'customer_experience'])
  expect(writes[0].strategic_assessed_by_user_id).toBeUndefined()
  await expect(page.locator('#use-case-name')).toHaveValue(record.name)
  await expect(page.locator('#use-case-strategic-justification')).toHaveValue(
    'Enterprise risk reduction',
  )
})

test('unclassified remains explicit, and unauthorized users have no edit control', async ({
  page,
}) => {
  await setup(page, { unclassified: true, readOnly: true })
  await page.goto('/#use-cases/42')
  const panel = page.getByRole('region', { name: 'Strategic importance', exact: true })
  await expect(panel).toContainText('Not yet assessed')
  await expect(panel).not.toContainText('Medium')
  await expect(page.getByRole('button', { name: 'Edit use case', exact: true })).toHaveCount(0)
})

test('driver catalogue failure preserves saved values and offers retry', async ({ page }) => {
  await setup(page, { catalogueFailed: true })
  await page.goto('/#use-cases/42/edit')
  await expect(page.getByRole('alert')).toContainText('Strategic drivers could not be loaded')
  await expect(page.locator('#use-case-strategic-justification')).toHaveValue(
    record.strategic_justification,
  )
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.getByRole('alert')).toContainText('Strategic drivers could not be loaded')
})
