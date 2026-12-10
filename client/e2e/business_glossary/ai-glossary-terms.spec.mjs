import { mkdir } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
import { businessTermsResponse } from '../fixtures/collection-members.mjs'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

const artifactDirectory = process.env.E2E_ARTIFACT_DIR

const user = {
  id: 1,
  username: 'alice',
  firstname: 'Alice',
  lastname: 'Example',
  email: 'alice@example.test',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'admin',
}
const domain = {
  id: 10,
  name: 'Customer services',
  description: 'Products and services for customers.',
  functional_owner_id: 1,
  icon: 'database',
}
const glossary = {
  id: 20,
  name: 'Customer glossary',
  description: 'Terms for customer services.',
  domain_id: 10,
  glossary_owner_id: 1,
  status: 'public',
}
const proposed = [
  {
    term: 'Customer Journey',
    definition: 'The experience a customer has across interactions.',
    source_excerpt: 'customer experience across digital and assisted channels',
    duplicate_status: 'new',
  },
  {
    term: 'Digital Channel',
    definition: 'A digital route through which a customer accesses services.',
    source_excerpt: 'digital and assisted channels',
    duplicate_status: 'new',
  },
  {
    term: 'Service Interaction',
    definition: 'An exchange between a customer and a service provider.',
    source_excerpt: 'customer interactions',
    duplicate_status: 'new',
  },
]

function createdTerm(id, suggestion) {
  return {
    id,
    glossary_id: glossary.id,
    archived: false,
    name: suggestion.name,
    definition: suggestion.definition,
    kind: suggestion.kind ?? 'business_term',
    status: 'draft',
    business_term_owner_id: user.id,
    current: true,
    version: 1,
    published_revision_id: null,
    working_revision_id: id + 100,
    row_version: 1,
    created_at: '2026-10-27T09:00:00',
    updated_at: '2026-10-27T09:00:00',
  }
}

async function captureThemes(page, name) {
  if (!artifactDirectory) return
  await mkdir(artifactDirectory, { recursive: true })
  for (const theme of ['light', 'dark']) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value
    }, theme)
    await page.screenshot({
      path: path.join(artifactDirectory, `ai-glossary-${name}-${theme}.png`),
    })
  }
  await page.evaluate(() => {
    document.documentElement.dataset.theme = 'light'
  })
}

async function expectCenteredCloseButton(dialog) {
  // Keep the close icon centered inside a square, touch-friendly target.
  const close = dialog.getByRole('button', { name: 'Close dialog' })
  const buttonBox = await close.boundingBox()
  const iconBox = await close.locator('svg').boundingBox()
  expect(buttonBox).not.toBeNull()
  expect(iconBox).not.toBeNull()
  expect(buttonBox.width).toBeGreaterThanOrEqual(44)
  expect(buttonBox.height).toBe(buttonBox.width)
  expect(Math.abs(iconBox.x + iconBox.width / 2 - buttonBox.x - buttonBox.width / 2)).toBeLessThan(
    1,
  )
  expect(
    Math.abs(iconBox.y + iconBox.height / 2 - buttonBox.y - buttonBox.height / 2),
  ).toBeLessThan(1)
}

async function openAiTerms(page, collectionContext = false) {
  // Bulk creation belongs to the collection actions menu, separate from glossary metadata actions.
  await page
    .getByRole('tabpanel', { name: collectionContext ? 'Objects & attributes' : 'Business terms' })
    .getByRole('button', { name: 'Add / import', exact: true })
    .click()
  await page
    .getByRole('menu', {
      name: collectionContext ? 'Objects & attributes actions' : 'Business terms actions',
    })
    .getByRole('menuitem', {
      name: collectionContext ? 'Add objects & attributes (AI)' : 'Add multiple terms (AI)',
      exact: true,
    })
    .click()
}

for (const collectionContext of [false, true]) {
  test(`authorized user can analyze, select and add ${collectionContext ? 'business layer items' : 'glossary terms'} in one workflow`, async ({
    page,
  }) => {
    const unexpected = []
    const terms = []
    const suggestions = proposed.map((item, index) => ({
      ...item,
      ...(collectionContext
        ? { kind: index === 0 ? 'business_object' : 'business_attribute' }
        : {}),
    }))
    await page.route('**/api/**', async (route) => {
      const request = route.request()
      const url = new URL(request.url())
      const path = url.pathname.replace('/api', '')
      let body
      // Installation branding is part of normal application bootstrap, not an unexpected AI request.
      if (path === '/branding/public') body = { ...brandingDefaults, revision: 1 }
      else if (path === '/config/public') {
        body = { access_mode: 'private', authentication_enabled: true, registration_enabled: true }
      } else if (path === '/auth/session') body = user
      else if (path === '/auth/providers' && request.method() === 'GET')
        body = { local: true, microsoft: false, google: false }
      else if (path === '/agent/readiness') body = { ready: true }
      else if (path === '/data-products/ownership-tasks/me/summary')
        body = { open: 0, completed: 0 }
      else if (path === '/data-use-contracts/reviews/me/summary')
        body = { pending: 0, approved: 0, rejected: 0, completed_by_me: 0 }
      else if (path === '/glossaries/20') body = glossary
      else if (path === '/domains') body = [domain]
      else if (path === '/users/identities') body = [user]
      else if (path === '/authorization/capabilities') {
        const resourceType = url.searchParams.get('resource_type')
        body = {
          resource_type: resourceType,
          create: resourceType === 'business_term',
          edit: resourceType === 'glossary',
          manage_relationships: false,
        }
      } else if (path === '/business-terms' && request.method() === 'GET')
        body = businessTermsResponse(url, terms)
      else if (path === '/tags/entities/glossary/20' && request.method() === 'GET')
        body = { items: [], total: 0 }
      else if (path === '/tags/entities/glossary/20/permissions')
        body = { can_assign: false, contexts: [] }
      else if (path === '/glossaries/20/business-terms/ai-suggestions') {
        expect(JSON.parse(request.postData()).source_text).toContain('customer experience')
        if (collectionContext) expect(JSON.parse(request.postData()).scope).toBe('business_layer')
        body = { suggestions, total_suggestions: suggestions.length }
      } else if (path === '/glossaries/20/business-terms/bulk') {
        const selected = JSON.parse(request.postData()).terms
        if (collectionContext)
          expect(selected.map((item) => item.kind)).toEqual([
            'business_object',
            'business_attribute',
          ])
        terms.push(...selected.map((item, index) => createdTerm(41 + index, item)))
        body = terms
      } else {
        unexpected.push(`${request.method()} ${path}${url.search}`)
        return route.fulfill({ status: 404, json: { detail: 'No test fixture for this request.' } })
      }
      return route.fulfill({ json: body })
    })

    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.goto(collectionContext ? '/#business-layer/collections/20' : '/#glossary/20')
    await expect(page.getByRole('heading', { name: 'Customer glossary' })).toBeVisible()
    await expect(
      page
        .getByRole('tabpanel', {
          name: collectionContext ? 'Objects & attributes' : 'Business terms',
        })
        .getByRole('button', { name: 'Add / import', exact: true }),
    ).toBeVisible()

    await openAiTerms(page, collectionContext)
    const dialog = page.getByRole('dialog')
    await expect(
      dialog.getByRole('heading', {
        name: collectionContext
          ? 'Add multiple objects & attributes (AI)'
          : 'Add multiple business terms (AI)',
      }),
    ).toBeVisible()
    for (const width of [1440, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      for (const theme of ['light', 'dark']) {
        await page.evaluate((value) => {
          document.documentElement.dataset.theme = value
        }, theme)
        await expectCenteredCloseButton(dialog)
        const close = dialog.getByRole('button', { name: 'Close dialog' })
        await close.hover()
        await expectCenteredCloseButton(dialog)
        await close.focus()
        await expect(close).toBeFocused()
      }
      await captureThemes(page, `${collectionContext ? 'business-layer-' : ''}input-${width}`)
    }
    await page.setViewportSize({ width: 1440, height: 900 })
    await page.evaluate(() => {
      document.documentElement.dataset.theme = 'light'
    })
    await captureThemes(page, `${collectionContext ? 'business-layer-' : ''}input`)
    await dialog.getByRole('button', { name: 'Close dialog' }).click()
    await expect(dialog).toHaveCount(0)
    await openAiTerms(page, collectionContext)
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
    await openAiTerms(page, collectionContext)
    await dialog
      .getByRole('textbox', { name: 'Paste your text here' })
      .fill(
        'Customers expect a consistent customer experience across digital and assisted channels. ' +
          'Service interactions should be simple and support the full customer journey.',
      )
    await dialog.getByRole('button', { name: 'Analyze text' }).click()
    await expect(
      dialog.getByRole('heading', {
        name: collectionContext
          ? 'Review and select objects & attributes'
          : 'Review and select business terms',
      }),
    ).toBeVisible()
    await expect(dialog.locator('tbody tr')).toHaveCount(3)
    if (collectionContext) {
      await expect(dialog.getByRole('columnheader', { name: 'Type', exact: true })).toBeVisible()
      await expect(dialog.getByRole('cell', { name: 'Business Object', exact: true })).toHaveCount(
        1,
      )
      await expect(
        dialog.getByRole('cell', { name: 'Business Attribute', exact: true }),
      ).toHaveCount(2)
    }
    for (const width of [1440, 1920, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      await captureThemes(page, `${collectionContext ? 'business-layer-' : ''}review-${width}`)
      if (collectionContext) {
        const typeLineCounts = await dialog
          .locator('tbody .ai-business-terms-dialog__type')
          .evaluateAll((cells) =>
            cells.map((cell) => {
              const range = document.createRange()
              range.selectNodeContents(cell)
              return [...range.getClientRects()].filter((rect) => rect.width > 0).length
            }),
          )
        expect(typeLineCounts).toEqual([1, 1, 1])
      }
      const box = await dialog.boundingBox()
      if (width >= 1440) expect(box.width).toBe(1200)
      expect(box.x).toBeGreaterThanOrEqual(0)
      expect(box.x + box.width).toBeLessThanOrEqual(width)
    }

    await page.setViewportSize({ width: 390, height: 844 })
    const smallDialog = await dialog.boundingBox()
    expect(smallDialog.width).toBeLessThanOrEqual(390)
    await dialog.getByRole('checkbox', { name: 'Customer Journey' }).check()
    await dialog.getByRole('checkbox', { name: 'Digital Channel' }).check()
    await dialog
      .getByRole('button', {
        name: collectionContext ? 'Add 2 selected items' : 'Add 2 selected terms',
      })
      .click()
    await expect(
      dialog.getByRole('heading', {
        name: collectionContext
          ? 'Objects & attributes added successfully'
          : 'Business terms added successfully',
      }),
    ).toBeVisible()
    await expect(
      dialog.getByText(
        collectionContext
          ? '2 new objects & attributes have been added to this Collection.'
          : '2 new business terms have been added to this glossary.',
      ),
    ).toBeVisible()
    await captureThemes(page, `${collectionContext ? 'business-layer-' : ''}success-mobile`)
    await dialog
      .getByRole('button', { name: collectionContext ? 'View Collection' : 'View glossary' })
      .click()
    await expect(dialog).toHaveCount(0)
    await expect(page.getByRole('link', { name: 'Customer Journey', exact: true })).toBeVisible()
    await expect(page.getByRole('link', { name: 'Digital Channel', exact: true })).toBeVisible()
    expect(unexpected).toEqual([])
    expect(errors).toEqual([])
  })
}
