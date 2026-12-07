import { vi } from 'vitest'
import { flushPromises, type VueWrapper } from '@vue/test-utils'

export function dataProductPageFixture<T extends { domain_id: number }>(items: T[]) {
  // Shared API fixtures expose page totals and aggregate counts without a real catalogue server.
  const ids = [...new Set(items.map((item) => item.domain_id))]
  return {
    items: items.map((item) => ({
      domain_name: `Domain ${item.domain_id}`,
      owner_name: 'Test owner',
      data_quality: {
        score: null,
        rag_status: 'unknown',
        total_assets: 0,
        assessed_assets: 0,
        unassessed_assets: 0,
        asset_coverage: '0.00',
        coverage: '0.00',
        total_checks: 0,
        passed_checks: 0,
        warned_checks: 0,
        failed_checks: 0,
        error_checks: 0,
        last_assessed_at: null,
      },
      ...item,
    })),
    total: items.length,
    catalogue_total: items.length,
    facets: {
      domains: ids.map((id) => ({
        id,
        name: `Domain ${id}`,
        count: items.filter((item) => item.domain_id === id).length,
      })),
      statuses: {},
      types: {},
      certifications: {},
    },
    quality_counts: { green: 0, amber: 0, red: 0, unknown: items.length },
  }
}

export async function chooseDomainOptions(wrapper: VueWrapper, id: string, labels: string[]) {
  // Exercise real checkbox choices while leaving page-specific exact/branch and Apply behavior intact.
  const trigger = wrapper.get(`#${id}-trigger`)
  if (trigger.attributes('aria-expanded') !== 'true') await trigger.trigger('click')
  await flushAsyncViews()
  const scoped = wrapper.find(`#${id}-panel`)
  const panel = document.getElementById(`${id}-panel`) ?? (scoped.exists() ? scoped.element : null)
  if (!panel) throw new Error(`Unable to find Domain picker "${id}"`)
  const clear = [...panel.querySelectorAll<HTMLButtonElement>('button')].find(
    (button) => button.textContent?.trim() === 'All domains',
  )!
  clear.click()
  await flushPromises()
  for (const label of labels) {
    const search = panel.querySelector<HTMLInputElement>('input[type="search"]')!
    search.value = label
    search.dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()
    const choice = [...panel.querySelectorAll<HTMLInputElement>('input[type="checkbox"]')].find(
      (input) =>
        [...(input.labels ?? [])].some(
          (item) => item.textContent?.trim().toLocaleLowerCase() === label.toLocaleLowerCase(),
        ),
    )
    if (!choice) throw new Error(`Unable to find Domain "${label}"`)
    if (!choice.checked) choice.click()
    await flushPromises()
  }
  const apply = [...panel.querySelectorAll<HTMLButtonElement>('button')].find(
    (button) => button.textContent?.trim() === 'Apply',
  )
  apply?.click()
  document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))
  await flushPromises()
}

export async function chooseSelectOption(wrapper: VueWrapper, id: string, label: string) {
  if (wrapper.find(`#${id}-trigger`).exists()) {
    await chooseDomainOptions(wrapper, id, label === 'All domains' ? [] : [label])
    return
  }
  await wrapper.get(`#${id}[role="combobox"]`).trigger('click')
  await flushAsyncViews()

  const normalizedLabel = label.toLocaleLowerCase()
  const wrapperListbox = wrapper.find(`#${id}-listbox`)
  const listbox =
    document.getElementById(`${id}-listbox`) ??
    (wrapperListbox.exists() ? wrapperListbox.element : null)
  // Single-Domain trees expose native choices after ancestor-aware search.
  if (listbox?.querySelector('[role="radiogroup"]')) {
    const search = listbox.querySelector<HTMLInputElement>('input[type="search"]')!
    search.value = label
    search.dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()
    const radio = [...listbox.querySelectorAll<HTMLInputElement>('input[type="radio"]')].find(
      (input) =>
        [...(input.labels ?? [])].some((item) =>
          item.textContent?.trim().toLocaleLowerCase().includes(normalizedLabel),
        ),
    )
    if (!radio) throw new Error(`Unable to find AppSelect Domain "${label}"`)
    radio.click()
    await flushPromises()
    return
  }
  const option = [...(listbox?.querySelectorAll<HTMLElement>('[role="option"]') ?? [])].find(
    (candidate) =>
      candidate
        .querySelector('.app-select__option-label')
        ?.textContent?.trim()
        .toLocaleLowerCase()
        .includes(normalizedLabel),
  )
  if (!option) throw new Error(`Unable to find AppSelect option "${label}"`)
  option.click()
  await flushPromises()
}

export async function flushAsyncViews() {
  // Wait for lazy pages and any panels they import before inspecting the rendered UI.
  await flushPromises()
  await vi.dynamicImportSettled()
  await flushPromises()
}

export function managedUserPageFixture<T>(
  items: T[],
  total = items.length,
  catalogueTotal = total,
  offset = 0,
) {
  // Administrator fixtures model server totals separately from the visible directory rows.
  return {
    items: items.map((item) => ({ open_issue_count: 0, ...item })),
    total,
    catalogue_total: catalogueTotal,
    offset,
    limit: 25,
  }
}

export function directoryResponse(
  input: RequestInfo | URL,
  people: readonly {
    id: number
    username?: string
    firstname?: string
    lastname?: string
    email?: string
  }[],
): Response | undefined {
  // Model the bounded identity and owner-search contracts instead of serving a full directory fixture.
  const url = new URL(String(input), 'http://localhost')
  if (!['/api/users/identities', '/api/users/search'].includes(url.pathname)) return
  const query = (url.searchParams.get('search') ?? '').toLocaleLowerCase()
  const ids = new Set(url.searchParams.getAll('ids').map(Number))
  const results = people.filter((person) =>
    url.pathname.endsWith('/identities')
      ? ids.has(person.id)
      : `${person.firstname ?? ''} ${person.lastname ?? ''} ${person.username ?? ''} ${person.email ?? ''}`
          .toLocaleLowerCase()
          .includes(query),
  )
  const body = url.pathname.endsWith('/identities')
    ? results
    : {
        items: results.slice(0, Number(url.searchParams.get('limit') ?? 20)).map((person) => ({
          id: person.id,
          display_name:
            [person.firstname, person.lastname].filter(Boolean).join(' ') || person.username,
          email: person.email ?? '',
        })),
        total: results.length,
      }
  return new Response(JSON.stringify(body), {
    status: 200,
    headers: { 'Content-Type': 'application/json' },
  })
}
