import { mkdir, readFile } from 'node:fs/promises'
import path from 'node:path'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'

const recorded = JSON.parse(
  await readFile(new URL('../fixtures/hero-responses.json', import.meta.url), 'utf8'),
)

for (const theme of ['light', 'dark']) {
  test(`custom lineage preview retains its scoped entity icon in ${theme}`, async ({ page }) => {
    // Render the real builder with isolated read fixtures; no lineage records are created or changed.
    const state = await uxCatalogue(page)
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    page.on('console', (message) => {
      if (message.type() === 'error') errors.push(message.text())
    })
    await page.route('**/api/**', (route) => {
      const request = route.request()
      const url = new URL(request.url())
      if (request.method() !== 'GET') return route.fallback()
      if (url.pathname === '/api/assets/425/lineage/write-access')
        return route.fulfill({ json: true })
      if (url.pathname === '/api/lineage/assets')
        return route.fulfill({ json: { items: [], total: 0, offset: 0, limit: 20 } })
      const response = recorded[`GET ${url.pathname}${url.search}`]
      if (response) return route.fulfill({ status: response.status, json: response.body })
      return route.fallback()
    })
    for (const [width, height] of [
      [1440, 900],
      [768, 1024],
      [390, 844],
    ]) {
      await page.setViewportSize({ width, height })
      await page.goto('/?lineage-preview-style#assets/425/lineage/create')
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
      const preview = page.locator('.custom-lineage-preview')
      const node = preview.locator('.vue-flow__node')
      await expect(node).toHaveCount(1)
      // VueFlow owns the node markup, while its identity icon must come from the component's scoped CSS.
      await expect
        .poll(() =>
          node.evaluate((element) => {
            const icon = getComputedStyle(element, '::before')
            return { content: icon.content, mask: icon.maskImage !== 'none', width: icon.width }
          }),
        )
        .toEqual({ content: '""', mask: true, width: '16px' })
      await preview.getByRole('button', { name: 'Fit to canvas', exact: true }).click()
      await node.click()
      await expect(preview.getByRole('status')).toBeVisible()
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth - innerWidth),
      ).toBeLessThanOrEqual(0)
      if (process.env.E2E_ARTIFACT_DIR) {
        await mkdir(process.env.E2E_ARTIFACT_DIR, { recursive: true })
        await preview.screenshot({
          path: path.join(process.env.E2E_ARTIFACT_DIR, `lineage-preview-${theme}-${width}.png`),
          animations: 'disabled',
        })
      }
    }
    expect(errors).toEqual([])
    expect(state.unexpected).toEqual([])
  })
}
