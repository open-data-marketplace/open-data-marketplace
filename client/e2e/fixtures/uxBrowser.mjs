import { test as browserTest, expect } from './browser.mjs'

export { expect }

// Monitor each page before navigation. Only an explicitly simulated HTTP failure is exempt,
// once, for that exact status and API path. Application console errors always count.
export function monitorPage(page) {
  const errors = []
  const expected = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => {
    if (message.type() !== 'error') return
    const text = message.text()
    const status = /^Failed to load resource:.*status of (\d{3})\b/.exec(text)?.[1]
    const url = message.location().url
    if (status && URL.canParse(url)) {
      const index = expected.indexOf(status + ' ' + new URL(url).pathname)
      if (index >= 0) {
        expected.splice(index, 1)
        return
      }
    }
    errors.push(text)
  })
  return { errors, allowHttpError: (status, path) => expected.push(status + ' ' + path) }
}

// Teardown runs even if the scenario does not request the failure simulator.
export const test = browserTest.extend({
  allowHttpError: [
    async ({ page }, use) => {
      const monitor = monitorPage(page)
      await use(monitor.allowHttpError)
      expect(monitor.errors, 'Unexpected browser errors').toEqual([])
    },
    { auto: true },
  ],
})
