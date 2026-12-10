import path from 'node:path'
import { test, expect, privateAccessMode } from '../fixtures/browser.mjs'

const names = [
  'Ai_readiness',
  'Business_domain',
  'Certification_status',
  'Contains_pii',
  'Criticality',
  'Data_classification',
  'Data_format',
  'Data_quality',
  'Retention',
]

for (const theme of ['light', 'dark']) {
  for (const viewport of [
    { width: 1440, height: 900 },
    { width: 390, height: 844 },
  ]) {
    test.describe(`Manage tags at ${viewport.width}px in ${theme} mode`, () => {
      test.use({
        viewport,
        colorScheme: theme,
        isMobile: viewport.width === 390,
        hasTouch: viewport.width === 390,
      })

      test('keeps catalogue controls and tag actions available', async ({ page }) => {
        const tags = names.map((name, index) => ({
          id: index + 1,
          name,
          slug: name.toLowerCase(),
          description: index === 1 ? 'Groups tags by business domain.' : null,
          color: index === 1 ? '#dceee3' : null,
          is_active: index !== names.length - 1,
        }))
        let failCatalogue = false
        // Exercise the real administrator route with isolated catalogue responses.
        await page.route('**/api/**', (route) => {
          const request = route.request()
          const { pathname, searchParams } = new URL(request.url())
          if (pathname === '/api/auth/session')
            return route.fulfill({
              json: {
                id: 7,
                username: 'alex',
                firstname: 'Alex',
                lastname: 'Example',
                email: 'alex@example.test',
                role: 'admin',
                roles_and_responsibilities: [],
              },
            })
          if (pathname === '/api/tags') {
            if (failCatalogue)
              return route.fulfill({ status: 503, json: { detail: 'Catalogue unavailable.' } })
            const query = searchParams.get('search')?.toLowerCase() ?? ''
            const active = searchParams.get('is_active')
            const offset = Number(searchParams.get('offset'))
            const limit = Number(searchParams.get('limit'))
            const matching = tags.filter(
              (tag) =>
                tag.name.toLowerCase().includes(query) &&
                (active === null || String(tag.is_active) === active),
            )
            return route.fulfill({
              json: { items: matching.slice(offset, offset + limit), total: matching.length },
            })
          }
          if (pathname === '/api/tags/overview')
            return route.fulfill({ json: { items: [], total: 0 } })
          if (pathname === '/api/tags/1' && request.method() === 'PATCH') {
            tags[0].is_active = request.postDataJSON().is_active
            return route.fulfill({ json: tags[0] })
          }
          if (pathname === '/api/classifications/effective/batch')
            return route.fulfill({
              json: request.postDataJSON().targets.map((target) => ({
                ...target,
                direct_classification: null,
              })),
            })
          return route.fulfill({ json: [] })
        })
        await privateAccessMode(page)
        await page.addInitScript(
          (appearance) => localStorage.setItem('marketplace-appearance', appearance),
          theme,
        )
        await page.goto('/#tags')
        await page
          .getByLabel('Tags', { exact: true })
          .getByRole('button', { name: 'Manage tags', exact: true })
          .click()
        const dialog = page.getByRole('dialog', { name: 'Manage tags', exact: true })
        const table = dialog.getByRole('table')
        const previous = dialog.getByRole('button', { name: 'Previous', exact: true })
        const next = dialog.getByRole('button', { name: 'Next', exact: true })
        const overflow = dialog.getByRole('button', { name: 'More actions for Ai_readiness' })
        const classification = dialog.getByRole('button', {
          name: 'Manage classification for Ai_readiness',
        })
        const footerClose = dialog.getByRole('button', { name: 'Close', exact: true })
        const search = dialog.getByRole('searchbox')

        await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
        await expect(table.getByRole('cell', { name: 'Active', exact: true })).toHaveCount(8)
        await expect(classification).toHaveAccessibleDescription(/Unclassified/)
        await expect(dialog.getByRole('region', { name: 'Global tags' })).toHaveJSProperty(
          'scrollLeft',
          0,
        )
        expect(
          await table.evaluate((el) => el.parentElement.scrollWidth - el.parentElement.clientWidth),
        ).toBeLessThanOrEqual(1)
        await expect(footerClose).toBeInViewport()
        await expect(previous).toBeDisabled()
        if (viewport.width > 640) {
          // A hovered catalogue row must remain visually distinct from its neutral badges.
          const row = table.getByRole('row').filter({ hasText: 'Ai_readiness' })
          const badges = row.locator('.tag-pill, [data-classification="UNCLASSIFIED"]')
          const normal = await badges.evaluateAll((elements) =>
            elements.map((element) => getComputedStyle(element).backgroundColor),
          )
          await overflow.hover()
          await expect
            .poll(() =>
              row.evaluate((element) => {
                const background = getComputedStyle(element).backgroundColor
                return Array.from(
                  element.querySelectorAll('.tag-pill, [data-classification="UNCLASSIFIED"]'),
                  (badge) => getComputedStyle(badge).backgroundColor !== background,
                )
              }),
            )
            .toEqual([true, true])
          const hovered = await badges.evaluateAll((elements) =>
            elements.map((element) => getComputedStyle(element).backgroundColor),
          )
          expect(hovered[0]).not.toBe(normal[0])
          expect(hovered[1]).not.toBe(normal[1])
          if (process.env.MANAGE_TAGS_SCREENSHOTS)
            await page.screenshot({
              path: path.join(
                process.env.MANAGE_TAGS_SCREENSHOTS,
                `manage-tags-hover-${theme}.png`,
              ),
            })
        }
        await overflow.click()
        const deactivate = dialog.getByRole('menuitem', { name: 'Deactivate Ai_readiness' })
        await expect(deactivate).toBeFocused()
        if (process.env.MANAGE_TAGS_SCREENSHOTS)
          await page.screenshot({
            path: path.join(
              process.env.MANAGE_TAGS_SCREENSHOTS,
              `manage-tags-${viewport.width}-${theme}.png`,
            ),
          })
        await page.keyboard.press('Escape')
        await expect(overflow).toBeFocused()
        await expect(dialog).toBeVisible()

        // Each compact control enters the same form or confirmation as its original action.
        for (const [action, title, close] of [
          ['Create tag', 'Create tag', 'Cancel'],
          ['Edit Ai_readiness', 'Edit tag', 'Cancel'],
          ['Manage classification for Ai_readiness', 'Manage classification', 'Cancel'],
        ]) {
          await dialog.getByRole('button', { name: action, exact: true }).click()
          const nested = page.getByRole('dialog', { name: title, exact: true })
          await expect(nested).toBeVisible()
          await nested.getByRole('button', { name: close, exact: true }).click()
        }
        await overflow.click()
        await dialog.getByRole('menuitem', { name: 'Delete Ai_readiness' }).click()
        const deletion = page.getByRole('dialog', { name: 'Delete tag', exact: true })
        await expect(deletion).toContainText('every assigned entity')
        await deletion.getByRole('button', { name: 'Cancel' }).click()
        await expect(overflow).toBeFocused()
        await overflow.click()
        await deactivate.click()
        await expect(table.getByRole('cell', { name: 'Inactive', exact: true })).toHaveCount(1)
        await expect(dialog).toContainText('Existing assignments are preserved.')

        await next.click()
        await expect(table).toContainText('Retention')
        await expect(next).toBeDisabled()
        await previous.click()
        await expect(table).toContainText('Ai_readiness')
        await dialog.getByRole('combobox', { name: 'Status' }).click()
        await page.getByRole('option', { name: 'Inactive', exact: true }).click()
        await expect(table.getByRole('cell', { name: 'Inactive', exact: true })).toHaveCount(2)
        await search.fill('missing tag')
        await expect(dialog.getByText('Loading global tags…')).toBeVisible()
        await expect(dialog).toContainText('No tags match your search.')
        failCatalogue = true
        await search.fill('')
        await expect(dialog.getByRole('alert')).toContainText('Catalogue unavailable.')
        failCatalogue = false
        await dialog.getByRole('button', { name: 'Retry', exact: true }).click()
        await expect(table).toContainText('Retention')
        await footerClose.click()
        await expect(dialog).toBeHidden()
      })
    })
  }
}
