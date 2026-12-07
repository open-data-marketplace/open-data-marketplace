import { mkdir } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const output = `${process.env.E2E_ARTIFACT_DIR ?? 'test-results'}/data-issues`
async function expectFilterIcons(page) {
  // Domain identity and help decoration stay consistent in desktop sidebars and mobile filter panels.
  const domainIcon = page.locator('#issues-domains-trigger .lucide-network')
  if (!(await domainIcon.isVisible()))
    await page
      .locator('#issue-filter-panel')
      .getByRole('button', { name: /^Filters/ })
      .click()
  await expect(domainIcon).toBeVisible()
  await expect(page.locator('#issues-domains-trigger .lucide-layers-3')).toHaveCount(0)
  const help = page.locator('.issues-filter-help')
  await expect(help.locator('svg.lucide-info')).toBeVisible()
  await expect(help.locator('svg')).toHaveAttribute('aria-hidden', 'true')
  await expect(help).toHaveText('Filters apply to the list and counts.')
  expect(await help.evaluate((element) => getComputedStyle(element, '::before').content)).toBe(
    'none',
  )
}
const domains = [
  { id: 11, name: 'Customer' },
  { id: 12, name: 'Finance' },
]
const owners = [
  { id: 122, name: 'Emma van Dijk' },
  { id: 123, name: 'Felix Weber' },
]
const issues = [
  {
    id: 1,
    reference: 'DI-09E01789C1CB48B6B19863947B4130AE',
    title: 'Required dataset missing',
    category: 'COVERAGE',
    severity: 'high',
    status: 'TRIAGE',
    owner: null,
    data_domain: domains[0],
    target_at: '2026-10-20T09:00:00Z',
    overdue: true,
    primary_subject: {
      id: 1,
      subject_id: 1,
      subject_type: 'data_product',
      role: 'PRIMARY',
      name: 'Customer Master',
    },
  },
  {
    id: 2,
    reference: 'DI-000122',
    title: 'Invalid country codes',
    category: 'QUALITY',
    severity: 'critical',
    status: 'IN_PROGRESS',
    owner: owners[0],
    data_domain: domains[0],
    target_at: '2026-11-01T09:00:00Z',
    overdue: false,
    primary_subject: {
      id: 2,
      subject_id: 2,
      subject_type: 'asset',
      role: 'PRIMARY',
      name: 'Customer master',
    },
  },
  {
    id: 3,
    reference: 'DI-000121',
    title: 'Active customer definition unclear',
    category: 'SEMANTICS',
    severity: 'medium',
    status: 'VERIFICATION',
    owner: owners[1],
    data_domain: domains[0],
    target_at: '2026-11-02T09:00:00Z',
    overdue: false,
    primary_subject: {
      id: 3,
      subject_id: 3,
      subject_type: 'business_term',
      role: 'PRIMARY',
      name: 'Active customer',
    },
  },
  {
    id: 4,
    reference: 'DI-000120',
    title: 'Product refresh delayed',
    category: 'PRODUCT_CONTRACT',
    severity: 'high',
    status: 'IN_PROGRESS',
    owner: owners[0],
    data_domain: domains[1],
    target_at: '2026-11-03T09:00:00Z',
    overdue: false,
    primary_subject: {
      id: 4,
      subject_id: 4,
      subject_type: 'data_product',
      role: 'PRIMARY',
      name: 'Finance reporting',
    },
  },
  {
    id: 5,
    reference: 'DI-000119',
    title: 'Accountable owner missing',
    category: 'GOVERNANCE',
    severity: 'medium',
    status: 'NEW',
    owner: null,
    data_domain: domains[1],
    target_at: null,
    overdue: false,
    primary_subject: {
      id: 5,
      subject_id: 5,
      subject_type: 'data_domain',
      role: 'PRIMARY',
      name: 'Finance',
    },
  },
  {
    id: 6,
    reference: 'DI-000118',
    title: 'Access instructions incorrect',
    category: 'ACCESS',
    severity: 'low',
    status: 'PLANNED',
    owner: owners[1],
    data_domain: domains[0],
    target_at: '2026-11-06T09:00:00Z',
    overdue: false,
    primary_subject: {
      id: 6,
      subject_id: 6,
      subject_type: 'asset',
      role: 'PRIMARY',
      name: 'Workforce analytics',
    },
  },
  {
    id: 7,
    reference: 'DI-000117',
    title: 'Legacy issue remediated',
    category: 'QUALITY',
    severity: 'low',
    status: 'CLOSED',
    closure_outcome: 'REMEDIATED',
    owner: owners[0],
    data_domain: domains[0],
    target_at: null,
    overdue: false,
    primary_subject: null,
  },
].map((item) => ({
  ...item,
  closure_outcome: item.closure_outcome ?? null,
  priority: item.severity,
  created_at: '2026-10-22T12:00:00Z',
  updated_at: '2026-10-23T12:00:00Z',
  blocked: false,
  version: 1,
  allowed_actions: [],
}))

async function setup(page) {
  await uxCatalogue(page)
  const records = [...issues]
  await page.route('**/api/data-issues**', (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api/data-issues', '')
    const p = url.searchParams
    if (path === '' && route.request().method() === 'POST') {
      const draft = route.request().postDataJSON()
      const created = {
        ...issues[0],
        id: 8,
        reference: 'DI-000124',
        title: draft.title,
        description: draft.description,
        category: draft.category,
        data_domain: domains[0],
        primary_subject: {
          id: 8,
          subject_id: draft.subjects[0].subject_id,
          subject_type: 'data_product',
          role: 'PRIMARY',
          name: 'Customer Master',
        },
      }
      records.unshift(created)
      return route.fulfill({ status: 201, json: created })
    }
    if (path === '/filter-options') return route.fulfill({ json: { domains, owners } })
    if (path === '/options')
      return route.fulfill({
        json: {
          categories: [],
          statuses: [],
          severities: [],
          priorities: [],
          subject_types: [],
          can_report: true,
        },
      })
    if (path === '/assignment-candidates') return route.fulfill({ json: [] })
    if (path === '/export')
      return route.fulfill({
        contentType: 'text/csv',
        headers: { 'Content-Disposition': 'attachment; filename="data-issues.csv"' },
        body: 'Reference,Title\nDI-000123,Required dataset missing\n',
      })
    if (/^\/\d+$/.test(path))
      return route.fulfill({
        json: {
          ...records.find((item) => item.id === Number(path.slice(1))),
          description: 'The dataset is missing.',
          expected_state: null,
          business_impact: null,
          reporter: owners[0],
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
        },
      })
    // Detail reads return their typed child collections rather than the overview page.
    if (/^\/\d+\/(actions|evidence|external-links|revisions)$/.test(path))
      return route.fulfill({ json: [] })
    if (/^\/\d+\/events$/.test(path))
      return route.fulfill({ json: { items: [], next_cursor: null } })
    const rows = records.filter((item) => {
      if (p.get('scope') === 'open' && item.status === 'CLOSED') return false
      if (p.get('scope') === 'closed' && item.status !== 'CLOSED') return false
      if (p.get('owned_by_me') === 'true' && item.owner?.id !== 122) return false
      if (p.get('reported_by_me') === 'true' && item.id !== 1) return false
      if (p.get('unassigned') === 'true' && item.owner) return false
      if (p.get('overdue') === 'true' && !item.overdue) return false
      if (p.get('awaiting_verification') === 'true' && item.status !== 'VERIFICATION') return false
      if (
        p.getAll('data_domain_ids').length &&
        !p.getAll('data_domain_ids').includes(String(item.data_domain.id))
      )
        return false
      if (p.getAll('categories').length && !p.getAll('categories').includes(item.category))
        return false
      if (p.getAll('severities').length && !p.getAll('severities').includes(item.severity))
        return false
      if (
        p.get('search') &&
        !`${item.title} ${item.reference} ${item.primary_subject?.name ?? ''}`
          .toLowerCase()
          .includes(p.get('search').toLowerCase())
      )
        return false
      return true
    })
    if (path === '/summary')
      return route.fulfill({
        json: {
          total: rows.length,
          by_status: Object.fromEntries(
            [...new Set(rows.map((item) => item.status))].map((status) => [
              status,
              rows.filter((item) => item.status === status).length,
            ]),
          ),
          by_closure_outcome: {
            REMEDIATED: rows.filter((item) => item.closure_outcome === 'REMEDIATED').length,
          },
          blocked: 0,
          overdue: rows.filter((item) => item.overdue).length,
          unassigned: rows.filter((item) => !item.owner).length,
          awaiting_verification: rows.filter((item) => item.status === 'VERIFICATION').length,
        },
      })
    const offset = Number(p.get('offset') ?? 0)
    const limit = Number(p.get('limit') ?? 25)
    return route.fulfill({
      json: { items: rows.slice(offset, offset + limit), total: rows.length, offset, limit },
    })
  })
}

test('issue view counts stay plain in selected, inactive, hover and focus states', async ({
  page,
}, testInfo) => {
  await setup(page)
  await page.goto('/#data-issues')
  const navigation = page.getByRole('navigation', { name: 'Issue views' })
  const counts = navigation.locator('.marketplace-page-navigation__count')
  await expect(counts).toHaveCount(4)

  // Counts remain readable metadata, never circular badges, across every view and theme.
  for (const theme of ['light', 'dark']) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    for (const width of [1440, 1920, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      for (const id of ['all', 'assigned', 'reported', 'closed']) {
        const view = navigation.locator(`#issue-view-${id}`)
        await view.click()
        await expect(view).toHaveAttribute('aria-current', 'page')
        await view.hover()
        await view.focus()
        await expect(view).toBeFocused()
        for (const count of await counts.all()) {
          await expect(count).toHaveText(/^\d+$/)
          await expect(count).toHaveCSS('border-top-width', '0px')
          await expect(count).toHaveCSS('border-radius', '0px')
          await expect(count).toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')
        }
      }
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: testInfo.outputPath(`plain-counts-${theme}-${width}.png`),
        fullPage: true,
      })
    }
  }
})

test('overview navigation, filters, detail and export', async ({ page }) => {
  await setup(page)
  await mkdir(output, { recursive: true })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#discover')
  const more = page.getByRole('button', { name: 'More', exact: true })
  await more.click()
  const destination = page.getByRole('link', { name: /Data issues/ })
  await destination.hover()
  await page.screenshot({ path: `${output}/dropdown-hover.png` })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await page.screenshot({ path: `${output}/dropdown-hover-dark.png` })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  await more.focus()
  await more.press('ArrowDown')
  // Arrow Down focuses the first configured destination, including account shortcuts.
  await expect(page.locator('.more-panel a').first()).toBeFocused()
  await destination.focus()
  await destination.press('Enter')
  await expect(page.getByRole('heading', { name: 'Open issues (6)' })).toBeVisible()
  await expect(page.locator('.issues-hero .page-header__eyebrow')).toHaveCount(0)
  const brandStatement = page.locator('.issues-hero .marketplace-brand-statement')
  await expect(brandStatement).toBeVisible()
  await expect(brandStatement).toHaveText('Clear ownership. Lasting resolution.')
  await expect(brandStatement).toHaveCSS('position', 'static')
  await expect(page.getByText('DI-09E01789C1CB48B6B19863947B4130AE')).toHaveCount(0)
  const issueLink = page.getByRole('link', { name: 'Required dataset missing' })
  // Issue titles lead the row; catalogue-sized metadata and badges remain secondary.
  await expect(page.locator('.issues-table')).toHaveCSS('font-size', '14px')
  await expect(page.locator('.issues-table th').first()).toHaveCSS('font-size', '13px')
  await expect(issueLink).toHaveCSS('font-weight', '600')
  await expect(page.locator('.issues-table td:first-child > span').first()).toHaveCSS(
    'font-size',
    '13px',
  )
  await expect(page.locator('.issues-badge').first()).toHaveCSS('font-size', '12px')
  await expect(page.locator('.issues-overdue').first()).toHaveCSS('font-size', '13px')
  for (const theme of ['light', 'dark']) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    const expectedColor = await issueLink.evaluate((link) => {
      const comparison = document.createElement('span')
      comparison.style.color = 'var(--link-hover)'
      link.parentElement?.append(comparison)
      const expected = getComputedStyle(comparison).color
      comparison.remove()
      return expected
    })
    await issueLink.hover()
    await expect(issueLink).toHaveCSS('color', expectedColor)
  }
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  await page.screenshot({ path: `${output}/desktop-overview.png`, fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.getByRole('button', { name: 'Overdue', exact: false }).click()
  await expect(page.getByRole('heading', { name: 'Open issues · Overdue (1)' })).toBeVisible()
  await expect(page).toHaveURL(/tile=overdue/)
  await page.screenshot({ path: `${output}/filtered-overview.png`, fullPage: true })
  await page.reload()
  await expect(page.getByRole('heading', { name: 'Open issues · Overdue (1)' })).toBeVisible()
  await page.getByRole('link', { name: 'Required dataset missing' }).click()
  await expect(
    page.getByRole('heading', { name: 'Required dataset missing', exact: true }),
  ).toBeVisible()
  // The public reference identifies the breadcrumb; the heading remains the business title.
  await expect(page.locator('.issue-detail-hero h1')).toHaveText('Required dataset missing')
  // Clear all also resets the active quick filter when activated by keyboard.
  await page.goto('/#data-issues?tile=overdue')
  await expect(page.getByRole('heading', { name: 'Open issues · Overdue (1)' })).toBeVisible()
  await page
    .locator('#issue-filter-panel')
    .getByRole('button', { name: 'Clear all' })
    .press('Enter')
  await expect(page.getByRole('heading', { name: 'Open issues (6)' })).toBeVisible()
  await expect(page).toHaveURL(/#data-issues$/)
  const download = page.waitForEvent('download')
  await page.getByRole('button', { name: 'Export' }).click()
  expect((await download).suggestedFilename()).toBe('data-issues.csv')
})

test('mobile filters and dark theme keep the overview usable', async ({ page }) => {
  await setup(page)
  await mkdir(output, { recursive: true })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/#data-issues')
  await expect(page.getByRole('heading', { name: 'Open issues (6)' })).toBeVisible()
  await page
    .locator('#issue-filter-panel')
    .getByRole('button', { name: 'Filters', exact: true })
    .click()
  await expect(page.getByRole('heading', { name: 'Filters', exact: true })).toBeVisible()
  await expectFilterIcons(page)
  await page.screenshot({ path: `${output}/mobile-filters.png`, fullPage: true })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await page.screenshot({ path: `${output}/mobile-filters-dark.png`, fullPage: true })
  await page.getByRole('button', { name: 'From: Select date' }).click()
  await expect(page.getByRole('dialog', { name: 'Choose from date' })).toBeVisible()
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await page.screenshot({ path: `${output}/mobile-calendar-dark.png` })
})

test('issue views share page navigation styling across viewports and themes', async ({ page }) => {
  await setup(page)
  await mkdir(output, { recursive: true })
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    for (const theme of ['light', 'dark']) {
      await page.goto('/#data-issues')
      await expect(page.getByRole('heading', { name: 'Open issues (6)' })).toBeVisible()
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await expect(page.locator('.issues-scope')).toHaveCount(0)
      const navigation = page.getByRole('navigation', { name: 'Issue views' })
      await expect(navigation).toHaveClass('marketplace-page-navigation issues-views')
      await expect(navigation).toHaveAttribute('data-navigation-scope', 'page')
      const links = navigation.getByRole('link')
      await expect(links).toHaveText([
        'All open 6',
        'Assigned to me 2',
        'Reported by me 1',
        'Closed 1',
      ])
      // Counted views retain native link activation and a single shared active underline.
      for (const [view, label] of [
        ['assigned', 'Assigned to me'],
        ['reported', 'Reported by me'],
        ['closed', 'Closed'],
        ['all', 'All open'],
      ]) {
        const link = navigation.getByRole('link', { name: new RegExp(`^${label}`) })
        await link.focus()
        await expect(link).toBeFocused()
        await expect(link).toHaveCSS('outline-style', 'solid')
        await link.press('Enter')
        await expect(link).toHaveAttribute('aria-current', 'page')
        await expect(page.locator('#issues-list-heading')).toContainText(
          {
            all: 'Open issues',
            assigned: 'Assigned issues',
            reported: 'Reported issues',
            closed: 'Closed issues',
          }[view],
        )
        await expect(navigation.locator('[aria-current]')).toHaveCount(1)
        await expect(page).toHaveURL(view === 'all' ? /#data-issues$/ : new RegExp(`view=${view}`))
        const underline = await link.evaluate((element) => {
          const style = getComputedStyle(element)
          return { color: style.color, border: style.borderBottomColor }
        })
        expect(underline.border).toBe(underline.color)
      }
      await links.first().evaluate((link) => link.blur())
      await links.first().hover()
      await page.screenshot({ path: `${output}/issue-views-${width}-${theme}.png` })
      const geometry = await navigation.evaluate((element) => ({
        top: [...element.children].map((child) => child.getBoundingClientRect().top),
        overflow: getComputedStyle(element).overflowX,
        documentWidth: document.documentElement.scrollWidth,
        viewportWidth: innerWidth,
      }))
      expect(new Set(geometry.top).size).toBe(1)
      expect(geometry.overflow).toBe('auto')
      expect(geometry.documentWidth).toBeLessThanOrEqual(geometry.viewportWidth)
    }
  }
})

test('issue filters use the shared menus and themed calendar', async ({ page }) => {
  await setup(page)
  await mkdir(output, { recursive: true })
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#data-issues')
  await expect(page.getByRole('heading', { name: 'Open issues (6)' })).toBeVisible()
  await expectFilterIcons(page)

  // Open surfaces should match the catalogue controls and keep their rounded edges.
  await page.getByRole('searchbox', { name: 'Search issues' }).focus()
  await expect(page.locator('.issues-search')).toHaveCSS('box-shadow', 'none')
  await page.screenshot({ path: `${output}/search-focused.png` })
  await page.getByRole('combobox', { name: 'Sort issues' }).click()
  await expect(page.getByRole('listbox')).toBeVisible()
  await page.screenshot({ path: `${output}/sort-menu.png` })
  await page.getByRole('option', { name: 'Due date' }).click()
  await page.getByRole('combobox', { name: 'Dates' }).click()
  await expect(page.getByRole('listbox')).toBeVisible()
  await page.screenshot({ path: `${output}/date-field-menu.png` })
  await page.getByRole('option', { name: 'Created date' }).click()
  await page.getByRole('button', { name: 'From: Select date' }).click()
  const calendar = page.getByRole('dialog', { name: 'Choose from date' })
  await expect(calendar).toBeVisible()
  // Both month arrows should sit in the middle of their calendar controls.
  for (const direction of ['Previous', 'Next']) {
    const arrow = calendar.getByRole('button', { name: new RegExp(`^${direction} month from`) })
    const horizontalOffset = await arrow.evaluate((button) => {
      const control = button.getBoundingClientRect()
      const icon = button.querySelector('svg').getBoundingClientRect()
      return Math.abs(icon.left + icon.width / 2 - (control.left + control.width / 2))
    })
    expect(horizontalOffset).toBeLessThanOrEqual(1)
  }
  const day28 = calendar.locator('[data-date$="-28"]')
  const horizontalOffset = await day28.evaluate((button) => {
    const cell = button.getBoundingClientRect()
    const text = document.createRange()
    text.selectNodeContents(button)
    const numeral = text.getBoundingClientRect()
    return Math.abs(numeral.left + numeral.width / 2 - (cell.left + cell.width / 2))
  })
  expect(horizontalOffset).toBeLessThanOrEqual(1)
  await page.screenshot({ path: `${output}/calendar-open.png` })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'dark'
  })
  await page.screenshot({ path: `${output}/calendar-open-dark.png` })
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
  const selectedDate = await calendar.locator('[data-date]').first().getAttribute('data-date')
  await calendar.locator('[data-date]').first().click()
  await expect(page).toHaveURL(new RegExp(`from=${selectedDate}`))

  await page.getByRole('button', { name: 'Issue type', exact: true }).click()
  const typeMenu = page.getByRole('dialog', { name: 'Filter by issue type' })
  await expect(typeMenu).toBeVisible()
  await typeMenu.getByRole('checkbox', { name: 'Quality' }).check()
  await expect(page).toHaveURL(/type=QUALITY/)
  await page.screenshot({ path: `${output}/type-filter-open.png` })
})

test('global reporting selects a real product and refreshes the issue list', async ({ page }) => {
  await setup(page)
  await page.goto('/#data-issues')
  await page.getByRole('button', { name: 'Report an issue' }).click()
  const parent = page.getByRole('dialog', { name: 'Choose an affected data product' })
  await expect(parent).toBeVisible()
  await parent.getByRole('combobox', { name: 'Data product' }).click()
  const firstProduct = page
    .getByRole('listbox', { name: 'Data product' })
    .getByRole('option')
    .first()
  await expect(firstProduct).toBeVisible()
  await firstProduct.click()
  await parent.getByRole('button', { name: 'Continue' }).click()
  const report = page.getByRole('dialog', { name: 'Report an issue' })
  await report
    .getByRole('textbox', { name: 'What is wrong?' })
    .fill('Newly reported missing dataset')
  await report
    .getByRole('textbox', { name: 'Describe the issue' })
    .fill('The required dataset is absent.')
  await report.getByTestId('submit-product-issue').click()
  await expect(report).toHaveCount(0)
  await expect(page.getByRole('heading', { name: 'Open issues (7)' })).toBeVisible()
  await expect(page.getByRole('link', { name: 'Newly reported missing dataset' })).toBeVisible()
})

test('filters sit to the left on desktop and above the list on narrow screens', async ({
  page,
}) => {
  await setup(page)
  await mkdir(output, { recursive: true })
  for (const [width, height, theme] of [
    [1920, 1080, 'light'],
    [1440, 900, 'dark'],
    [1024, 900, 'light'],
    [768, 1024, 'light'],
    [390, 844, 'dark'],
  ]) {
    await page.setViewportSize({ width, height })
    await page.goto('/#data-issues')
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await expect(page.getByRole('heading', { name: 'Open issues (6)' })).toBeVisible()
    const filters = page.locator('#issue-filter-panel')
    const list = page.getByRole('region', { name: 'Open issues (6)' })
    const body = filters.locator('.marketplace-filter-panel__body')
    const toggle = filters.getByRole('button', { name: 'Filters', exact: true })
    // Narrow layouts retain the filter heading while disclosing the shared panel body.
    if (width <= 900) {
      await expect(filters).toBeVisible()
      await expect(body).toBeHidden()
      await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    } else {
      await expect(toggle).toBeHidden()
    }
    await expectFilterIcons(page)

    // Use the same type scale as the Glossary filter header.
    const heading = filters.getByRole('heading', { name: 'Filters', exact: true })
    const clear = filters.getByRole('button', { name: 'Clear all', exact: true })
    await expect(heading).toHaveCSS('font-size', '15px')
    await expect(heading).toHaveCSS('font-weight', '600')
    await expect(clear).toHaveCSS('font-size', '14px')
    await expect(clear).toHaveCSS('font-weight', '600')
    await clear.hover()
    await expect(clear).toHaveCSS('text-decoration-line', 'underline')
    await page.mouse.move(0, 0)

    // Keep the filter panel before the issue list as the columns collapse into a stack.
    const filterBox = await filters.boundingBox()
    const listBox = await list.boundingBox()
    if (width > 900) {
      expect(filterBox.x + filterBox.width).toBeLessThan(listBox.x)
      expect(filterBox.y).toBe(listBox.y)
    } else {
      await expect(toggle).toHaveAttribute('aria-expanded', 'true')
      expect(filterBox.y + filterBox.height).toBeLessThan(listBox.y)
    }
    // Wait for responsive navigation to finish measuring the new viewport.
    await expect
      .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
      .toBe(true)
    await page.screenshot({ path: `${output}/overview-${width}-${theme}.png`, fullPage: true })
    if (width <= 900) {
      await toggle.click()
      await expect(body).toBeHidden()
    }
  }
})

test('glossary owners use subtle metadata typography across themes and widths', async ({
  page,
}) => {
  // Owner profiles remain available while their names sit below glossary titles in the hierarchy.
  await setup(page)
  await mkdir(output, { recursive: true })
  await page.goto('/#glossary')
  const owner = page.locator('.glossary-results .user-link').first()
  await expect(owner).toBeVisible()
  for (const width of [1440, 768, 390]) {
    await page.setViewportSize({ width, height: 900 })
    for (const theme of ['light', 'dark']) {
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await expect(owner).toHaveCSS('font-size', '13px')
      await expect(owner).toHaveCSS('font-weight', '400')
      await owner.focus()
      await expect(owner).toBeFocused()
      await expect(owner).toHaveCSS('outline-style', 'solid')
      await owner.hover()
      await expect(owner).toHaveCSS('text-decoration-line', 'underline')
      await page.screenshot({ path: `${output}/glossary-${width}-${theme}.png`, fullPage: true })
    }
  }
  await owner.press('Enter')
  await expect(page).toHaveURL(/#users\/\d+/)
})

test('triage has one planning entry point and read-only existing actions', async ({
  page,
}, testInfo) => {
  await setup(page)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const action = {
    id: 1,
    issue_id: 1,
    title: 'Confirm the missing dataset',
    description: 'Review the agreed coverage.',
    assigned_to_id: null,
    application_domain_id: null,
    status: 'TODO',
    target_at: null,
    completed_at: null,
    completion_summary: null,
    cancellation_reason: null,
    version: 1,
  }
  const state = { status: 'TRIAGE', actions: [], fail: false }
  await page.route('**/api/users/identities?**', (route) => route.fulfill({ json: [] }))
  await page.route('**/api/comments/entities/data_issue/1?**', (route) =>
    route.fulfill({
      json: {
        items: [],
        total: 0,
        comment_count: 0,
        can_post: false,
        viewer_id: 122,
        viewer_name: owners[0].name,
      },
    }),
  )
  await page.route('**/api/data-issues/1', (route) =>
    route.fulfill({
      json: {
        ...issues[0],
        status: state.status,
        allowed_actions: [
          'plan',
          'manage_actions',
          'assign',
          'edit_planning',
          'edit',
          'add_evidence',
        ],
        description: 'The dataset is missing.',
        expected_state: null,
        business_impact: null,
        reporter: owners[0],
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
        subjects: [issues[0].primary_subject],
      },
    }),
  )
  await page.route('**/api/data-issues/1/actions', (route) =>
    state.fail
      ? route.fulfill({ status: 503, json: { detail: 'Controlled actions failure' } })
      : route.fulfill({ json: state.actions }),
  )
  const panel = page.locator('[aria-labelledby="issue-actions-title"]')
  for (const [width, height] of [
    [1440, 900],
    [1920, 1080],
    [768, 1024],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    for (const theme of ['light', 'dark']) {
      state.status = 'TRIAGE'
      state.actions = []
      await page.goto('/#discover')
      await page.goto('/#data-issues/1')
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      const start = page.getByRole('button', { name: 'Start planning', exact: true })
      await expect(start).toBeVisible()
      await expect(panel).toHaveCount(0)
      await expect(page.locator('[aria-labelledby="issue-planning-title"] button')).toHaveCount(0)
      const accountability = page.locator('[aria-labelledby="issue-accountability-title"]')
      await expect(accountability.getByRole('button', { name: 'Edit', exact: true })).toHaveCount(0)
      await expect(
        accountability.getByRole('button', { name: 'Edit suggestion', exact: true }),
      ).toBeVisible()
      const assessment = page.locator('[aria-labelledby="issue-analysis-title"]')
      await expect(
        assessment.getByRole('button', { name: 'Edit severity', exact: true }),
      ).toBeVisible()
      await assessment.getByRole('button', { name: 'Edit severity', exact: true }).click()
      const severity = page.getByRole('dialog', { name: 'Edit severity', exact: true })
      await expect(severity.getByRole('combobox', { name: 'Severity', exact: true })).toBeVisible()
      await expect(severity.getByRole('combobox', { name: 'Priority', exact: true })).toHaveCount(0)
      await page.screenshot({ path: testInfo.outputPath(`triage-severity-${width}-${theme}.png`) })
      await severity.getByRole('button', { name: /Close/ }).click()
      await start.scrollIntoViewIfNeeded()
      await start.focus()
      await expect(start).toBeFocused()
      await start.hover()
      await page.screenshot({
        path: testInfo.outputPath(`triage-empty-${width}-${theme}.png`),
        fullPage: true,
      })
      await start.click()
      const planning = page.getByRole('dialog', { name: 'Plan remediation', exact: true })
      await expect(
        planning.getByRole('combobox', { name: 'Accountable owner', exact: true }),
      ).toBeVisible()
      await expect(
        planning.getByRole('combobox', { name: 'Responsible owner', exact: true }),
      ).toHaveCount(0)
      await expect(
        planning.getByRole('button', { name: 'Add remediation action', exact: true }),
      ).toBeVisible()
      await page.screenshot({ path: testInfo.outputPath(`triage-planning-${width}-${theme}.png`) })
      await planning.getByRole('button', { name: /Close/ }).click()
      await expect(planning).toHaveCount(0)
      state.actions = [action]
      await page.reload()
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value
      }, theme)
      await expect(panel).toContainText(action.title)
      await expect(panel.getByRole('button')).toHaveCount(0)
      await start.focus()
      await panel.scrollIntoViewIfNeeded()
      await page.screenshot({
        path: testInfo.outputPath(`triage-readonly-${width}-${theme}.png`),
        fullPage: true,
      })
      expect(
        await page.locator('body').evaluate((element) => element.scrollWidth <= innerWidth),
      ).toBe(true)
    }
  }
  state.status = 'PLANNED'
  await page.reload()
  await expect(
    page
      .locator('[aria-labelledby="issue-accountability-title"]')
      .getByRole('button', { name: 'Edit', exact: true }),
  ).toBeVisible()
  await expect(page.locator('[aria-labelledby="issue-planning-title"] button')).toBeVisible()
  await expect(panel.getByRole('button', { name: 'Add action', exact: true })).toBeVisible()
  await expect(
    panel.getByRole('button', { name: `Edit ${action.title}`, exact: true }),
  ).toBeVisible()
  state.status = 'TRIAGE'
  state.actions = []
  state.fail = true
  await page.reload()
  await expect(panel.getByRole('alert')).toContainText('Could not load remediation actions.')
  await expect(panel.locator('.issue-empty')).toHaveCount(0)
  state.fail = false
  await panel.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(panel).toHaveCount(0)
  expect(errors).toEqual([])
})
