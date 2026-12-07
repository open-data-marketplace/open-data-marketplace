import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import TagsOverview from './TagsOverview.vue'
import SectionDirectory from '../application/SectionDirectory.vue'
import * as api from '../../services/tags'
import type { User } from '../../services/auth'

vi.mock('../../services/tags', async (original) => ({
  ...(await original<typeof import('../../services/tags')>()),
  listTags: vi.fn(),
}))

const tag: api.Tag = {
  id: 11,
  name: 'Reference Data',
  slug: 'reference-data',
  description: 'Shared codes and calendars.',
  color: '#ece8e2',
  is_active: true,
  created_at: '2026-10-26',
  updated_at: '2026-10-26',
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
  vi.mocked(api.listTags).mockReset()
  vi.mocked(api.listTags).mockResolvedValue({ items: [tag], total: 1 })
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
  expect(api.listTags).toHaveBeenCalledWith(
    { isActive: true, offset: 0, limit: 20 },
    expect.any(AbortSignal),
  )
  expect(wrapper.get('h1').text()).toBe('Tags')
  expect(wrapper.get('.marketplace-brand-statement').text().replace(/\s+/g, ' ')).toBe(
    'Discover trusted data',
  )
  expect(
    wrapper.find('.tags-overview__hero.entity-hero--bleed nav[aria-label="Breadcrumb"]').exists(),
  ).toBe(true)
  expect(wrapper.get('a[href="#tags/11"]').text()).toContain('Shared codes and calendars.')
  expect(wrapper.findAll('button')).toHaveLength(0)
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

it('provides description copy for tags without descriptions', async () => {
  vi.mocked(api.listTags).mockResolvedValue({ items: [{ ...tag, description: null }], total: 1 })
  const wrapper = render()
  await flushPromises()
  expect(wrapper.text()).toContain('Explore catalogue content connected by this Tag.')
})

it('shows a deliberate empty state', async () => {
  vi.mocked(api.listTags).mockResolvedValue({ items: [], total: 0 })
  const wrapper = render()
  await flushPromises()
  expect(wrapper.get('[role="status"]').text()).toBe('No active tags are available.')
  expect(wrapper.find('.tags-overview__grid').exists()).toBe(false)
})

it('reports failed requests and retries without presenting an empty catalogue', async () => {
  vi.mocked(api.listTags).mockRejectedValueOnce(new Error('Catalogue unavailable'))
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
  vi.mocked(api.listTags).mockResolvedValue({ items: [tag], total: 21 })
  const wrapper = render()
  await flushPromises()
  vi.mocked(api.listTags).mockRejectedValueOnce(new Error('Next page unavailable'))
  await wrapper.get('button[aria-label="Page 2"]').trigger('click')
  await flushPromises()
  expect(api.listTags).toHaveBeenLastCalledWith(
    { isActive: true, offset: 20, limit: 20 },
    expect.any(AbortSignal),
  )
  await wrapper.get('[role="alert"] button').trigger('click')
  await flushPromises()
  // A temporary failure must not send readers back to the first page.
  expect(api.listTags).toHaveBeenLastCalledWith(
    { isActive: true, offset: 20, limit: 20 },
    expect.any(AbortSignal),
  )
  await wrapper.get('button[aria-label="Page 2"]').trigger('click')
  await flushPromises()
  expect(wrapper.get('button[aria-current="page"]').text()).toBe('2')
})

it('aborts an in-flight request when leaving the overview', async () => {
  vi.mocked(api.listTags).mockReturnValue(new Promise(() => {}))
  const wrapper = render()
  const signal = vi.mocked(api.listTags).mock.lastCall?.[1]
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
