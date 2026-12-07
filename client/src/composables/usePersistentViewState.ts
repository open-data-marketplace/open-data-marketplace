import { watch, type Ref } from 'vue'

// Only explicitly bound browsing controls enter URLs or the session's return destinations.
export type ViewValue = string | number | boolean | null | Array<string | number>
export interface ViewFieldRule {
  values?: readonly string[]
  minimum?: number
  step?: number
  numericArray?: boolean
  pattern?: RegExp
  nullableText?: boolean
}
const prefix = 'marketplace.view-return:'
// Checks starts fresh on ordinary navigation; bookmarks and Back retain their explicit URL.
const freshEntryRoute = 'data-quality/checks'

export function parseViewField(
  params: URLSearchParams,
  key: string,
  fallback: ViewValue,
  rule: ViewFieldRule = {},
): ViewValue {
  // Bookmarks may be hand-edited: invalid selectors and page numbers use the existing defaults.
  const raw = params.get(key)
  if (raw === null) return Array.isArray(fallback) ? [...fallback] : fallback
  const allowed = (value: string) =>
    (!rule.values || rule.values.includes(value)) && (!rule.pattern || rule.pattern.test(value))
  if (Array.isArray(fallback)) {
    const items = [...new Set(params.getAll(key).filter(allowed))]
    return rule.numericArray
      ? items.map(Number).filter((n) => Number.isSafeInteger(n) && n > 0)
      : items
  }
  if (typeof fallback === 'boolean')
    return raw === 'true' ? true : raw === 'false' ? false : fallback
  if (typeof fallback === 'number' || (fallback === null && !rule.nullableText)) {
    const number = Number(raw)
    return raw.trim() &&
      Number.isSafeInteger(number) &&
      number >= (rule.minimum ?? (fallback === null ? 1 : 0)) &&
      (!rule.step || number % rule.step === 0)
      ? number
      : fallback
  }
  return allowed(raw) ? raw || fallback : fallback
}

export function serializeViewFields(
  values: Record<string, ViewValue>,
  defaults: Record<string, ViewValue>,
  existing = new URLSearchParams(),
): URLSearchParams {
  // Preserve unrelated route context while omitting this view's default control values.
  const params = new URLSearchParams(existing)
  for (const [key, value] of Object.entries(values)) {
    params.delete(key)
    if (value === null || JSON.stringify(value) === JSON.stringify(defaults[key])) continue
    for (const item of Array.isArray(value) ? value : [value]) params.append(key, String(item))
  }
  return params
}

export function rememberViewRoute(route: string, query: string): void {
  // Session storage holds only allow-listed browsing state, never entity responses or form drafts.
  try {
    if (query && route !== freshEntryRoute) sessionStorage.setItem(`${prefix}${route}`, query)
    else sessionStorage.removeItem(`${prefix}${route}`)
  } catch {
    /* Browsing still works when storage is unavailable. */
  }
}

export function viewReturnRoute(destination: string): string {
  // Explicit URLs win; a bare in-app ancestor resumes its last browsing context in this tab.
  const hash = destination.startsWith('#') ? '#' : ''
  const route = destination.replace(/^#/, '')
  if (route.includes('?')) return destination
  try {
    const query = route !== freshEntryRoute && sessionStorage.getItem(`${prefix}${route}`)
    return query ? `${hash}${route}?${query}` : destination
  } catch {
    return destination
  }
}

export function usePersistentViewState(
  routes: string | string[],
  fields: Record<string, Ref<ViewValue>>,
  rules: Record<string, ViewFieldRule> = {},
): void {
  // Hydrate before the page installs result/reset watchers, so restoration makes one initial request.
  const names = Array.isArray(routes) ? routes : [routes]
  const [route, raw = ''] = window.location.hash.slice(1).split('?')
  if (!names.includes(route)) return
  const defaults = Object.fromEntries(
    Object.entries(fields).map(([key, field]) => [
      key,
      Array.isArray(field.value) ? [...field.value] : field.value,
    ]),
  )
  const params = new URLSearchParams(raw)
  for (const [key, field] of Object.entries(fields))
    field.value = parseViewField(params, key, defaults[key], rules[key])
  const save = () => {
    // A departing component must never overwrite the destination's URL with a delayed response.
    if (window.location.hash.slice(1).split('?')[0] !== route) return
    const values = Object.fromEntries(
      Object.entries(fields).map(([key, field]) => [key, field.value]),
    )
    const current = new URLSearchParams(window.location.hash.split('?')[1] ?? '')
    const query = serializeViewFields(values, defaults, current).toString()
    const hash = `#${route}${query ? `?${query}` : ''}`
    if (window.location.hash !== hash) window.history.replaceState(window.history.state, '', hash)
    // Nested technical browsers own different keys within the same route.
    let retained = new URLSearchParams()
    try {
      retained = new URLSearchParams(sessionStorage.getItem(`${prefix}${route}`) ?? '')
    } catch {
      /* URL state remains sufficient for history. */
    }
    rememberViewRoute(route, serializeViewFields(values, defaults, retained).toString())
  }
  save()
  // Replacing this history entry keeps Back useful: it returns to the results, not each keystroke.
  watch(Object.values(fields), save, { deep: true, flush: 'sync' })
}
