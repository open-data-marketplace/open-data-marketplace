import { mkdir, writeFile } from 'node:fs/promises'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'
import {
  renderButtonInventory,
  forceButtonState,
  buttonContrasts,
} from '../fixtures/button-contrast.mjs'

for (const theme of ['light', 'dark']) {
  test(`all template button variants retain readable colors in ${theme} mode`, async ({
    page,
  }, testInfo) => {
    test.setTimeout(180000)
    await page.route('**/api/**', (route) =>
      route.fulfill({ status: 503, json: { detail: 'Isolated style audit' } }),
    )
    await renderButtonInventory(page)
    await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
    const results = {}
    for (const state of ['default', 'hover', 'focus', 'active']) {
      await forceButtonState(page, state)
      results[state] = await buttonContrasts(page)
    }
    const directory = process.env.E2E_ARTIFACT_DIR ?? testInfo.outputPath('contrast')
    await mkdir(directory, { recursive: true })
    await writeFile(`${directory}/inventory-${theme}.json`, JSON.stringify(results, null, 2))
    for (const name of ['business-term-suggest', 'bv-delete', 'business-context__link-button']) {
      const specimen = page.locator(`button.${name}`).first()
      if (await specimen.count())
        await specimen.screenshot({ path: `${directory}/${name}-${theme}.png` })
    }
    // The product requires readable disabled labels as well, beyond WCAG’s exemption for inactive controls.
    await page
      .locator('button')
      .evaluateAll((buttons) => buttons.forEach((button) => (button.disabled = true)))
    await forceButtonState(page, 'default')
    results.disabled = await buttonContrasts(page)
    await forceButtonState(page, 'hover')
    results['disabled-hover'] = await buttonContrasts(page)
    await writeFile(`${directory}/inventory-${theme}.json`, JSON.stringify(results, null, 2))
    const violations = Object.entries(results).flatMap(([state, controls]) =>
      controls
        .filter((control) => control.ratio < control.minimum)
        .map((control) => ({ state, ...control })),
    )
    await writeFile(`${directory}/violations-${theme}.json`, JSON.stringify(violations, null, 2))
    expect(violations).toEqual([])
  })
}

async function readableStates(page) {
  // Keep text, nested labels and meaningful icons readable without invoking button actions.
  for (const state of ['default', 'hover', 'focus', 'active']) {
    await forceButtonState(page, state)
    await page.waitForTimeout(200)
    const controls = await buttonContrasts(page)
    expect(controls.length).toBeGreaterThan(0)
    expect(controls.filter((control) => control.ratio < control.minimum)).toEqual([])
  }
  await forceButtonState(page, 'default')
}

for (const theme of ['light', 'dark']) {
  for (const width of [1536, 900, 390]) {
    test(`shared controls and open popups: ${theme}, ${width}px`, async ({ page }, testInfo) => {
      // Mount actual shared components to cover keyboard operation, overlays and responsive surfaces.
      await page.setViewportSize({ width, height: 1024 })
      await privateAccessMode(page)
      await page.goto('/e2e/fixtures/button-states.html')
      await page.evaluate((theme) => (document.documentElement.dataset.theme = theme), theme)
      await expect(page.getByRole('button', { name: 'Primary', exact: true })).toBeVisible()
      await readableStates(page)
      await page.getByRole('button', { name: 'Primary', exact: true }).hover()
      await page.getByRole('button', { name: 'Secondary', exact: true }).focus()
      await expect(page.getByRole('button', { name: 'Secondary', exact: true })).toBeFocused()
      await page.locator('#audit-select').click()
      await expect(page.getByRole('option', { name: 'Published', exact: true })).toBeVisible()
      await readableStates(page)
      await page.keyboard.press('Escape')
      await page.locator('#audit-person').fill('Alex')
      await expect(page.getByRole('option', { name: /Alex Example/ })).toBeVisible()
      await readableStates(page)
      await page.getByRole('option', { name: /Alex Example/ }).click()
      await page.getByRole('button', { name: 'Domains', exact: true }).click()
      await expect(page.getByRole('button', { name: 'Apply', exact: true })).toBeVisible()
      await readableStates(page)
      await page.keyboard.press('Escape')
      await page.getByRole('button', { name: 'Import taxonomy', exact: true }).click()
      await expect(page.getByRole('dialog')).toBeVisible()
      await readableStates(page)
      const directory = process.env.E2E_ARTIFACT_DIR ?? testInfo.outputPath('contrast')
      await mkdir(directory, { recursive: true })
      await page.screenshot({
        path: `${directory}/shared-dialog-${theme}-${width}.png`,
        fullPage: true,
      })
      await page.getByRole('button', { name: 'Cancel', exact: true }).click()
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      )
      await page.screenshot({
        path: `${directory}/shared-controls-${theme}-${width}.png`,
        fullPage: true,
      })
    })
  }
}

test('contrast probe detects inherited translucent hover and focus failures', async ({ page }) => {
  // A deliberate unreadable palette proves the regression assertion catches state-only failures.
  await privateAccessMode(page)
  await page.goto('/e2e/fixtures/button-states.html')
  await page.setContent(
    '<div style="background: white"><button style="background: transparent; color: #185c3a">Readable</button></div>',
  )
  expect((await buttonContrasts(page))[0].ratio).toBeGreaterThan(4.5)
  await page.addStyleTag({
    content: 'button:hover, button:focus-visible { background: rgba(24,92,58,.98) !important; }',
  })
  for (const state of ['hover', 'focus']) {
    await forceButtonState(page, state)
    expect((await buttonContrasts(page))[0].ratio).toBeLessThan(1.2)
  }
  // A translucent warm gradient must be composited over its dark surrounding surface.
  await forceButtonState(page, 'default')
  await page.setContent(
    '<div style="background: #101820"><button style="background: linear-gradient(90deg, rgba(255,255,255,.96), rgba(255,227,210,.95)); color: #071b3a">Gradient surface</button></div>',
  )
  expect((await buttonContrasts(page))[0].ratio).toBeGreaterThan(4.5)
})

for (const theme of ['light', 'dark']) {
  test(`catalogue pages, filters and domain confirmation: ${theme}`, async ({ page }, testInfo) => {
    test.setTimeout(180000)
    page.setDefaultTimeout(5000)
    // Transport fixtures allow visual validation while the local API awaits migrations.
    const user = {
      id: 1,
      username: 'alex',
      firstname: 'Alex',
      lastname: 'Example',
      email: 'alex@example.test',
      role: 'admin',
      roles_and_responsibilities: [],
    }
    const domain = {
      id: 1,
      name: 'Customer',
      description: 'Customer data',
      icon: 'users',
      functional_owner_id: 1,
      parent_domain_id: null,
    }
    const product = {
      id: 1,
      name: 'Customer 360',
      definition: 'Trusted customer data.',
      domain_id: 1,
      data_product_owner_id: 1,
      type: 'subject-oriented',
      status: 'published',
      certification_status: true,
      icon: 'database',
      update_frequency: 'daily',
      last_updated: '2026-10-01T00:00:00Z',
    }
    const glossary = {
      id: 1,
      name: 'Customer glossary',
      description: 'Shared customer terminology.',
      domain_id: 1,
      glossary_owner_id: 1,
      status: 'public',
    }
    const term = {
      id: 1,
      name: 'Customer',
      definition: 'A customer of the organisation.',
      glossary_id: 1,
      business_term_owner_id: 1,
      status: 'published',
      properties: [],
      row_version: 1,
    }
    // The contrast fixture follows account-owned Saved state so its control can finish loading.
    const savedProducts = new Set()
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.route('**/api/**', async (route) => {
      const url = new URL(route.request().url())
      const path = url.pathname.replace('/api', '')
      const capabilities = {
        resource_type: url.searchParams.get('resource_type'),
        create: true,
        edit: true,
        delete: true,
        manage: true,
        manage_ownership: true,
        manage_assets: true,
      }
      let body
      if (path === '/auth/session') body = user
      else if (path === '/me/favorites/data-products') body = [...savedProducts]
      else if (path.startsWith('/me/favorites/data-products/')) {
        const productId = Number(path.split('/').at(-1))
        if (route.request().method() === 'PUT') savedProducts.add(productId)
        else if (route.request().method() === 'DELETE') savedProducts.delete(productId)
        return route.fulfill({ status: 204 })
      } else if (path === '/agent/readiness') body = { ready: false, reason: 'not_configured' }
      else if (path === '/authorization/capabilities') body = capabilities
      else if (path === '/authorization/capabilities/batch')
        body = {
          resource_type: capabilities.resource_type,
          items: url.searchParams
            .getAll('resource_ids')
            .map((id) => ({ resource_id: Number(id), capabilities })),
        }
      else if (path === '/authorization/capabilities/domains')
        body = { items: [{ domain_id: 1, capabilities }] }
      else if (path === '/domains' || path === '/admin/domains') body = [domain]
      else if (path === '/domains/1') body = domain
      else if (path === '/users/identities') body = [user]
      else if (path === '/users/search')
        body = { items: [{ id: 1, display_name: 'Alex Example', email: user.email }], total: 1 }
      else if (path === '/data-products/discovery')
        body = {
          items: [{ ...product, domain_name: domain.name, owner_name: 'Alex Example' }],
          total: 1,
          catalogue_total: 1,
          facets: {
            domains: [{ id: 1, name: domain.name, count: 1 }],
            statuses: { published: 1 },
            types: { 'subject-oriented': 1 },
            certifications: { true: 1 },
          },
          quality_counts: { green: 0, amber: 0, red: 0, unknown: 1 },
        }
      else if (path === '/data-products/1') body = product
      else if (path === '/data-products/1/assets') body = { items: [], total: 0 }
      else if (path === '/glossaries') body = [glossary]
      else if (path === '/glossaries/1') body = glossary
      else if (path === '/glossaries/1/terms') body = { items: [term], total: 1 }
      else if (path === '/business-terms') body = [term]
      else if (path.startsWith('/tags/entities/') && !path.endsWith('/permissions'))
        body = { items: [], total: 0 }
      else if (path.endsWith('/tags') || path.includes('marketplace-activities')) body = []
      else if (path.includes('/comments')) body = { items: [], total: 0 }
      else
        return route.fulfill({
          status: 404,
          json: { detail: 'Not part of the button audit fixture' },
        })
      return route.fulfill({ json: body })
    })
    await page.addInitScript(
      (theme) => localStorage.setItem('marketplace-appearance', theme),
      theme,
    )
    const directory = process.env.E2E_ARTIFACT_DIR ?? testInfo.outputPath('contrast')
    await mkdir(directory, { recursive: true })
    for (const width of [1536, 900, 390]) {
      await page.setViewportSize({ width, height: 1024 })
      for (const [route, heading] of [
        ['products', 'Data products'],
        ['products/1', 'Customer 360'],
        ['glossary/1', 'Customer glossary'],
        ['admin/domains', 'Business domains at your organization'],
      ]) {
        await privateAccessMode(page)
        await page.goto(`/#${route}`)
        await expect(
          page.getByRole('heading', { name: heading, exact: true }).first(),
        ).toBeVisible()
        await readableStates(page)
        if (route === 'products') {
          await page.locator('.filter-dropdown__trigger').first().click()
          await expect(page.getByRole('button', { name: 'Apply', exact: true })).toBeVisible()
          await readableStates(page)
          await page.keyboard.press('Escape')
        }
        if (route === 'products/1') {
          await page.getByRole('button', { name: 'Actions' }).click()
          await page
            .getByRole('menuitemcheckbox', { name: /^(Add to favorites|Added to favorites)$/ })
            .click()
          await readableStates(page)
        }
        if (route === 'glossary/1') {
          const all = page.locator('.alphabet-navigation button').first()
          await all.click()
          await all.hover()
          await readableStates(page)
        }
        if (route === 'admin/domains') {
          await page.getByRole('button', { name: 'Delete Customer', exact: true }).click()
          await expect(page.getByRole('dialog')).toBeVisible()
          await readableStates(page)
          await page.getByRole('button', { name: 'Cancel', exact: true }).click()
          const profile = page.locator('.profile-menu summary')
          await profile.click()
          await readableStates(page)
          await profile.click()
        }
        await page.screenshot({
          path: `${directory}/page-${route.replaceAll('/', '-')}-${theme}-${width}.png`,
          fullPage: true,
        })
      }
    }
    expect(errors).toEqual([])
  })
}

for (const theme of ['light', 'dark']) {
  test(`primary actions share the brighter palette in ${theme} mode`, async ({ page }) => {
    // Exercise real shared controls so page-specific primary actions cannot drift from landing buttons.
    await privateAccessMode(page)
    await page.goto('/e2e/fixtures/button-states.html')
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
    const primary = page.getByRole('button', { name: 'Primary', exact: true })
    await expect(primary).toBeVisible()
    for (const [state, color] of [
      ['default', 'rgb(204, 76, 0)'],
      ['hover', 'rgb(191, 73, 0)'],
      ['active', 'rgb(184, 74, 0)'],
    ]) {
      await forceButtonState(page, state)
      await expect(primary).toHaveCSS('background-color', color)
      await expect(primary).toHaveCSS('color', 'rgb(255, 255, 255)')
    }
    await forceButtonState(page, 'focus')
    await expect(primary).toHaveCSS('outline-style', 'solid')
    const aliases = await page.evaluate(() => {
      const style = getComputedStyle(document.documentElement)
      return ['--landing-action', '--landing-action-hover', '--landing-action-active'].map(
        (token) => style.getPropertyValue(token).trim(),
      )
    })
    expect(aliases).toEqual(['#cc4c00', '#bf4900', '#b84a00'])
  })
}

for (const theme of ['light', 'dark']) {
  test(`catalog actions and panel controls preserve their states in ${theme}`, async ({
    page,
  }, testInfo) => {
    await privateAccessMode(page)
    await page.goto('/e2e/fixtures/button-states.html')
    const retry = page.getByRole('button', { name: 'Retry', exact: true })
    const confirm = page.getByRole('button', { name: 'Confirm deletion' })
    const disabled = page.getByRole('button', { name: 'Deleting' })
    await expect(retry).toBeVisible()
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
    // The compact and filled variants retain their semantic colors across brand presets.
    const palette = (button) =>
      button.evaluate((node) => {
        const style = getComputedStyle(node)
        return [style.color, style.backgroundColor, style.borderColor]
      })
    for (const brand of ['orange', 'blue']) {
      await page.evaluate((value) => (document.documentElement.dataset.brand = value), brand)
      await expect(retry).toHaveCSS('min-height', '42px')
      await expect(retry).toHaveCSS('border-top-width', '1px')
      await expect(retry).toHaveCSS('font-weight', '600')
      const pending = await palette(disabled)
      const resting = await palette(confirm)
      await confirm.hover()
      expect(await palette(confirm)).not.toEqual(resting)
      await disabled.hover()
      expect(await palette(disabled)).toEqual(pending)
      await retry.focus()
      await page.keyboard.press('Tab')
      await expect(confirm).toBeFocused()
      await expect(confirm).toHaveCSS('outline-style', 'solid')
      await confirm
        .locator('..')
        .screenshot({ path: testInfo.outputPath(`actions-${brand}-${theme}.png`) })
    }

    // Long labels must leave the chevron and keyboard focus inside the visible panel.
    const trigger = page.locator('#panel-filter-trigger')
    const select = page.locator('#panel-select')
    for (const width of [1440, 768, 390]) {
      await page.setViewportSize({ width, height: 960 })
      const disclosure = page.getByRole('button', { name: 'Filters', exact: true })
      if (width <= 900) {
        await expect(trigger).toBeHidden()
        await disclosure.press('Enter')
      }
      await expect(select).toBeDisabled()
      // A replacement picker needs only the public panel hook to inherit the disabled palette.
      const expected = await palette(select)
      const actual = await select.evaluate((element) => {
        const control = document.createElement('button')
        control.className = 'marketplace-filter-control'
        control.disabled = true
        element.after(control)
        const style = getComputedStyle(control)
        const colors = [style.color, style.backgroundColor]
        control.remove()
        return colors
      })
      expect(actual).toEqual(expected.slice(0, 2))
      await expect(trigger).toHaveCSS('height', '46px')
      await expect(select).toHaveCSS('height', '46px')
      expect(await trigger.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true)
      await trigger.press('ArrowDown')
      await expect(trigger).toHaveAttribute('aria-expanded', 'true')
      await page.keyboard.press('Escape')
      await expect(trigger).toBeFocused()
      await expect(trigger).toHaveCSS('outline-style', 'solid')
      await page
        .locator('.marketplace-filter-panel')
        .screenshot({ path: testInfo.outputPath(`filter-${width}-${theme}.png`) })
      if (width <= 900) await trigger.press('Escape')
    }
  })
}
