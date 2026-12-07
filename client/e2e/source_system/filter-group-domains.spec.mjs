import { test, expect } from '../fixtures/browser.mjs'
import { sourceScanHistoryFixture } from '../fixtures/sourceScanHistory.mjs'

async function fixture(page, owned = false) {
  // Read-only API fixtures render the revised Domain workflow without editing development data.
  const state = await sourceScanHistoryFixture(page)
  if (owned) {
    state.source.data_domain_id = 7
    state.source.data_domain_name = 'Banking'
  }
  let initialized = false
  const domains = [
    { id: 1, name: 'Financial services', parent_domain_id: null },
    { id: 7, name: 'Banking', parent_domain_id: 1 },
    { id: 8, name: 'Insurance', parent_domain_id: 1 },
    { id: 9, name: 'Unmapped domain', parent_domain_id: null },
  ]
  await page.route('**/api/domains?*', (route) => route.fulfill({ json: domains }))
  const scope = (id, name, connected = null) => ({
    key: String(id),
    name,
    domain_id: id,
    domain_kind: 'domain',
    domain_name: name,
    connected_group_id: connected,
    rules: [
      {
        name: 'First mapping',
        kind: 'catalog',
        match: 'exact',
        pattern: 'bank_siba_dev',
        action: 'include',
      },
      {
        name: 'Second mapping',
        kind: 'catalog',
        match: 'exact',
        pattern: 'bank_mortgages_dev',
        action: 'include',
      },
    ],
  })
  const group = {
    id: 4,
    source_system_id: 42,
    name: 'Banking',
    description: '',
    source_rule_key: null,
    domain_id: 7,
    active: true,
    revision: 1,
    active_policy_id: null,
    author_id: 1,
    created_at: '',
    updated_at: '',
    scope_count: 2,
    published_version: null,
    source_rule: scope(7, 'Banking', 4),
    members: [],
    capabilities: { administer: true, edit_policy: true, publish_policy: true, reason: '' },
  }
  await page.route('**/api/source-systems/42/filter-groups/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/workspace/connection-domain')) {
      initialized = true
      return route.fulfill({ json: group })
    }
    if (path.endsWith('/workspace/summary'))
      return route.fulfill({
        json: {
          groups: owned && !initialized ? [] : [group],
          can_create: !owned,
          can_view_platform_policy: !owned,
          delegated_catalogs: 2,
          boundary_conflicts: 0,
          inclusion_rules: [group.source_rule, scope(8, 'Insurance')],
        },
      })
    if (path.endsWith('/decisions'))
      return route.fulfill({
        json: {
          items: ['bank_siba_dev', 'bank_mortgages_dev'].map((name, index) => ({
            container_id: index + 1,
            children_count: 0,
            state: 'included',
            container: { kind: 'catalog', name, canonical_identity: name, parent_identity: null },
            decision: { eligible: true, domain_kind: 'domain', domain_id: 7, filter_group_id: 4 },
            editable: true,
            access: 'editable',
            assignment_source: 'inherited_rule',
            reason: 'Domain scope',
          })),
          total: 2,
        },
      })
    return route.fulfill({ json: [] })
  })
  return {
    get initialized() {
      return initialized
    },
  }
}

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [1920, 1080, 'light'],
  [768, 1024, 'light'],
  [390, 844, 'light'],
  [1440, 900, 'dark'],
  [390, 844, 'dark'],
])
  test(`Domain Filter Group picker ${width} ${theme}`, async ({ page }) => {
    await fixture(page)
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (theme) => localStorage.setItem('marketplace-appearance', theme),
      theme,
    )
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.goto('/#admin/technical-metadata/source-systems/42/filter-groups')
    await expect(page.getByRole('heading', { name: 'Banking', exact: true })).toBeVisible()
    await expect(page.getByText('bank_siba_dev', { exact: true })).toBeVisible()
    await expect(page.getByText('bank_mortgages_dev', { exact: true })).toBeVisible()
    await page.screenshot({
      path: `../test-results/connection-domain-filters/overview-${width}-${theme}.png`,
      fullPage: true,
    })
    await page.getByRole('button', { name: 'Create Filter Group', exact: true }).click()
    await expect(page.getByLabel('Group name', { exact: true })).toHaveCount(0)
    await page.getByRole('button', { name: 'Save Filter Group', exact: true }).click()
    await expect(
      page.getByText('Choose a Data Domain with mapped catalogs.', { exact: true }),
    ).toBeVisible()
    const picker = page.getByRole('combobox', { name: 'Data domain', exact: true })
    await picker.focus()
    await picker.press('Enter')
    await expect(page.getByRole('radiogroup', { name: 'Data domain' })).toBeVisible()
    await expect(page.getByRole('button', { name: 'Expand Financial services' })).toBeVisible()
    await expect(page.getByRole('radio', { name: 'Unmapped domain' })).toHaveCount(0)
    await page.getByRole('button', { name: 'Expand Financial services' }).click()
    await expect(page.getByRole('radio', { name: 'Banking', exact: true })).toBeDisabled()
    await page.screenshot({
      path: `../test-results/connection-domain-filters/picker-${width}-${theme}.png`,
      fullPage: true,
    })
    await page.getByRole('searchbox', { name: 'Search data domains…' }).fill('Insurance')
    await page.getByRole('radio', { name: 'Insurance', exact: true }).click({ noWaitAfter: true })
    await expect(picker).toContainText('Insurance')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    expect(errors).toEqual([])
  })

for (const [width, height, theme] of [
  [1440, 900, 'light'],
  [390, 844, 'dark'],
])
  test(`Connection-owned Domain filters ${width} ${theme}`, async ({ page }) => {
    // Opening the tab initializes the sole group; no catalog mappings or group creation flow is shown.
    const state = await fixture(page, true)
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (theme) => localStorage.setItem('marketplace-appearance', theme),
      theme,
    )
    await page.goto('/#admin/technical-metadata/source-systems/42/filter-groups')
    await expect(page.getByRole('heading', { name: 'Banking', exact: true })).toBeVisible()
    expect(state.initialized).toBe(true)
    const tabs = page.getByRole('navigation', { name: 'Source system sections' })
    await expect(tabs.getByText('Mapping Catalogs', { exact: true })).toHaveCount(0)
    await expect(tabs.getByText('Filter Groups', { exact: true })).toBeVisible()
    await expect(
      page.getByRole('button', { name: 'Create Filter Group', exact: true }),
    ).toHaveCount(0)
    await expect(page.getByRole('button', { name: 'View Mapping rules', exact: true })).toHaveCount(
      0,
    )
    await expect(page.getByRole('button', { name: 'Delete Banking', exact: true })).toHaveCount(0)
    await expect(page.getByText('bank_siba_dev', { exact: true })).toBeVisible()
    await expect(page.getByText('bank_mortgages_dev', { exact: true })).toBeVisible()
    expect(page.url()).toContain('group=4&groupTab=containers')
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    await page.screenshot({
      path: `../test-results/connection-domain-filters/owned-${width}-${theme}.png`,
      fullPage: true,
    })
    await page.getByRole('tab', { name: 'Additional filters', exact: true }).click()
    await expect(
      page.getByText('This connection assigns all catalogs to its Data Domain.', { exact: false }),
    ).toBeVisible()
  })
