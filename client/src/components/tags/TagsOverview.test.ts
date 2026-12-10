import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TagsOverview from './TagsOverview.vue'
import SectionDirectory from '../application/SectionDirectory.vue'
import * as api from '../../services/tags'
import type { User } from '../../services/auth'

vi.mock('../../services/tags', async (original) => ({
  ...(await original<typeof import('../../services/tags')>()),
  listTagOverview: vi.fn(),
}))

const tag = {
  id: 11,
  name: 'Reference Data',
  description: 'Shared codes and calendars.',
  asset_count: 7,
  color: '#dceee3',
  is_active: true,
}
const admin: User = {
  id: 1,
  username: 'admin',
  firstname: 'Admin',
  lastname: 'User',
  email: 'admin@example.test',
  role: 'admin',
  is_disabled: false,
  roles_and_responsibilities: [],
}
const guest: User = { ...admin, role: 'guest' }
const wrappers: { unmount: () => void }[] = []

beforeEach(() => {
  vi.mocked(api.listTagOverview).mockReset()
  vi.mocked(api.listTagOverview).mockResolvedValue({ items: [tag], total: 1 })
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
})

function render(currentUser?: User) {
  const wrapper = mount(TagsOverview, { props: { currentUser } })
  wrappers.push(wrapper)
  return wrapper
}

it('browses active tags with an integrated hero and real detail links', async () => {
  const wrapper = render()
  expect(wrapper.get('[role="status"]').text()).toBe('Loading tags…')
  await flushPromises()
  expect(api.listTagOverview).toHaveBeenCalledWith(
    { search: '', sort: 'name', offset: 0, limit: 20 },
    expect.any(AbortSignal),
  )
  expect(wrapper.get('h1').text()).toBe('Tags')
  expect(wrapper.get('.marketplace-brand-statement').text().replace(/\s+/g, ' ')).toBe(
    'Discover trusted data',
  )
  expect(
    wrapper.find('.tags-overview__hero.entity-hero--bleed nav[aria-label="Breadcrumb"]').exists(),
  ).toBe(true)
  const row = wrapper.get('tbody tr')
  expect(row.get('a[href="#tags/11"]').text()).toBe('Reference Data')
  expect(row.find('[role="img"][aria-label="#dceee3"]').exists()).toBe(true)
  expect(
    row
      .findAll('td')
      .slice(1, 4)
      .map((cell) => cell.text()),
  ).toEqual(['Shared codes and calendars.', 'Active', '7'])
})

it.each([undefined, guest])('hides global tag management from non-administrators', async (user) => {
  const wrapper = render(user)
  await flushPromises()
  expect(wrapper.text()).not.toContain('Manage tags')
})

it('shows global tag management to administrators', async () => {
  const wrapper = render(admin)
  await flushPromises()
  expect(wrapper.get('button').text()).toContain('Manage tags')
})

it('renders an inactive status independently of an unset color', async () => {
  // A definition without a configured color still reports its actual lifecycle status.
  vi.mocked(api.listTagOverview).mockResolvedValue({
    items: [{ ...tag, color: null, is_active: false }],
    total: 1,
  })
  const wrapper = render(admin)
  await flushPromises()
  const row = wrapper.get('tbody tr')
  expect(row.find('[role="img"][aria-label="Default color"]').exists()).toBe(true)
  expect(row.get('.marketplace-status-badge--neutral').text()).toBe('Inactive')
  expect(row.get('a[href="#tags/11"]').text()).toBe('Reference Data')
})

it('provides description copy for tags without descriptions', async () => {
  vi.mocked(api.listTagOverview).mockResolvedValue({
    items: [{ ...tag, description: null }],
    total: 1,
  })
  const wrapper = render()
  await flushPromises()
  expect(wrapper.get('.tags-overview__description').text()).toBe('—')
})

it('shows a deliberate empty state', async () => {
  vi.mocked(api.listTagOverview).mockResolvedValue({ items: [], total: 0 })
  const wrapper = render()
  await flushPromises()
  expect(wrapper.get('[role="status"]').text()).toBe(
    'No active tags yet. Tags appear here once they are added to the Marketplace.',
  )
  expect(wrapper.find('.tags-overview__table').exists()).toBe(false)
})

it('reports failed requests and retries without presenting an empty catalogue', async () => {
  vi.mocked(api.listTagOverview).mockRejectedValueOnce(new Error('Catalogue unavailable'))
  const wrapper = render()
  await flushPromises()
  expect(wrapper.get('[role="alert"]').text()).toContain('Catalogue unavailable')
  expect(wrapper.text()).not.toContain('No active tags')
  await wrapper.get('[role="alert"] button').trigger('click')
  await flushPromises()
  expect(wrapper.find('[role="alert"]').exists()).toBe(false)
  expect(wrapper.find('a[href="#tags/11"]').exists()).toBe(true)
})

it('requests later pages from the server and retains the failed page on retry', async () => {
  vi.mocked(api.listTagOverview).mockResolvedValue({ items: [tag], total: 21 })
  const wrapper = render()
  await flushPromises()
  vi.mocked(api.listTagOverview).mockRejectedValueOnce(new Error('Next page unavailable'))
  await wrapper.get('button[aria-label="Page 2"]').trigger('click')
  await flushPromises()
  expect(api.listTagOverview).toHaveBeenLastCalledWith(
    { search: '', sort: 'name', offset: 20, limit: 20 },
    expect.any(AbortSignal),
  )
  await wrapper.get('[role="alert"] button').trigger('click')
  await flushPromises()
  // A temporary failure must not send readers back to the first page.
  expect(api.listTagOverview).toHaveBeenLastCalledWith(
    { search: '', sort: 'name', offset: 20, limit: 20 },
    expect.any(AbortSignal),
  )
  await wrapper.get('button[aria-label="Page 2"]').trigger('click')
  await flushPromises()
  expect(wrapper.get('button[aria-current="page"]').text()).toBe('2')
})

it('aborts an in-flight request when leaving the overview', async () => {
  vi.mocked(api.listTagOverview).mockReturnValue(new Promise(() => {}))
  const wrapper = render()
  const signal = vi.mocked(api.listTagOverview).mock.lastCall?.[1]
  wrapper.unmount()
  expect(signal?.aborted).toBe(true)
  wrappers.pop()
})

it('makes the Tags collection reachable from the section directory without an account', async () => {
  const wrapper = mount(SectionDirectory, {
    props: { agentAvailable: false, canManageSourceSystems: false },
  })
  wrappers.push(wrapper)
  await wrapper.get('a[href="#tags"]').trigger('click')
  expect(wrapper.emitted('navigate')).toEqual([['tags']])
})

it('sorts the whole catalogue by descending asset count on first selection', async () => {
  const wrapper = render()
  await flushPromises()
  await wrapper.get('th.tag-column--asset-count button').trigger('click')
  await flushPromises()
  expect(api.listTagOverview).toHaveBeenLastCalledWith(
    { search: '', sort: '-asset_count', offset: 0, limit: 20 },
    expect.any(AbortSignal),
  )
  expect(wrapper.get('th.tag-column--asset-count').attributes('aria-sort')).toBe('descending')
})
