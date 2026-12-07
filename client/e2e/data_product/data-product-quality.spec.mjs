import { privateAccessMode } from '../fixtures/browser.mjs'
import { legacyProductPublicationDetail } from '../fixtures/data-products.mjs'
import { test, expect } from '@playwright/test'

const user = {
  id: 7,
  username: 'alex',
  firstname: 'Alex',
  lastname: 'Example',
  email: 'alex@example.test',
  role: 'guest',
  roles_and_responsibilities: [],
}
const productBase = {
  name: 'Customer Master',
  definition: 'Trusted customer records.',
  type: 'subject-oriented',
  update_frequency: 'daily',
  data_product_owner_id: 7,
  domain_id: 2,
  certification_status: true,
  status: 'published',
  icon: 'database',
  last_updated: '2026-10-01T00:00:00Z',
}

function assetsFor(productId, count) {
  return Array.from({ length: count }, (_, index) => {
    const id = productId * 100 + index + 1
    return {
      id,
      asset: {
        id,
        asset_type_id: 4,
        name: `customer_table_${index + 1}`,
        display_name: `Customer table ${index + 1}`,
        description: 'Customer records',
        status: 'active',
        origin: 'discovered',
        source_system_id: 3,
        external_id: `customer-${index + 1}`,
        external_qualified_name: `customer.table_${index + 1}`,
        external_url: null,
        metadata_json: null,
        created_at: '2026-10-01T00:00:00',
        updated_at: '2026-10-01T00:00:00',
        first_discovered_at: null,
        last_seen_at: null,
        metadata_updated_at: null,
      },
      asset_type_name: 'Table',
      source_system_name: 'Customer DB',
    }
  })
}

function qualityFor(productId, mode) {
  const count = mode === 'empty' ? 2 : 4
  const links = assetsFor(productId, count)
  const scores =
    mode === 'full'
      ? ['96', '84', '73', '97']
      : mode === 'partial'
        ? ['100', '100', null, null]
        : [null, null]
  const rows = links.map((link, index) => {
    const score = scores[index] ?? null
    const ragStatus =
      score === null
        ? 'unknown'
        : Number(score) >= 95
          ? 'green'
          : Number(score) >= 80
            ? 'amber'
            : 'red'
    return {
      asset: {
        id: link.asset.id,
        name: link.asset.display_name,
        asset_type_id: link.asset.asset_type_id,
        asset_type_name: link.asset_type_name,
        source_system_id: link.asset.source_system_id,
        source_system_name: link.source_system_name,
        data_domain_id: 2,
        data_domain_name: 'Customer',
      },
      score,
      rag_status: ragStatus,
      coverage: score === null ? '0.00' : '100.00',
      critical_failure: false,
      total_checks: mode === 'empty' ? 0 : 3,
      passed_checks:
        mode === 'empty' ? 0 : score === null ? 0 : index === 1 ? 2 : index === 2 ? 1 : 3,
      warned_checks: mode === 'full' && index > 0 ? 1 : 0,
      failed_checks: 0,
      error_checks: 0,
      missing_checks: score === null && mode !== 'empty' ? 3 : 0,
      assessed_at: '2026-10-27T12:00:00',
      latest_execution_at: '2026-10-27T11:00:00',
    }
  })
  const validScores = rows
    .filter((row) => row.score !== null && row.rag_status !== 'unknown')
    .map((row) => Number(row.score))
  const validCount = validScores.length
  const score =
    validCount > 0
      ? (validScores.reduce((total, value) => total + value, 0) / validCount).toFixed(2)
      : null
  const coverage = mode === 'full' ? '100.00' : mode === 'partial' ? '66.67' : '0.00'
  return {
    product_id: productId,
    score,
    rag_status:
      mode === 'empty'
        ? 'unknown'
        : mode === 'partial'
          ? 'unknown'
          : Number(score) < 80
            ? 'red'
            : Number(score) < 95
              ? 'amber'
              : 'green',
    coverage,
    asset_coverage: ((validCount / count) * 100).toFixed(2),
    total_assets: count,
    assets_with_valid_assessments: validCount,
    assets_without_assessments: 0,
    assets_with_unknown_assessments: count - validCount,
    total_checks: mode === 'empty' ? 0 : count * 3,
    passed_checks: rows.reduce((total, row) => total + row.passed_checks, 0),
    warned_checks: rows.reduce((total, row) => total + row.warned_checks, 0),
    failed_checks: rows.reduce((total, row) => total + row.failed_checks, 0),
    error_checks: 0,
    missing_checks: rows.reduce((total, row) => total + row.missing_checks, 0),
    assessed_at: '2026-10-27T12:00:00',
    assets: rows,
    contributing_assets: rows.filter((row) => row.rag_status !== 'unknown'),
    unknown_assets: rows.filter((row) => row.rag_status === 'unknown').map((row) => row.asset),
  }
}

async function setup(page) {
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace('/api', '')
    const productId = Number(path.split('/')[2])
    let body = []
    if (path === '/auth/session') body = user
    // Personal navigation counters must use their current typed response contracts.
    else if (path === '/data-products/ownership-tasks/me/summary') body = { open: 0, completed: 0 }
    else if (path === '/data-use-contracts/reviews/me/summary')
      body = { pending: 0, approved: 0, rejected: 0, completed_by_me: 0 }
    else if (path === '/me/favorites/data-products') body = []
    else if (/^\/data-products\/[789]\/publication-detail$/.test(path))
      body = legacyProductPublicationDetail(productId)
    else if (
      path === '/data-products/7' ||
      path === '/data-products/8' ||
      path === '/data-products/9'
    )
      body = { ...productBase, id: productId, name: `${productBase.name} ${productId}` }
    else if (path === '/domains/2')
      body = { id: 2, name: 'Customer', description: 'Customer data', functional_owner_id: 7 }
    else if (path === '/users') body = [user]
    else if (path === '/data-products/7/assets') body = { items: assetsFor(7, 4), total: 4 }
    else if (path === '/data-products/8/assets') body = { items: assetsFor(8, 4), total: 4 }
    else if (path === '/data-products/9/assets') body = { items: assetsFor(9, 2), total: 2 }
    else if (path === '/data-quality/products/7/assessment') body = qualityFor(7, 'full')
    else if (path === '/data-quality/products/8/assessment') body = qualityFor(8, 'partial')
    else if (path === '/data-quality/products/9/assessment') body = qualityFor(9, 'empty')
    else if (/^\/data-quality\/assets\/\d+\/score-details$/.test(path)) {
      const assetId = Number(path.split('/')[3])
      const asset = qualityFor(7, 'full').assets.find((row) => row.asset.id === assetId)
      body = {
        ...asset,
        scope: 'direct',
        checks: Array.from({ length: 3 }, (_, index) => ({
          id: index + 1,
          name: `Customer identifiers ${index + 1}`,
          severity: 'high',
          weight: '1',
          outcome: 'pass',
          result: {
            id: index + 1,
            check_id: index + 1,
            execution_id: 1,
            outcome: 'pass',
            record_status: 'current',
            measured_value: '96',
            measured_value_json: { unit: 'percent' },
            threshold_json: { minimum: 95, unit: 'percent' },
            message: null,
            executed_at: '2026-10-27T11:00:00',
            created_at: '2026-10-27T11:00:00',
          },
        })),
        offset: 0,
        limit: 5,
      }
    } else if (path.startsWith('/tags/entities/')) body = { items: [], total: 0 }
    else if (path.includes('/comments')) body = { items: [], total: 0 }
    await route.fulfill({ json: body })
  })
  await privateAccessMode(page)
}

test('Data Product quality summary, detail navigation, and responsive visual states', async ({
  page,
}) => {
  await setup(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#products/7')

  const card = page.locator('.data-quality-card')
  await expect(card).toContainText('87.5%')
  await expect(card).toContainText('Needs attention')
  await expect(card.locator('.data-quality-card__metrics')).toContainText('12')
  await expect(page.locator('.data-assets-table thead')).toContainText('Quality')
  await expect(page.locator('.data-assets-table__quality')).toHaveCount(4)
  // Keep the historical publication baselines and review the shared-frame presentation separately.
  await expect(page).toHaveScreenshot(
    'data-product-quality-desktop-publication-v1-shared-frame-v3.png',
    {
      animations: 'disabled',
      fullPage: false,
    },
  )

  await page.locator('.data-assets-table__quality').first().click()
  const assetDialog = page.getByRole('dialog', { name: 'Customer table 1', exact: true })
  await expect(assetDialog).toBeVisible()
  await expect(assetDialog).toContainText('96%')
  await expect(assetDialog.locator('tbody tr')).toHaveCount(3)
  await expect(page).toHaveScreenshot(
    'data-asset-quality-modal-publication-v1-shared-frame-v3.png',
    {
      animations: 'disabled',
    },
  )
  await expect(assetDialog.getByRole('link')).toHaveAttribute(
    'href',
    '#assets/701?tab=data-quality',
  )
  await page.keyboard.press('Escape')
  await expect(assetDialog).not.toBeVisible()

  await page.getByRole('button', { name: /View quality details/ }).click()
  const dialog = page.getByRole('dialog', { name: 'Data quality details' })
  await expect(dialog).toBeVisible()
  await expect(dialog.locator('tbody tr')).toHaveCount(4)
  await dialog.getByRole('link', { name: 'Customer table 1' }).click()
  await expect(page).toHaveURL(/#assets\/701/)
})

test('partial and missing Data Product coverage stays explicit in light and dark themes', async ({
  page,
}) => {
  await setup(page)
  await page.setViewportSize({ width: 1440, height: 900 })
  await page.goto('/#products/8')
  const card = page.locator('.data-quality-card')
  await expect(card).toContainText('100%')
  await expect(card).toContainText('Insufficient coverage')
  await expect(card).toContainText('2 of 4 Assets assessed')
  await expect(page.locator('.data-assets-table__quality').nth(2)).toContainText('Not assessed')
  await expect(card).toHaveScreenshot('data-product-quality-partial-card-shared-frame-v3.png', {
    animations: 'disabled',
  })

  await page.emulateMedia({ colorScheme: 'dark' })
  await expect(page.locator('html')).toHaveAttribute('data-theme', 'dark')
  await expect(card).toHaveScreenshot('data-product-quality-dark-card-shared-frame-v3.png', {
    animations: 'disabled',
  })

  await page.setViewportSize({ width: 390, height: 844 })
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
  await expect(card).toHaveScreenshot('data-product-quality-narrow-card-shared-frame-v3.png', {
    animations: 'disabled',
  })

  await page.goto('/#products/9')
  const emptyCard = page.locator('.data-quality-card')
  await expect(emptyCard).toContainText('Not assessed')
  await expect(emptyCard).toContainText('Quality assessments are unavailable')
  await expect(emptyCard.locator('[role="progressbar"]')).toHaveCount(0)
  await expect(emptyCard.locator('.data-quality-card__metrics')).toHaveCount(0)
})

test('review score links to dimension explanations and revision history', async ({ page }) => {
  // The signed-in detail uses the current Quality fixture and a separate advisory review response.
  await setup(page)
  const summary = {
    id: 2,
    product_revision: productBase.last_updated,
    product_status: 'published',
    published_version: '1.1.0',
    status: 'completed',
    average_score: 7.8,
    completed_at: '2026-11-24T12:00:00Z',
    dimensions_completed: 5,
    provisional: false,
  }
  const previous = {
    ...summary,
    id: 1,
    product_revision: '2026-09-15T12:00:00Z',
    published_version: '1.0.0',
    average_score: 6.2,
    completed_at: '2026-10-27T12:00:00Z',
  }
  const pending = {
    ...summary,
    id: 3,
    product_revision: '2026-11-25T12:00:00Z',
    published_version: '1.2.0',
    status: 'running',
    average_score: null,
    completed_at: null,
    dimensions_completed: 2,
  }
  const findings = [
    ['business_context', 8.4, 'Purpose and audience are clear. Two fields need descriptions.'],
    ['data_quality', 9, '18 of 20 checks passed. Two checks need attention.'],
    ['logical_model_business_layer', 6.5, 'Customer is mapped. Segment has no business term.'],
    ['lineage', 8, 'Source lineage is available for four Assets.'],
    [
      'physical_asset_structure',
      7,
      'One fact and three dimensions. One technical join needs documentation.',
    ],
  ].map(([dimension, score, motivation]) => ({
    dimension,
    score,
    motivation,
    confidence: 'high',
    provisional: false,
    criteria: [
      {
        id: 'coverage_of_key_concepts',
        assessment: 'assessed',
        score: 8,
        finding: 'Customer ID is documented for the primary output.',
      },
    ],
    evidence_gaps: ['A description for Customer Segment was unavailable.'],
    suggested_improvements: ['Define the Customer Segment term.'],
  }))
  const historyScores = (dimensions) =>
    Object.fromEntries(
      dimensions.map(({ dimension, score, motivation, provisional }) => [
        dimension,
        { score, motivation, provisional },
      ]),
    )
  const olderMotivation = 'Segment and Status have no linked business terms.'
  const previousFindings = findings.map((finding, index) => ({
    ...finding,
    score: [7.0, 7.5, 4.5, 6.0, 6.0][index],
    motivation:
      finding.dimension === 'logical_model_business_layer' ? olderMotivation : finding.motivation,
  }))
  let initialError = false
  let noHistory = false
  await page.route('**/api/data-products/7/reviews?*', async (route) => {
    const params = new URL(route.request().url()).searchParams
    const sidebar = params.has('summary_only')
    if (!sidebar && initialError) {
      initialError = false
      return route.fulfill({ status: 503, json: { detail: 'Temporarily unavailable' } })
    }
    if (noHistory) {
      return route.fulfill({
        json: {
          product_name: 'Customer Master 7',
          product_revision: pending.product_revision,
          latest_submission: null,
          latest_completed: null,
          history: [],
          total: 0,
          selected: null,
          dimensions: [],
        },
      })
    }
    const selected = { 1: previous, 3: pending }[params.get('review_id')] ?? summary
    await route.fulfill({
      json: {
        product_name: 'Customer Master 7',
        product_revision: pending.product_revision,
        latest_submission: pending,
        latest_completed: summary,
        history: sidebar
          ? []
          : [
              { ...pending, scores: historyScores(findings.slice(0, 2)) },
              { ...summary, scores: historyScores(findings) },
              { ...previous, scores: historyScores(previousFindings) },
            ],
        total: 3,
        selected: sidebar ? null : selected,
        dimensions: sidebar
          ? []
          : selected.id === 1
            ? previousFindings
            : findings.slice(0, selected.dimensions_completed),
      },
    })
  })

  for (const [theme, width, height] of [
    ['light', 1440, 1320],
    ['dark', 1440, 1320],
    ['light', 390, 844],
    ['dark', 390, 844],
  ]) {
    await page.setViewportSize({ width, height })
    await page.emulateMedia({ colorScheme: theme })
    await page.goto('/#products/7')
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    const card = page.getByRole('region', { name: 'Data Product review' })
    await expect(card).toContainText('7.8')
    await expect(card).toContainText('Previous revision')
    const quality = page.locator('.data-quality-card')
    await expect(quality).toContainText('87.5%')
    const [reviewBox, qualityBox] = await Promise.all([card.boundingBox(), quality.boundingBox()])
    expect(reviewBox.y + reviewBox.height).toBeLessThan(qualityBox.y)
    if (width > 800 && process.env.E2E_ARTIFACT_DIR) {
      await page.screenshot({
        path: `${process.env.E2E_ARTIFACT_DIR}/detail-${theme}-${width}.png`,
      })
    }
    await card.getByRole('link', { name: 'View review' }).click()
    await expect(page).toHaveURL(/#products\/7\/review$/)
    await expect(
      page.getByRole('heading', { name: 'Data Product review', exact: true }),
    ).toBeVisible()
    await expect(page.locator('.review-dimension')).toHaveCount(5)
    const overall = page.getByRole('progressbar', { name: 'Overall review score', exact: true })
    await expect(overall).toHaveAttribute('aria-valuenow', '7.8')
    await expect(overall).toHaveAttribute('aria-valuemax', '10')
    expect(
      (await overall.locator('span').boundingBox()).width / (await overall.boundingBox()).width,
    ).toBeCloseTo(0.78, 2)
    await expect(page.locator('.review-average')).toHaveText('7.8 / 10')
    const dimensions = page.locator('.review-dimension')
    for (const [index, finding] of findings.entries()) {
      const dimension = dimensions.nth(index)
      await expect(dimension.locator('.review-dimension__score')).toHaveText(
        `${finding.score.toFixed(1)} / 10`,
      )
      await expect(dimension.getByRole('progressbar')).toHaveAttribute(
        'aria-valuenow',
        String(finding.score),
      )
      await expect(dimension.locator('.marketplace-status-badge')).toHaveText(
        finding.score < 4 ? 'Needs improvement' : finding.score < 7 ? 'Developing' : 'Strong',
      )
    }
    await expect(page.locator('.review-improvements li')).toHaveCount(1)
    await expect(page.locator('.review-improvements')).toContainText(
      'Define the Customer Segment term.',
    )
    const disclosure = page.locator('summary').filter({ hasText: 'Business context' })
    await disclosure.focus()
    await expect(disclosure).toBeFocused()
    await disclosure.press('Enter')
    await expect(
      page.locator('details[open]').getByText('Customer ID is documented for the primary output.'),
    ).toBeVisible()
    await expect(page.getByRole('heading', { name: 'Evidence gaps' })).toBeVisible()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    if (process.env.E2E_ARTIFACT_DIR) {
      await page.screenshot({
        path: `${process.env.E2E_ARTIFACT_DIR}/review-${theme}-${width}.png`,
        fullPage: true,
      })
    }
    await disclosure.press('Enter')
    const history = page.getByRole('table', { name: 'Review history' })
    await expect(history.getByRole('row')).toHaveCount(4)
    await expect(history.getByRole('columnheader')).toHaveCount(8)
    await expect(history.getByRole('row').nth(1)).toContainText('2 of 5 dimensions assessed')
    const olderScore = history.getByRole('button', { name: /v1\.0\.0 · Logical model.*4.5/ })
    const tooltip = page.getByRole('tooltip')
    if (width > 800) {
      await history.getByRole('button', { name: /v1\.0\.0 · Overall · 6.2/ }).hover()
      await expect(tooltip).toContainText('Average of five dimensions.')
      await olderScore.hover()
      await expect(tooltip).toContainText(olderMotivation)
      if (process.env.E2E_ARTIFACT_DIR) {
        await page.screenshot({
          path: `${process.env.E2E_ARTIFACT_DIR}/history-hover-${theme}-${width}.png`,
          animations: 'disabled',
        })
      }
      await tooltip.hover()
      await expect(tooltip).toBeVisible()
      await page.keyboard.press('Escape')
      await expect(tooltip).toBeHidden()
    }
    await olderScore.focus()
    await expect(tooltip).toContainText(olderMotivation)
    await olderScore.press('Escape')
    await expect(tooltip).toBeHidden()
    await expect(olderScore).toBeFocused()
    await olderScore.press('Enter')
    await expect(tooltip).toContainText(olderMotivation)
    await olderScore.press('Escape')
    await olderScore.click()
    await expect(tooltip).toContainText(olderMotivation)
    if (width < 800 && process.env.E2E_ARTIFACT_DIR) {
      await page.screenshot({
        path: `${process.env.E2E_ARTIFACT_DIR}/history-tooltip-${theme}-${width}.png`,
        animations: 'disabled',
      })
    }
    const previousRevision = history.getByRole('button', { name: /^v1\.0\.0, submitted/ })
    await previousRevision.click()
    await expect(previousRevision).toHaveAttribute('aria-current', 'true')
    await expect(page.locator('.review-average')).toHaveText('6.2 / 10')
    await page.getByRole('button', { name: 'View latest submission' }).click()
    await expect(
      page.getByRole('status').filter({ hasText: '2 of 5 dimensions assessed' }),
    ).toBeVisible()
    await expect(page.locator('.review-dimension')).toHaveCount(2)
    await page.getByRole('link', { name: 'Back to data product' }).click()
    await expect(card).toBeVisible()
  }
  initialError = true
  await page.goto('/#products/7/review')
  await expect(
    page.getByRole('alert').filter({ hasText: 'The review could not be loaded.' }),
  ).toBeVisible()
  await page.getByRole('button', { name: 'Retry', exact: true }).click()
  await expect(page.locator('.review-dimension')).toHaveCount(5)
  await page.getByRole('link', { name: 'Back to data product' }).click()
  noHistory = true
  await page.goto('/#products/7/review')
  await expect(page.getByText('No Data Product reviews are available yet.')).toBeVisible()
})

test('authorized readers can retry a failed review without losing completed findings', async ({
  page,
}) => {
  // Keep the same failed revision selected while the resumed worker moves through its states.
  await setup(page)
  let canRetry = false
  let status = 'failed'
  let finishRequest
  const retryPending = new Promise((resolve) => {
    finishRequest = resolve
  })
  const revision = productBase.last_updated
  const partial = {
    dimension: 'business_context',
    score: 8.4,
    motivation: 'Purpose and audience are clear.',
    confidence: 'high',
    provisional: false,
    criteria: [],
    evidence_gaps: [],
    suggested_improvements: [],
  }
  let attempts = 0
  await page.route('**/api/data-products/7/reviews?*', (route) => {
    const complete = status === 'completed'
    const selected = {
      id: 81,
      product_revision: revision,
      product_status: 'published',
      published_version: '1.1.0',
      status,
      average_score: complete ? 7.8 : null,
      completed_at: complete ? revision : null,
      dimensions_completed: complete ? 5 : 1,
      provisional: false,
    }
    return route.fulfill({
      json: {
        product_name: 'Customer Master 7',
        product_revision: revision,
        latest_submission: selected,
        latest_completed: complete ? selected : null,
        history: [selected],
        total: 1,
        selected,
        dimensions: [partial],
        can_retry: canRetry && status === 'failed',
      },
    })
  })
  await page.route('**/api/data-products/7/reviews/81/retry', async (route) => {
    expect(route.request().method()).toBe('POST')
    if (++attempts === 1) return route.fulfill({ status: 503, json: { detail: 'Unavailable' } })
    await retryPending
    status = 'queued'
    return route.fulfill({ status: 204 })
  })

  await page.goto('/#products/7/review?review=81')
  const button = page.getByRole('button', { name: 'Retry review', exact: true })
  await expect(page.getByRole('status').filter({ hasText: 'Review failed' })).toBeVisible()
  await expect(button).toHaveCount(0)
  canRetry = true
  await page.reload()
  await expect(button).toBeEnabled()
  await page.locator('.review-dimension summary').click()

  for (const [theme, width] of [
    ['light', 1440],
    ['dark', 1440],
    ['light', 390],
    ['dark', 390],
  ]) {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 1000 })
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await button.focus()
    await expect(button).toBeFocused()
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    if (process.env.E2E_ARTIFACT_DIR) {
      await page.screenshot({
        path: `${process.env.E2E_ARTIFACT_DIR}/review-retry-${theme}-${width}.png`,
        animations: 'disabled',
      })
    }
  }

  await button.press('Enter')
  await expect(page.getByRole('alert')).toContainText('The review could not be retried')
  await button.click()
  await expect(page.getByRole('button', { name: 'Retrying…' })).toBeDisabled()
  finishRequest()
  await expect(page.getByRole('status').filter({ hasText: 'Review queued' })).toBeVisible()
  await expect(page.getByText(partial.motivation)).toBeVisible()
  status = 'completed'
  await expect(page.locator('.review-average')).toHaveText('7.8 / 10')
  await expect(button).toHaveCount(0)
  expect(attempts).toBe(2)
})
