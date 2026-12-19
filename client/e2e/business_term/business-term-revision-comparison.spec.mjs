import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

// Revision comparison popover: reproduces the reviewed "Application" mockup with
// isolated route fixtures so no live Business Term records are read or changed.
const publishedDefinition =
  'A software solution used to support business or operational capabilities.'
const draftDefinition =
  'A software solution used to support business processes and operational capabilities, including the services and data they depend on.'

const term = {
  id: 201,
  glossary_id: 26,
  parent_id: null,
  parent: null,
  name: 'Application',
  definition: publishedDefinition,
  status: 'published',
  version: 1,
  current: true,
  archived: false,
  business_term_owner_id: 61,
  published_revision_id: 301,
  working_revision_id: 302,
  row_version: 4,
  created_at: '2026-10-01T09:12:00Z',
  updated_at: '2026-10-16T07:54:00Z',
}

const summary = (id, number, state, createdAt, publishedAt = null, reason = null) => ({
  id,
  business_term_id: term.id,
  revision_number: number,
  parent_revision_id: null,
  name: 'Application',
  state,
  change_reason: reason,
  created_by_id: 61,
  created_at: createdAt,
  published_by_id: publishedAt ? 61 : null,
  published_at: publishedAt,
})
const compared = (id, number, state, createdAt, editor) => ({
  id,
  revision_number: number,
  state,
  name: 'Application',
  change_reason: null,
  created_at: createdAt,
  created_by: editor ? { id: 62, display_name: editor } : null,
  published_at: state === 'published' ? createdAt : null,
})

const version1 = compared(301, 1, 'published', '2026-10-01T09:12:00Z', 'Lars de Vries')
const version2 = compared(302, 2, 'draft', '2026-10-16T07:54:00Z', 'Clara Fischer')
const mockupComparison = {
  business_term_id: term.id,
  older: version1,
  newer: version2,
  name: null,
  definition: { before: publishedDefinition, after: draftDefinition },
  properties: [],
  data_product_relationships: {
    available: true,
    unavailable_reason: null,
    added: [{ id: 41, name: 'Application Portfolio' }],
    removed: [],
  },
  changed_field_count: 2,
}
const latestComparison = {
  business_term_id: term.id,
  older: version2,
  newer: null,
  name: null,
  definition: null,
  properties: [],
  data_product_relationships: null,
  changed_field_count: 0,
}

async function openTerm(page, options = {}) {
  // Each test owns its revision list and comparison answers.
  const {
    revisions = [
      summary(302, 2, 'draft', '2026-10-16T07:54:00Z', null, 'Clarify scope'),
      summary(301, 1, 'published', '2026-10-01T09:12:00Z', '2026-10-01T09:12:00Z'),
    ],
    comparisons = { 301: mockupComparison, 302: latestComparison },
    theme = 'light',
    respond,
  } = options
  const state = { requests: [] }
  const fixtures = await uxCatalogue(page)
  await page.addInitScript((value) => localStorage.setItem('marketplace-appearance', value), theme)
  await page.route('**/api/business-terms/201', (route) => route.fulfill({ json: term }))
  await page.route('**/api/business-terms/201/published', (route) =>
    route.fulfill({
      json: {
        ...summary(301, 1, 'published', term.created_at),
        definition: publishedDefinition,
        properties: [],
      },
    }),
  )
  await page.route('**/api/business-terms/201/revisions', (route) =>
    route.fulfill({ json: revisions }),
  )
  await page.route('**/api/business-terms/201/revisions/*/comparison', async (route) => {
    const revisionId = Number(new URL(route.request().url()).pathname.split('/').at(-2))
    state.requests.push(revisionId)
    if (respond) return respond(route, revisionId, state.requests.length)
    return route.fulfill({ json: comparisons[revisionId] })
  })
  await page.route('**/api/business-terms/201/relationships?**', (route) =>
    route.fulfill({ json: [] }),
  )
  await page.route('**/api/glossaries/26', (route) =>
    route.fulfill({
      json: {
        id: 26,
        name: 'Enterprise architecture',
        description: 'Architecture vocabulary',
        domain_id: 11,
        glossary_owner_id: 61,
        status: 'public',
      },
    }),
  )
  await page.route('**/api/tags/entities/business_term/201?**', (route) =>
    route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 100 } }),
  )
  await page.route('**/api/comments/entities/business_term/201?**', (route) =>
    route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 10 } }),
  )
  await page.goto('/#business-terms/201')
  await page.getByText('Revision history', { exact: true }).click()
  await expect(page.locator('.business-term-history li')).toHaveCount(revisions.length)
  return { state, fixtures }
}

const popover = (page) => page.getByRole('dialog', { name: 'Revision changes' })
const versionRow = (page, number) =>
  page.locator('.business-term-history li').filter({
    has: page.getByRole('button', { name: new RegExp(`^Version ${number}\\b`) }),
  })
const versionButton = (page, number) =>
  page.getByRole('button', { name: new RegExp(`^Version ${number}\\b`) })

test.describe('business term revision comparison', () => {
  test('matches the Application mockup during hover preview', async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1287, height: 768 })
    await openTerm(page)
    const row = versionRow(page, 1)
    await row.scrollIntoViewIfNeeded()
    await page.evaluate(() => window.scrollBy(0, -260))
    await row.hover()
    const card = popover(page)
    await expect(card).toBeVisible()
    await expect(row).toHaveClass(/business-term-history__row--active/)

    await expect(card).toContainText('Revision changes')
    await expect(card.locator('.revision-comparison__term')).toHaveText('Application')
    await expect(card.locator('.revision-comparison__versions')).toContainText(
      'Version 1 · Published',
    )
    await expect(card.locator('.revision-comparison__versions')).toContainText('Version 2 · Draft')
    await expect(card.locator('.revision-comparison__meta')).toHaveText(
      '16 Oct 2026 · Updated by Clara Fischer',
    )
    await expect(card.getByRole('list', { name: 'Legend' })).toContainText('Deleted')
    await expect(card.getByRole('list', { name: 'Legend' })).toContainText('Added')
    const description = card.getByRole('region', { name: 'Description' })
    await expect(description.locator('del')).toHaveText(
      'Deleted: business or operational capabilities',
    )
    await expect(description.locator('ins')).toHaveText(
      'Added: business processes and operational capabilities, including the services and data they depend on',
    )
    await expect(description.locator('p')).toContainText('A software solution used to support ')
    expect(await description.locator('p').evaluate((node) => node.textContent.trim().at(-1))).toBe(
      '.',
    )
    const relationships = card.getByRole('region', { name: 'Data product relationships' })
    await expect(relationships.locator('.revision-comparison__chip--added')).toHaveText(
      'Added: Application Portfolio',
    )
    await expect(card.locator('.revision-comparison__footer')).toContainText('2 fields changed')
    await expect(card.locator('.revision-comparison__footer')).toContainText(
      'Hover to preview · Click version to keep open',
    )
    // The page keeps showing the published definition while a draft is compared.
    await expect(page.locator('.business-term-definition p')).toHaveText(publishedDefinition)

    // Deleted and added passages remain distinguishable without colour.
    const deleted = await description.locator('del').evaluate((node) => {
      const style = getComputedStyle(node)
      return { line: style.textDecorationLine, background: style.backgroundColor }
    })
    expect(deleted.line).toContain('line-through')
    const box = await card.boundingBox()
    expect(box.width).toBeGreaterThan(960)
    expect(box.width).toBeLessThanOrEqual(1000)
    await page.screenshot({ path: testInfo.outputPath('revision-comparison-1287x768.png') })

    // The pointer can travel from the row into the card without dismissing it.
    await page.mouse.move(box.x + box.width / 2, box.y + 40, { steps: 8 })
    await page.waitForTimeout(400)
    await expect(card).toBeVisible()
    await page.mouse.move(box.x + box.width / 2, box.y + box.height - 20, { steps: 4 })
    await page.waitForTimeout(400)
    await expect(card).toBeVisible()
    // Leaving both the row and card closes an unpinned preview.
    await page.mouse.move(5, 5)
    await expect(card).toBeHidden()
  })

  test('pins with click and dismisses with close, outside click and Escape', async ({ page }) => {
    await openTerm(page)
    const button = versionButton(page, 1)
    const card = popover(page)
    await button.click()
    await expect(card).toBeVisible()
    await expect(button).toHaveAttribute('aria-expanded', 'true')
    await expect(card.locator('.revision-comparison__footer')).toContainText('Pinned open')
    await page.mouse.move(5, 5)
    await page.waitForTimeout(400)
    await expect(card).toBeVisible()

    await card.getByRole('button', { name: 'Close revision changes' }).click()
    await expect(card).toBeHidden()
    await expect(button).toBeFocused()

    await button.click()
    await expect(card).toBeVisible()
    await page.mouse.click(5, 300)
    await expect(card).toBeHidden()

    await button.click()
    await expect(card).toBeVisible()
    await page.keyboard.press('Escape')
    await expect(card).toBeHidden()
    await expect(button).toBeFocused()

    // Clicking another version switches the pinned comparison.
    await button.click()
    await expect(card).toContainText('2 fields changed')
    await versionButton(page, 2).click()
    await expect(card).toContainText('No later revision to compare.')
  })

  for (const [width, height, theme] of [
    [1287, 768, 'light'],
    [390, 844, 'dark'],
  ]) {
    test(`shows relationship-only changes at ${width}px in ${theme} mode`, async ({
      page,
    }, testInfo) => {
      // The historical relationship delta can be the only change in a publication.
      await page.setViewportSize({ width, height })
      await openTerm(page, {
        theme,
        comparisons: {
          301: {
            ...mockupComparison,
            newer: { ...version2, state: 'published' },
            definition: null,
            data_product_relationships: null,
            term_relationships: {
              available: true,
              added: [
                {
                  id: 21,
                  relationship_type_id: 3,
                  type_label: 'Related to',
                  object_term_id: 9,
                  object_name: 'Customer service request fulfilment and completion',
                  is_critical: false,
                },
              ],
              removed: [],
            },
            changed_field_count: 1,
          },
        },
      })
      const version = versionButton(page, 1)
      await version.click()
      const card = popover(page)
      await expect(card.getByRole('region', { name: 'Term relationships' })).toContainText(
        'Added: Related to Customer service request fulfilment and completion',
      )
      await expect(card).toContainText('1 field changed')
      await expect(card.getByText('No changes between these revisions.')).toHaveCount(0)
      const box = await card.boundingBox()
      expect(box.x).toBeGreaterThanOrEqual(0)
      expect(box.x + box.width).toBeLessThanOrEqual(width)
      await page.screenshot({
        path: testInfo.outputPath(`term-relationship-${width}-${theme}.png`),
      })
      await page.keyboard.press('Escape')
      await expect(card).toBeHidden()
      await expect(version).toBeFocused()
    })
  }

  test('supports keyboard preview and Enter or Space pinning', async ({ page }) => {
    await openTerm(page)
    const card = popover(page)
    const button = versionButton(page, 1)
    await button.focus()
    await expect(card).toBeVisible()
    // Focus stays on the version while previewing.
    await expect(button).toBeFocused()
    await expect(card).toContainText('Hover to preview')
    await page.keyboard.press('Enter')
    await expect(card).toContainText('Pinned open')
    // Pinned comparisons accept keyboard navigation to their close control.
    await page.keyboard.press('Tab')
    await expect(card.getByRole('button', { name: 'Close revision changes' })).toBeFocused()
    await expect(card.getByRole('button', { name: 'Close revision changes' })).toHaveCSS(
      'outline-style',
      'solid',
    )
    await page.keyboard.press('Enter')
    await expect(card).toBeHidden()
    await expect(button).toBeFocused()
    await page.keyboard.press('Space')
    await expect(card).toContainText('Pinned open')
    await page.keyboard.press('Escape')
    await expect(card).toBeHidden()
  })

  test('opens on tap for touch users', async ({ browser }) => {
    const context = await browser.newContext({
      hasTouch: true,
      isMobile: true,
      viewport: { width: 390, height: 844 },
      baseURL: test.info().project.use.baseURL,
    })
    const page = await context.newPage()
    await openTerm(page)
    await versionButton(page, 1).tap()
    const card = popover(page)
    await expect(card).toBeVisible()
    await expect(card).toContainText('2 fields changed')
    const box = await card.boundingBox()
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(390)
    expect(box.y + box.height).toBeLessThanOrEqual(844)
    await context.close()
  })

  test('compares each older version with its immediate successor', async ({ page }) => {
    const version3 = compared(303, 3, 'published', '2026-10-20T10:00:00Z', 'Noor Bakker')
    const { state } = await openTerm(page, {
      revisions: [
        summary(303, 3, 'published', '2026-10-20T10:00:00Z', '2026-10-20T10:00:00Z'),
        summary(302, 2, 'superseded', '2026-10-16T07:54:00Z'),
        summary(301, 1, 'published', '2026-10-01T09:12:00Z', '2026-10-01T09:12:00Z'),
      ],
      comparisons: {
        301: { ...mockupComparison, newer: { ...version2, state: 'superseded' } },
        302: {
          ...mockupComparison,
          older: { ...version2, state: 'superseded' },
          newer: version3,
          definition: null,
          data_product_relationships: {
            available: true,
            added: [],
            removed: [{ id: 41, name: 'Application Portfolio' }],
          },
          changed_field_count: 1,
        },
      },
    })
    const card = popover(page)
    await versionButton(page, 1).click()
    await expect(card.locator('.revision-comparison__versions')).toContainText(
      'Version 1 · Published',
    )
    await expect(card.locator('.revision-comparison__versions')).toContainText(
      'Version 2 · Superseded',
    )
    await versionButton(page, 2).click()
    await expect(card.locator('.revision-comparison__versions')).toContainText('Version 3')
    await expect(card.locator('.revision-comparison__chip--removed')).toHaveText(
      'Removed: Application Portfolio',
    )
    await expect(card).toContainText('1 field changed')
    expect(state.requests).toEqual([301, 302])
  })

  test('shows loading, failure and a working Retry', async ({ page }) => {
    let release
    const held = new Promise((resolve) => (release = resolve))
    await openTerm(page, {
      respond: async (route, revisionId, count) => {
        if (count === 1) {
          await held
          return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
        }
        return route.fulfill({ json: mockupComparison })
      },
    })
    const card = popover(page)
    await versionButton(page, 1).click()
    await expect(card.getByRole('status')).toContainText('Loading revision changes')
    release()
    await expect(card.getByRole('alert')).toHaveText('Revision changes could not be loaded.')
    await card.getByRole('button', { name: 'Retry' }).click()
    await expect(card).toContainText('2 fields changed')
  })

  test('ignores a stale comparison for a previously hovered version', async ({ page }) => {
    let release
    const held = new Promise((resolve) => (release = resolve))
    await openTerm(page, {
      respond: async (route, revisionId) => {
        if (revisionId === 301) await held
        return route.fulfill({
          json: revisionId === 301 ? mockupComparison : latestComparison,
        })
      },
    })
    const card = popover(page)
    await versionRow(page, 1).hover()
    await expect(card.getByRole('status')).toBeVisible()
    await versionButton(page, 2).click()
    await expect(card).toContainText('No later revision to compare.')
    release()
    await page.waitForTimeout(300)
    await expect(card).toContainText('No later revision to compare.')
    await expect(card).not.toContainText('Application Portfolio')
  })

  test('explains identical revisions and unavailable relationship history', async ({ page }) => {
    await openTerm(page, {
      comparisons: {
        301: {
          ...mockupComparison,
          definition: null,
          data_product_relationships: { available: true, added: [], removed: [] },
          changed_field_count: 0,
        },
        302: {
          ...latestComparison,
          older: version1,
          newer: version2,
          data_product_relationships: {
            available: false,
            unavailable_reason:
              'Data product relationships were not recorded for draft revisions that were later replaced or discarded.',
          },
        },
      },
    })
    const card = popover(page)
    await versionButton(page, 1).click()
    await expect(card).toContainText('No changes between these revisions.')
    await expect(card).not.toContainText('Data product relationships')
    await expect(card).toContainText('0 fields changed')
    await versionButton(page, 2).click()
    await expect(card.getByRole('region', { name: 'Data product relationships' })).toContainText(
      'were not recorded for draft revisions',
    )
  })

  test('flips near the viewport edge and scrolls long comparisons', async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1287, height: 768 })
    const longText = Array.from(
      { length: 40 },
      (_, index) => `Paragraph ${index + 1} explains the application scope in more detail.`,
    ).join('\n\n')
    await openTerm(page, {
      comparisons: {
        301: {
          ...mockupComparison,
          definition: { before: publishedDefinition, after: `${draftDefinition}\n\n${longText}` },
        },
        302: latestComparison,
      },
    })
    const row = versionRow(page, 1)
    // Put the row near the bottom of the viewport so the card must open above it.
    await row.evaluate((node) => {
      const top = node.getBoundingClientRect().top + window.scrollY
      window.scrollTo(0, top - window.innerHeight + 90)
    })
    await versionButton(page, 1).click()
    const card = popover(page)
    await expect(card).toContainText('Paragraph 40')
    await expect(card).toHaveClass(/revision-comparison-popover--above/)
    const box = await card.boundingBox()
    const rowBox = await row.boundingBox()
    expect(box.y).toBeGreaterThanOrEqual(0)
    expect(box.y + box.height).toBeLessThanOrEqual(rowBox.y + 1)
    const scroller = card.locator('.revision-comparison-popover__scroll')
    const overflow = await scroller.evaluate((node) => node.scrollHeight - node.clientHeight)
    expect(overflow).toBeGreaterThan(0)
    await scroller.evaluate((node) => node.scrollTo(0, node.scrollHeight))
    await expect(card.locator('.revision-comparison__footer')).toBeInViewport()
    await page.screenshot({ path: testInfo.outputPath('revision-comparison-flipped-long.png') })
  })

  test('adapts to a narrow viewport', async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 390, height: 844 })
    await openTerm(page)
    await versionButton(page, 1).click()
    const card = popover(page)
    await expect(card).toHaveClass(/revision-comparison-popover--sheet/)
    const box = await card.boundingBox()
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(390)
    expect(box.y).toBeGreaterThanOrEqual(0)
    expect(box.y + box.height).toBeLessThanOrEqual(844)
    await page.screenshot({ path: testInfo.outputPath('revision-comparison-390x844.png') })
  })

  test('keeps diff cues readable in the dark theme', async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1287, height: 768 })
    await openTerm(page, { theme: 'dark' })
    await versionRow(page, 1).scrollIntoViewIfNeeded()
    await page.evaluate(() => window.scrollBy(0, -260))
    await versionButton(page, 1).click()
    const card = popover(page)
    await expect(card).toContainText('2 fields changed')
    const background = await card.evaluate((node) => getComputedStyle(node).backgroundColor)
    expect(background).not.toBe('rgb(255, 255, 255)')
    await page.screenshot({ path: testInfo.outputPath('revision-comparison-dark-1287x768.png') })
  })
})

for (const [label, width, height, theme] of [
  ['desktop-light', 1536, 1024, 'light'],
  ['desktop-dark', 1536, 1024, 'dark'],
  ['mobile-light', 390, 844, 'light'],
  ['mobile-dark', 390, 844, 'dark'],
]) {
  test(`retains agent authorship in revision history: ${label}`, async ({ page }, testInfo) => {
    // Human comparison readers see the recorded integration author without substituting the owner.
    await page.setViewportSize({ width, height })
    await openTerm(page, {
      theme,
      comparisons: {
        301: {
          ...mockupComparison,
          newer: { ...version2, created_by: null, creator_agent_id: 73 },
        },
        302: latestComparison,
      },
    })
    await versionButton(page, 1).click()
    const card = popover(page)
    await expect(card).toContainText('Updated by External agent #73')
    await expect(card).not.toContainText('Editor not recorded')
    const box = await card.boundingBox()
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(width)
    expect(box.y + box.height).toBeLessThanOrEqual(height)
    await page.screenshot({ path: testInfo.outputPath(`agent-author-${label}.png`) })
    await page.keyboard.press('Escape')
    await expect(card).not.toBeVisible()
  })
}
