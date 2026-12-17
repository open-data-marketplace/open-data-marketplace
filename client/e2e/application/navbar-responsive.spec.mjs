import { mkdir, writeFile } from 'node:fs/promises'
import { test, expect } from '../fixtures/browser.mjs'
import { uxCatalogue } from '../fixtures/ux-regression.mjs'
import {
  primaryNavigation,
  dropdownNavigation,
} from '../../src/components/application/marketplaceNavigation'

const items = [
  ...primaryNavigation,
  ...dropdownNavigation.flatMap((group) => group.items),
  { section: 'data-management-maturity' },
]
const ids = items.map((item) => item.section)
const candidates = items.filter((item) => !item.dropdownOnly).map((item) => item.section)
const mainWidths = [1920, 1680, 1440, 1280, 1024, 900, 768, 640, 375]

async function settled(page) {
  // Cross a paint boundary so the resize event and its batched measurement have both run.
  await page.evaluate(
    () => new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(resolve))),
  )
  await expect(page.locator('[data-navbar-ready]')).toHaveAttribute('data-navbar-ready', 'true')
  await page.waitForFunction(() => {
    const nav = document.querySelector('[data-navbar-ready]')
    return (
      nav.dataset.navbarReady === 'true' &&
      Number(nav.dataset.navbarWidth) === nav.getBoundingClientRect().width
    )
  })
}

async function resize(page, width) {
  await page.setViewportSize({ width, height: 900 })
  const toggle = page.getByRole('button', { name: 'Toggle navigation', exact: true })
  if (width <= 1100 && (await toggle.getAttribute('aria-expanded')) === 'false')
    await toggle.click()
  await settled(page)
}

async function partition(page) {
  const nav = page.locator('#primary-navigation')
  const trigger = nav.locator('.more-trigger')
  const visible = await nav
    .locator(':scope > [data-nav-id]')
    .evaluateAll((links) => links.map((link) => link.dataset.navId))
  const overflow = await nav
    .locator('[data-navbar-overflow] [data-nav-id]')
    .evaluateAll((links) => links.map((link) => link.dataset.navId))
  expect(visible).toEqual(candidates.slice(0, visible.length))
  expect(overflow).toEqual(ids.filter((id) => !visible.includes(id)))
  expect(new Set([...visible, ...overflow]).size).toBe(ids.length)
  if (overflow.length) {
    await expect(trigger).toBeVisible()
    if ((await trigger.getAttribute('aria-expanded')) === 'false') await trigger.click()
    await expect(nav.locator('[data-navbar-overflow]')).toBeVisible()
    await expect(nav.locator('[data-navbar-overflow] [data-nav-id]')).toHaveCount(overflow.length)
  } else await expect(trigger).toHaveCount(0)
  const geometry = await nav.evaluate((el) => {
    const box = el.getBoundingClientRect()
    const links = [...el.querySelectorAll(':scope > a, .more-trigger')]
    const ruler = [...el.querySelectorAll('[data-measure-item], [data-measure-more]')]
    return {
      rulerMismatch:
        getComputedStyle(el).flexDirection !== 'column' &&
        links.some(
          (link, index) =>
            Math.abs(
              link.getBoundingClientRect().width -
                (link.tagName === 'BUTTON' ? ruler.at(-1) : ruler[index]).getBoundingClientRect()
                  .width,
            ) > 0.01,
        ),
      pageOverflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
      navOverflow: el.scrollWidth - el.clientWidth,
      clipped: links.some((link) => {
        const rect = link.getBoundingClientRect()
        return (
          rect.left < box.left ||
          rect.right > box.right + 0.01 ||
          link.scrollWidth > link.clientWidth
        )
      }),
      wrapped: links.some((link) => {
        const range = document.createRange()
        range.selectNodeContents(link)
        const tops = new Set(
          [...range.getClientRects()]
            .filter((rect) => rect.width)
            .map((rect) => Math.round(rect.top)),
        )
        // More includes an inline icon, whose top differs slightly from the text.
        return link.tagName === 'A' && tops.size > 1
      }),
      overlap: links
        .slice(1)
        .some(
          (link, index) =>
            link.getBoundingClientRect().left < links[index].getBoundingClientRect().right &&
            getComputedStyle(el).flexDirection !== 'column',
        ),
    }
  })
  expect(geometry).toEqual({
    rulerMismatch: false,
    pageOverflow: 0,
    navOverflow: 0,
    clipped: false,
    wrapped: false,
    overlap: false,
  })
  return visible.length
}

test('desktop Home sits closer to the installation branding', async ({ page }, testInfo) => {
  await uxCatalogue(page, { preset: 'orange' })
  await page.goto('/#discover')
  const header = page.locator('.global-header')
  const home = header.getByRole('link', { name: 'Home', exact: true })
  for (const theme of ['light', 'dark']) {
    await page.emulateMedia({ colorScheme: theme })
    await expect(page.locator('html')).toHaveAttribute('data-theme', theme)
    for (const width of [1440, 1920]) {
      await resize(page, width)
      await expect(home).toBeVisible()
      // Measure the rendered gap from the brand link to the start of the Home control.
      const gap = await header.evaluate((element) => {
        const brand = element.querySelector('.brand').getBoundingClientRect()
        const home = element.querySelector('.primary-navigation > a').getBoundingClientRect()
        return home.left - brand.right
      })
      expect(gap).toBeGreaterThan(0)
      expect(gap).toBeLessThanOrEqual(96)
      await header.screenshot({ path: testInfo.outputPath(`navbar-${theme}-${width}.png`) })
    }
  }
})

test('measured partitions, every transition boundary and resize stress across themes', async ({
  page,
}, testInfo) => {
  test.setTimeout(180000)
  await uxCatalogue(page)
  const output = testInfo.outputPath('screenshots')
  await mkdir(output, { recursive: true })
  await page.goto('/?navbar-responsive#discover')
  await page.evaluate(() => document.fonts.ready)
  const transitions = new Set([1100, 1200, 1250])
  let previousWidth = 1101
  await resize(page, previousWidth)
  let previousCount = await partition(page)
  for (let width = 1200; width <= 2800; width += 100) {
    await resize(page, width)
    const count = await partition(page)
    for (let target = previousCount + 1; target <= count; target++) {
      let low = previousWidth
      let high = width
      while (high - low > 1) {
        const middle = Math.floor((low + high) / 2)
        await resize(page, middle)
        if ((await page.locator('#primary-navigation > a').count()) >= target) high = middle
        else low = middle
      }
      transitions.add(high)
    }
    previousWidth = width
    previousCount = count
  }
  const boundaries = [...transitions].sort((a, b) => a - b)
  for (const theme of ['light', 'dark']) {
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme)
    for (const width of [
      ...mainWidths,
      ...boundaries.flatMap((boundary) => [-2, -1, 0, 1, 2].map((offset) => boundary + offset)),
      1440,
      1024,
      768,
      1280,
      900,
      1680,
      640,
      1200,
    ]) {
      await resize(page, width)
      await partition(page)
      if (boundaries.some((boundary) => Math.abs(width - boundary) <= 1))
        await page
          .locator('.global-header')
          .screenshot({ path: `${output}/${theme}-boundary-${width}.png` })
      if (mainWidths.includes(width)) {
        await page.screenshot({ path: `${output}/${theme}-${width}-open.png` })
        const trigger = page.locator('.more-trigger')
        if (await trigger.count()) await trigger.click()
        await page.screenshot({ path: `${output}/${theme}-${width}-closed.png` })
      }
    }
  }
  await writeFile(
    `${output}/transitions.json`,
    JSON.stringify({ mainWidths, boundaries }, null, 2) + '\n',
  )
})

test('overflow routing, current route and keyboard focus survive repartitioning', async ({
  page,
}) => {
  await uxCatalogue(page)
  await page.setViewportSize({ width: 1280, height: 900 })
  await page.goto('/?navbar-responsive-interactions#application-domains')
  await settled(page)
  const trigger = page.locator('.more-trigger')
  await expect(trigger).toHaveClass(/is-active/)
  await trigger.focus()
  await trigger.press('Enter')
  const active = page.locator('[data-navbar-overflow] [data-nav-id="application-domains"]')
  await expect(active).toHaveAttribute('aria-current', 'page')
  await trigger.press('Tab')
  await expect(page.locator('.more-panel section a').first()).toBeFocused()
  await page.keyboard.press('Escape')
  await expect(trigger).toBeFocused()
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')
  await trigger.press('Space')
  await expect(trigger).toHaveAttribute('aria-expanded', 'true')
  await page.locator('.brand').click()
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')
  await trigger.press('ArrowDown')
  await expect(page.locator('.more-panel section a').first()).toBeFocused()
  await active.click()
  await expect(page).toHaveURL(/#application-domains$/)
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')
  await trigger.click()
  await page.evaluate(() => (window.location.hash = '#products'))
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')
  await expect(page.locator('#primary-navigation > [data-nav-id="products"]')).toHaveAttribute(
    'aria-current',
    'page',
  )
  await trigger.click()
  await page.locator('.brand-title').click({ position: { x: 1, y: 1 } })
  await expect(trigger).toHaveAttribute('aria-expanded', 'false')
  await resize(page, 1920)
  await page.locator('#primary-navigation > a').last().focus()
  await resize(page, 1280)
  await expect(trigger).toBeFocused()
  await trigger.focus()
  await resize(page, 2800)
  await expect(page.locator('#primary-navigation > a')).toHaveCount(candidates.length)
  await expect(page.locator('[data-navbar-overflow] [data-nav-id="business-rules"]')).toHaveCount(1)
  await expect(trigger).toBeFocused()
  await resize(page, 1280)
  await page.locator('#primary-navigation > a').last().focus()
  await page.setViewportSize({ width: 640, height: 900 })
  await settled(page)
  await expect(page.locator('.mobile-toggle')).toBeFocused()
})

test('font metric changes and zoom-equivalent viewports at a high device pixel ratio', async ({
  browser,
}) => {
  const context = await browser.newContext({ deviceScaleFactor: 2 })
  const page = await context.newPage()
  try {
    await uxCatalogue(page)
    await page.goto('/?navbar-responsive-fonts#discover')
    await resize(page, 1440)
    const original = await partition(page)
    await page.addStyleTag({
      content:
        '#primary-navigation > a, .more-trigger, .navigation-measure > span { font-size: 24px; }',
    })
    await page.evaluate(() => document.fonts.dispatchEvent(new Event('loadingdone')))
    await settled(page)
    expect(await partition(page)).toBeLessThan(original)
    for (const zoom of [0.8, 1, 1.25, 1.5, 2]) {
      await resize(page, Math.round(1440 / zoom))
      await partition(page)
    }
  } finally {
    await context.close()
  }
})
