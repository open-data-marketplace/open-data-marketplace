import { test, expect } from '../fixtures/browser.mjs'
import { businessTermsResponse } from '../fixtures/collection-members.mjs'
import brandingDefaults from '../../src/services/generated/branding_defaults.json' with { type: 'json' }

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
const domain = { id: 10, name: 'Customer', description: '', functional_owner_id: 1 }
const collection = {
  id: 20,
  name: 'Customer foundations',
  description: 'Shared customer concepts',
  domain_id: 10,
  glossary_owner_id: 1,
  status: 'public',
  is_collection: true,
}

test.beforeEach(async ({ page }) => {
  // Read-only fixtures expose authenticated creation without changing the local catalogue.
  await page.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    const path = url.pathname.replace(/^\/api/, '')
    if (route.request().method() !== 'GET')
      return route.fulfill({ status: 405, json: { detail: 'Read-only hero validation' } })
    // Hero comparison uses the same installation identity without depending on a live API.
    if (path === '/branding/public')
      return route.fulfill({ json: { ...brandingDefaults, revision: 1 } })
    if (path === '/config/public')
      return route.fulfill({
        json: { access_mode: 'private', authentication_enabled: true, registration_enabled: true },
      })
    if (path === '/auth/session') return route.fulfill({ json: user })
    if (path === '/agent/readiness') return route.fulfill({ json: { ready: false } })
    if (path === '/glossaries') return route.fulfill({ json: [collection] })
    if (path === '/glossaries/20') return route.fulfill({ json: collection })
    if (path === '/glossaries/20/terms') return route.fulfill({ json: { items: [], total: 0 } })
    if (path === '/domains') return route.fulfill({ json: [domain] })
    if (path === '/domains/10') return route.fulfill({ json: domain })
    if (path === '/users/identities') return route.fulfill({ json: [user] })
    if (path === '/users/search')
      return route.fulfill({
        json: { items: [{ ...user, display_name: 'Alice Example' }], total: 1 },
      })
    if (path === '/business-rules/management-domains')
      return route.fulfill({ json: [{ id: domain.id, name: domain.name }] })
    if (path.startsWith('/business-rules/lookups/')) {
      // Controlled lookup states validate the shared dialog without persisting relationships.
      const search = url.searchParams.get('search') ?? ''
      if (search === 'error')
        return route.fulfill({ status: 503, json: { detail: 'Lookup temporarily unavailable' } })
      return route.fulfill({
        json: {
          items:
            search === 'no-match' ? [] : [{ id: 1, name: 'Customer', context: 'Customer model' }],
          total: search === 'no-match' ? 0 : 1,
          offset: 0,
          limit: 25,
        },
      })
    }
    if (path === '/business-rules')
      return route.fulfill({
        json: {
          items: [],
          total: 0,
          summary: { rule_count: 0, domain_count: 0, linked_check_rule_count: 0 },
        },
      })
    if (path === '/authorization/capabilities/batch')
      return route.fulfill({
        json: {
          resource_type: url.searchParams.get('resource_type'),
          items: [{ resource_id: 20, capabilities: { edit: true, delete: true } }],
        },
      })
    if (path === '/authorization/capabilities/domains')
      // Creation choices retain the fixture's domain authority while exercising the real editor.
      return route.fulfill({
        json: {
          resource_type: url.searchParams.get('resource_type'),
          items: [
            { resource_id: domain.id, capabilities: { create: true, manage_ownership: true } },
          ],
        },
      })
    if (path === '/authorization/capabilities')
      return route.fulfill({
        json: {
          resource_type: url.searchParams.get('resource_type'),
          create: true,
          edit: true,
          manage_ownership: true,
        },
      })
    if (path === '/tags' || path === '/critical-data-elements')
      return route.fulfill({ json: { items: [], total: 0 } })
    if (path.startsWith('/business-terms'))
      return route.fulfill({ json: businessTermsResponse(url, []) })
    return route.fulfill({ status: 404, json: { detail: 'No fixture for this read' } })
  })
})

async function heroGeometry(page) {
  // Compare the actual overview and create geometry, including themed artwork and icon treatment.
  return page.locator('.entity-hero--bleed').evaluate((hero) => {
    const breadcrumb = hero.querySelector('.app-breadcrumb').getBoundingClientRect()
    const icon = hero.querySelector('.entity-hero-icon')
    const glyph = icon.querySelector('svg')
    return {
      x: hero.getBoundingClientRect().x,
      width: hero.getBoundingClientRect().width,
      background: getComputedStyle(hero).background,
      breadcrumbX: breadcrumb.x,
      breadcrumbY: breadcrumb.y,
      icon: icon.dataset.entityIcon,
      iconWidth: icon.getBoundingClientRect().width,
      iconColor: getComputedStyle(glyph).color,
      iconBackground: getComputedStyle(icon).backgroundColor,
    }
  })
}

for (const subject of ['business-layer', 'business-rules']) {
  test(`${subject} creation matches its overview hero across widths and themes`, async ({
    page,
  }, testInfo) => {
    test.setTimeout(120000)
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    for (const theme of ['light', 'dark']) {
      for (const [width, height] of [
        [1440, 900],
        [1920, 1080],
        [1024, 900],
        [768, 1024],
        [390, 844],
        [320, 800],
      ]) {
        await page.setViewportSize({ width, height })
        await page.goto(`/#${subject}`)
        await page.evaluate((value) => localStorage.setItem('marketplace-appearance', value), theme)
        await page.reload()
        await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
        await expect(page.locator('.entity-hero--bleed h1')).toBeVisible()
        const overview = await heroGeometry(page)
        if (subject === 'business-rules') {
          // Catalogue creation uses the shared white action and keeps its keyboard navigation.
          const create = page.getByRole('link', { name: '+ Create business rule', exact: true })
          const colors = await create.evaluate((link) => {
            const sample = document.createElement('span')
            link.append(sample)
            sample.style.backgroundColor = 'var(--standard-action-background)'
            const normal = getComputedStyle(sample).backgroundColor
            sample.style.backgroundColor = 'var(--standard-action-hover-background)'
            const hover = getComputedStyle(sample).backgroundColor
            sample.remove()
            return { normal, hover }
          })
          await page.mouse.move(0, 0)
          await expect(create).toHaveCSS('background-color', colors.normal)
          await create.hover()
          await expect(create).toHaveCSS('background-color', colors.hover)
          await create.focus()
          await expect(create).toBeFocused()
          await page.screenshot({
            path: testInfo.outputPath(`overview-action-${width}-${theme}.png`),
          })
          await create.click()
        } else await page.goto(`/#${subject}/create`)
        const title =
          subject === 'business-layer' ? 'Create business object' : 'Create business rule'
        await expect(
          page.getByRole('heading', { level: 1, name: title, exact: true }),
        ).toBeVisible()
        const editor =
          subject === 'business-layer' ? 'form.business-term-form' : '.rule-editor form'
        await expect(page.locator(editor)).toBeVisible()
        const created = await heroGeometry(page)
        const { background: overviewBackground, ...overviewLayout } = overview
        const { background: createdBackground, ...createdLayout } = created
        expect(createdLayout).toEqual(overviewLayout)
        // Business objects use their quiet editor surface; business-rule creation keeps its artwork.
        if (subject === 'business-layer') {
          expect(overviewBackground).toContain('hero-business-layer-calm.svg')
          expect(createdBackground).not.toContain('url(')
        } else expect(createdBackground).toBe(overviewBackground)
        expect(overview.x).toBe(0)
        expect(overview.width).toBe(width)
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        )
        await expect(page.locator('h1')).toHaveCount(1)
        await expect(page.locator('.entity-hero--bleed .app-breadcrumb')).toHaveAttribute(
          'data-breadcrumb-placement',
          'integrated',
        )
        await page.screenshot({
          path: testInfo.outputPath(`create-${width}-${theme}.png`),
          fullPage: true,
        })
      }
    }
    // The form and parent navigation remain keyboard accessible after the hero change.
    const parent = page.locator(`.entity-hero--bleed a[href="#${subject}"]`)
    await parent.focus()
    await expect(parent).toBeFocused()
    await parent.hover()
    if (subject === 'business-layer') {
      await page.locator('#business-term-kind').click()
      await page.getByRole('option', { name: 'Business Attribute', exact: true }).click()
      await expect(page.locator('h1')).toHaveText('Create business attribute')
      await expect(page.locator('.entity-hero-icon')).toHaveAttribute('data-entity-icon', 'shapes')
    }
    await parent.click()
    if (subject === 'business-layer') {
      await page.getByRole('dialog', { name: 'Discard unsaved changes?' }).waitFor()
      await page.getByRole('button', { name: 'Discard changes', exact: true }).click()
    }
    await expect(page).toHaveURL(new RegExp(`#${subject}$`))
    expect(errors).toEqual([])
  })
}

test('relationship pickers share search styling, keyboard focus and query behavior', async ({
  page,
}, testInfo) => {
  // All three dialogs use the same compact field as Marketplace's existing tag search experience.
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  for (const theme of ['light', 'dark']) {
    for (const width of [1440, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/#business-rules/create')
      await page.evaluate((value) => localStorage.setItem('marketplace-appearance', value), theme)
      await page.reload()
      for (const action of ['+ Add entities', '+ Add attributes', '+ Link checks']) {
        await page.getByRole('button', { name: action, exact: true }).click()
        const dialog = page.getByRole('dialog')
        const search = dialog.getByRole('searchbox', { name: 'Search names or context' })
        await expect(search).toBeFocused()
        await expect(search).toHaveCSS('outline-style', 'none')
        await expect(dialog.locator('.domain-search--compact .icon')).toBeVisible()
        await expect(search).toHaveAttribute('maxlength', '255')
        await expect(dialog.getByRole('checkbox')).toHaveCount(1)
        expect(
          await dialog.locator('.domain-search').evaluate((field) => {
            const bounds = field.getBoundingClientRect(),
              parent = field.closest('dialog').getBoundingClientRect()
            return bounds.width > 0 && bounds.left >= parent.left && bounds.right <= parent.right
          }),
        ).toBe(true)
        await search.fill('Customer')
        await expect(dialog.getByRole('checkbox')).toHaveCount(1)
        await page.screenshot({
          path: testInfo.outputPath(`picker-${action.replaceAll(' ', '-')}-${width}-${theme}.png`),
        })
        await search.fill('no-match')
        await expect(dialog.getByText('No matching choices.', { exact: true })).toBeVisible()
        await search.fill('error')
        await expect(dialog.getByRole('alert')).toContainText('Lookup temporarily unavailable')
        await search.fill('Customer')
        await expect(dialog.getByRole('checkbox')).toHaveCount(1)
        // Native search inputs consume Escape to clear text; move to the next dialog control first.
        await page.keyboard.press('Tab')
        await page.keyboard.press('Escape')
        await expect(dialog).toHaveCount(0)
        await expect(page.getByRole('button', { name: action, exact: true })).toBeFocused()
      }
    }
  }
  expect(errors).toEqual([])
})

test('Business Rule field focus matches the standard Business layer form', async ({
  page,
}, testInfo) => {
  // Native and searchable fields retain the same restrained, visible focus treatment as other editors.
  for (const theme of ['light', 'dark']) {
    for (const width of [1440, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/#business-layer/create')
      await page.evaluate((value) => localStorage.setItem('marketplace-appearance', value), theme)
      await page.reload()
      const reference = page.locator('#business-term-name')
      await reference.focus()
      const expected = await reference.evaluate((field) => {
        const style = getComputedStyle(field)
        return {
          width: style.outlineWidth,
          offset: style.outlineOffset,
          color: style.outlineColor,
          border: style.borderTopColor,
        }
      })
      await page.goto('/#business-rules/create')
      const ruleForm = page.locator('.rule-editor form')
      await expect(ruleForm).toBeVisible()
      for (const name of [
        'name',
        'code',
        'description',
        'expression_language',
        'expression',
        'rule_type',
        'data_domain_id',
        'status',
        'severity',
        'rule_key',
        'change_reason',
      ]) {
        const field = ruleForm.locator(`[name="${name}"]`)
        await field.focus()
        if (['name', 'description', 'rule_type'].includes(name))
          await page.screenshot({
            path: testInfo.outputPath(`focus-${name}-${width}-${theme}.png`),
          })
        await expect(field).toHaveCSS('outline-width', expected.width)
        await expect(field).toHaveCSS('outline-offset', expected.offset)
        await expect(field).toHaveCSS('outline-color', expected.color)
        await expect(field).toHaveCSS('border-top-color', expected.border)
      }
      for (const label of ['Owner', 'Steward']) {
        const field = page.getByRole('combobox', { name: label, exact: true })
        await field.focus()
        await expect(field).toHaveCSS('outline-width', expected.width)
        await expect(field).toHaveCSS('outline-offset', expected.offset)
      }
    }
  }
})

test('Business Rules filters preserve visible focus across search and selectors', async ({
  page,
}, testInfo) => {
  // Native controls keep their single focused border and the Domain picker uses the shared outline.
  for (const theme of ['light', 'dark']) {
    for (const width of [1440, 768, 390]) {
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/#business-terms')
      await page.evaluate((value) => localStorage.setItem('marketplace-appearance', value), theme)
      await page.reload()
      await page.getByRole('searchbox', { name: 'Search business terms' }).focus()
      const reference = page.locator('.business-terms-filter-search')
      await expect(reference).toHaveCSS('outline-style', 'solid')
      const focusColor = await reference.evaluate((field) => getComputedStyle(field).borderTopColor)
      await page.goto('/#business-rules')
      const filters = page.locator('.business-rules__filters')
      const search = filters.getByRole('searchbox', { name: 'Search business rules' })
      await search.focus()
      await page.screenshot({ path: testInfo.outputPath(`filter-search-${width}-${theme}.png`) })
      await expect(filters.locator('.business-rules__search')).toHaveCSS('outline-style', 'solid')
      await expect(filters.locator('.business-rules__search')).toHaveCSS(
        'border-top-color',
        focusColor,
      )
      await expect(search).toHaveCSS('outline-style', 'none')
      await expect(search).toHaveCSS('border-top-width', '0px')
      // Tablet and phone layouts keep the search visible while collapsing secondary filters.
      const toggle = filters.getByRole('button', { name: 'Filters', exact: true })
      if (await toggle.isVisible()) await toggle.click()
      const domain = filters.locator('#business-rules-domain-filter-trigger')
      await page.keyboard.press('Tab')
      await domain.focus()
      await expect(domain).toHaveCSS('outline-style', 'solid')
      await expect(domain).toHaveCSS('outline-color', focusColor)
      for (const name of [
        'Status',
        'Logical Entities',
        'Logical Attributes',
        'Data Quality Checks',
      ]) {
        const field = filters.getByRole('combobox', { name, exact: true })
        await field.focus()
        await expect(field).toHaveCSS('outline-style', 'solid')
        await expect(field).toHaveCSS('border-top-width', '1px')
        await expect(field).toHaveCSS('border-top-color', focusColor)
      }
      await page.screenshot({ path: testInfo.outputPath(`filter-select-${width}-${theme}.png`) })
      await filters.getByRole('combobox', { name: 'Status', exact: true }).selectOption('draft')
      await expect(filters.getByRole('combobox', { name: 'Status', exact: true })).toHaveValue(
        'draft',
      )
      await filters.getByRole('button', { name: 'Clear all', exact: true }).click()
      await expect(filters.getByRole('combobox', { name: 'Status', exact: true })).toHaveValue('')
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
    }
  }
})

test('Business layer opens Collections first and scopes creation to the active tab', async ({
  page,
}, testInfo) => {
  test.setTimeout(120000)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  // The first tab is the entry view; keyboard navigation and reload retain predictable catalogue behavior.
  for (const theme of ['light', 'dark']) {
    for (const width of [1440, 1920, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/#business-layer')
      await page.evaluate((value) => localStorage.setItem('marketplace-appearance', value), theme)
      await page.reload()
      const tabs = page.getByRole('tablist', { name: 'Business layer views' })
      const collections = tabs.getByRole('tab', { name: 'Collections', exact: true })
      const items = tabs.getByRole('tab', { name: 'Objects & attributes', exact: true })
      await expect(tabs.getByRole('tab')).toHaveText(['Collections', 'Objects & attributes'])
      await expect(collections).toHaveAttribute('aria-selected', 'true')
      await expect(collections).toHaveAttribute('tabindex', '0')
      await expect(page.locator('#business-layer-collections')).toBeVisible()
      await expect(page.locator('#business-layer-items')).toBeHidden()
      await expect(
        page.getByRole('link', { name: 'Customer foundations', exact: true }),
      ).toBeVisible()
      const collectionAction = page.getByRole('button', { name: 'Create collection', exact: true })
      await expect(collectionAction).toBeVisible()
      expect(
        await collectionAction.evaluate((button) => {
          const bounds = button.getBoundingClientRect()
          const header = button.closest('header').getBoundingClientRect()
          return (
            bounds.left >= header.left && bounds.right <= header.right && bounds.right <= innerWidth
          )
        }),
      ).toBe(true)
      await expect(
        page.getByRole('button', { name: 'Create new business item', exact: true }),
      ).toHaveCount(0)
      await expect(
        page
          .locator('.business-terms-overview__hero')
          .getByRole('button', { name: 'Create collection', exact: true }),
      ).toBeVisible()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: testInfo.outputPath(`collections-${width}-${theme}.png`),
        fullPage: true,
      })
      // Creating a Collection keeps the catalogue's green identity instead of switching to Glossary purple.
      const overviewIdentity = await heroGeometry(page)
      await collectionAction.click()
      await expect(
        page.getByRole('heading', { name: 'Create a new Collection', exact: true }),
      ).toBeVisible()
      await expect(page.locator('.entity-hero--bleed')).toHaveAttribute(
        'data-hero-family',
        'business-layer',
      )
      await expect(page.locator('form.glossary-edit-card')).toBeVisible()
      await expect(page.getByRole('alert')).toHaveCount(0)
      // Collection labels, guidance and relationship help never fall back to Glossary wording.
      await expect(page.locator('.glossary-editor-page')).not.toContainText(/\bglossar(?:y|ies)\b/i)
      await expect(
        page.getByRole('combobox', { name: 'Parent Collection (optional)', exact: true }),
      ).toBeVisible()
      await expect(
        page.getByRole('link', { name: 'Back to Collections', exact: true }),
      ).toHaveAttribute('href', '#business-layer')
      const creationIdentity = await heroGeometry(page)
      expect(creationIdentity.icon).toBe(overviewIdentity.icon)
      expect(creationIdentity.iconColor).toBe(overviewIdentity.iconColor)
      expect(creationIdentity.iconBackground).toBe(overviewIdentity.iconBackground)
      expect(creationIdentity.background).not.toContain('url(')
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: testInfo.outputPath(`create-collection-${width}-${theme}.png`),
      })
      // Check the status description and longer relationship help where the old wording appeared.
      await page.locator('#glossary-status').click()
      await expect(page.getByRole('option', { name: /Private/ })).toContainText(
        'Restricted Collection access.',
      )
      await page.keyboard.press('Escape')
      await page.locator('.glossary-relationship-settings').scrollIntoViewIfNeeded()
      await page.screenshot({
        path: testInfo.outputPath(`collection-relationships-${width}-${theme}.png`),
      })
      await page.locator('.entity-hero--bleed a[href="#business-layer"]').click()
      await expect(collectionAction).toBeVisible()
      await collections.focus()
      await page.keyboard.press('ArrowRight')
      await expect(items).toBeFocused()
      await expect(items).toHaveAttribute('aria-selected', 'true')
      await expect(page.locator('#business-layer-items')).toBeVisible()
      await expect(collectionAction).toHaveCount(0)
      await page.keyboard.press('Home')
      await expect(collections).toBeFocused()
      await page.keyboard.press('End')
      await expect(items).toBeFocused()
      await page.keyboard.press('ArrowLeft')
      await expect(collections).toBeFocused()
      await items.click()
      await page.reload()
      await expect(collections).toHaveAttribute('aria-selected', 'true')
    }
  }
  expect(errors).toEqual([])
})

test('Glossary creation retains its purple identity', async ({ page }, testInfo) => {
  // The shared editor still distinguishes Glossaries from green Business layer Collections.
  for (const theme of ['light', 'dark']) {
    for (const [width, height] of [
      [1920, 1080],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto('/#glossary')
      await page.evaluate((value) => localStorage.setItem('marketplace-appearance', value), theme)
      await page.reload()
      const overviewIdentity = await heroGeometry(page)
      await page.getByRole('button', { name: 'Create Glossary', exact: true }).click()
      await expect(
        page.getByRole('heading', { name: 'Create a new glossary', exact: true }),
      ).toBeVisible()
      await expect(page.locator('.entity-hero--bleed')).toHaveAttribute(
        'data-hero-family',
        'glossary',
      )
      const creationIdentity = await heroGeometry(page)
      expect(creationIdentity.icon).toBe('book-open')
      expect(creationIdentity.iconColor).toBe(overviewIdentity.iconColor)
      await expect(page.getByRole('alert')).toHaveCount(0)
      await page.screenshot({ path: testInfo.outputPath(`create-glossary-${width}-${theme}.png`) })
    }
  }
})

test('Collection details retain their quiet surface and shared Business layer breadcrumb geometry', async ({
  page,
}, testInfo) => {
  // Collection details retain the shared identity geometry and keep the complete description in About.
  for (const theme of ['light', 'dark']) {
    for (const width of [1440, 1920, 768, 390, 320]) {
      await page.setViewportSize({ width, height: 900 })
      await page.goto('/#business-layer')
      await page.evaluate((value) => localStorage.setItem('marketplace-appearance', value), theme)
      await page.reload()
      await expect(page.locator('.entity-hero--bleed h1')).toBeVisible()
      const overview = await heroGeometry(page)
      await page.goto('/#business-layer/collections/20')
      await expect(page.locator('.glossary-detail-hero h1')).toHaveText(collection.name)
      const { background: overviewBackground, ...overviewLayout } = overview
      const { background: detailBackground, ...detailLayout } = await heroGeometry(page)
      expect(detailLayout).toEqual(overviewLayout)
      expect(overviewBackground).toContain('hero-business-layer-calm.svg')
      expect(detailBackground).not.toContain('url(')
      await expect(page.locator('.glossary-detail-hero')).toHaveAttribute(
        'data-entity-emphasis',
        'overview',
      )
      await expect(page.locator('.glossary-detail-hero .domains-hero__description')).toHaveCSS(
        '-webkit-line-clamp',
        '2',
      )
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({ path: testInfo.outputPath(`collection-${width}-${theme}.png`) })
      await page.getByRole('tab', { name: 'About', exact: true }).click()
      await expect(page.locator('#glossary-about-panel')).toContainText(collection.description)
      await page.getByRole('tab', { name: 'Objects & attributes', exact: true }).click()
      await expect(page.locator('.glossary-terms-card')).toBeVisible()
    }
  }
})
