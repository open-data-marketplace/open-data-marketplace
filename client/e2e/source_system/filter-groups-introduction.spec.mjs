import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { sourceScanHistoryFixture } from '../fixtures/sourceScanHistory.mjs'

// Representative inherited groups keep the explanatory block comparable with its approved mockup.
async function fixture(page, delegated) {
  const state = await sourceScanHistoryFixture(page)
  state.source.name = 'Enterprise Unity Catalog demo'
  const names = [
    'banking_data_reference',
    'banking_data',
    'banking_payments',
    'banking_lending',
    'banking_sandbox',
  ]
  const groups = ['Banking', 'Customer', 'Finance'].map((domain, index) => ({
    id: index + 4,
    source_system_id: 42,
    name: `${domain} catalogs`,
    source_rule_key: `10000000-0000-4000-8000-00000000000${index + 1}`,
    description: '',
    active: true,
    revision: 1,
    active_policy_id: 11 + index,
    author_id: 1,
    created_at: '',
    updated_at: '',
    scope_count: [5, 391, 381][index],
    published_version: 1,
    source_rule: {
      key: `10000000-0000-4000-8000-00000000000${index + 1}`,
      name: `${domain} catalogs`,
      rules: [
        {
          name: `${domain} catalogs`,
          kind: 'catalog',
          match: 'glob',
          pattern: `${domain.toLowerCase()}_*`,
          action: 'include',
        },
      ],
      domain_kind: 'domain',
      domain_id: 7 + index,
      domain_name: domain,
      connected_group_id: index + 4,
    },
    members: [
      { user_id: 1, name: 'Giulia Romano', is_disabled: false },
      { user_id: 2, name: 'Alex Morgan', is_disabled: false },
    ],
    capabilities: { administer: !delegated, edit_policy: true, publish_policy: true, reason: '' },
  }))
  await page.route('**/api/source-systems/42/filter-groups/**', (route) => {
    const path = new URL(route.request().url()).pathname
    if (path.endsWith('/workspace/summary'))
      return route.fulfill({
        json: {
          groups,
          can_create: !delegated,
          can_view_platform_policy: !delegated,
          delegated_catalogs: 777,
          boundary_conflicts: 0,
          inclusion_rules: groups.map((group) => group.source_rule),
        },
      })
    if (path.endsWith('/policies')) return route.fulfill({ json: [] })
    if (path.endsWith('/decisions'))
      return route.fulfill({
        json: {
          items: names.map((name, index) => ({
            container_id: index + 1,
            children_count: 1,
            state: index === 4 ? 'excluded' : 'included',
            container: { kind: 'catalog', name, canonical_identity: name, parent_identity: null },
            decision: { eligible: index !== 4, domain_kind: 'domain', domain_id: 7 },
            editable: true,
            access: 'editable',
            assignment_source: 'inherited_rule',
            reason: 'Inherited catalog scope',
          })),
          total: 5,
        },
      })
    return route.fulfill({ json: [] })
  })
}
for (const [width, height, theme] of [
  [1536, 1024, 'light'],
  [1440, 900, 'light'],
  [1920, 1080, 'light'],
  [768, 1024, 'light'],
  [1440, 900, 'dark'],
  [390, 844, 'dark'],
])
  test(`Filter Groups introduction design ${width} ${theme}`, async ({ page }) => {
    await fixture(page, width === 390)
    await page.setViewportSize({ width, height })
    await page.addInitScript(
      (appearance) => localStorage.setItem('marketplace-appearance', appearance),
      theme,
    )
    await page.goto('/#admin/technical-metadata/source-systems/42/filter-groups')
    const intro = page.getByRole('complementary', { name: 'Let teams refine what gets scanned' })
    await expect(intro).toBeVisible()
    await expect(intro.getByRole('listitem')).toHaveCount(3)
    await expect(intro).toContainText('Administrators and authorized group members')
    await expect(intro).toContainText(
      'They cannot add catalogs outside the Data Domain or replace the Source system’s configured Data Domain mappings.',
    )
    await expect(page.getByRole('heading', { name: 'Banking catalogs', exact: true })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    const geometry = await intro.evaluate((node) => ({
      left: node.getBoundingClientRect().left,
      width: node.clientWidth,
      scroll: node.scrollWidth,
      steps: [...node.querySelectorAll('li')].map((step) => step.getBoundingClientRect().top),
    }))
    expect(geometry.scroll).toBeLessThanOrEqual(geometry.width)
    if (width > 768) expect(new Set(geometry.steps).size).toBe(1)
    else expect(geometry.steps[1]).toBeGreaterThan(geometry.steps[0])
    if (width === 390)
      await expect(
        page.getByRole('button', { name: 'Create Filter Group', exact: true }),
      ).toHaveCount(0)
    await mkdir('../test-results/filter-groups-introduction-implementation', { recursive: true })
    await page.screenshot({
      path: `../test-results/filter-groups-introduction-implementation/page-${width}-${theme}.png`,
      fullPage: true,
    })
    await intro.screenshot({
      path: `../test-results/filter-groups-introduction-implementation/introduction-${width}-${theme}.png`,
    })
    await page.getByRole('tab', { name: 'Additional filters', exact: true }).click()
    await expect(intro).toBeVisible()
  })

test('Filter Group creation waits for a published catalog mapping with an assignment', async ({
  page,
}, testInfo) => {
  // An administrator sees the prerequisite instead of a form with no valid source inclusion.
  await fixture(page, false)
  let mapped = false
  const inclusion = {
    key: '10000000-0000-4000-8000-000000000001',
    name: 'Banking catalogs',
    rules: [
      {
        name: 'Banking catalogs',
        kind: 'catalog',
        match: 'glob',
        pattern: 'banking_*',
        action: 'include',
      },
    ],
    domain_kind: 'domain',
    domain_id: 7,
    domain_name: 'Banking',
    connected_group_id: null,
  }
  await page.route('**/api/source-systems/42/filter-groups/workspace/summary', (route) =>
    route.fulfill({
      json: {
        groups: [],
        can_create: true,
        can_view_platform_policy: true,
        delegated_catalogs: 0,
        boundary_conflicts: 0,
        inclusion_rules: mapped ? [inclusion] : [],
      },
    }),
  )
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    for (const [width, height] of [
      [1440, 900],
      [1920, 1080],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto('/#admin/technical-metadata/source-systems/42/filter-groups')
      const workspace = page.getByRole('region', { name: 'Filter Groups', exact: true })
      await expect(workspace.getByRole('status')).toContainText(
        'first create and publish a catalog Mapping rule with a Data Domain assignment',
      )
      await expect(
        page.getByRole('button', { name: 'Create Filter Group', exact: true }),
      ).toHaveCount(0)
      await expect(page.getByRole('form', { name: 'Filter Group form' })).toHaveCount(0)
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        .toBe(true)
      await page.screenshot({
        path: testInfo.outputPath(`prerequisite-${theme}-${width}.png`),
        fullPage: true,
      })
    }
  }
  // Once a mapping is published, the existing creation form presents its assigned domain.
  mapped = true
  await page.reload()
  await page.getByRole('button', { name: 'Create Filter Group', exact: true }).click()
  const form = page.getByRole('form', { name: 'Filter Group form' })
  await expect(form).toBeVisible()
  // Domain-scoped groups select ownership from the shared tree picker, independently of rule labels.
  await form.getByRole('combobox', { name: 'Data domain', exact: true }).click()
  await expect(page.getByRole('radio', { name: 'Banking', exact: true })).toBeVisible()
  // Selecting closes the picker, so assert the durable form value after clicking its radio.
  await page.getByRole('radio', { name: 'Banking', exact: true }).click()
  await expect(form.getByRole('combobox', { name: 'Data domain', exact: true })).toContainText(
    'Banking',
  )
  await expect(page.getByText('first create and publish', { exact: false })).toHaveCount(0)
})
