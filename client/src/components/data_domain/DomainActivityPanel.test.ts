import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, expect, it, vi } from 'vitest'
import { chooseSelectOption } from '../../testUtils'
import DomainActivityPanel from './DomainActivityPanel.vue'

enableAutoUnmount(afterEach)
afterEach(() => vi.unstubAllGlobals())

it('links profiles and live items and filters deleted references without linking removed items', async () => {
  // Both entries share an actor, but only the surviving record has a details route.
  const actor = {
    actor_user_id: 9,
    actor_name: 'Emma van Dijk',
    actor_username: 'emmadijk',
    timestamp: '2026-10-24T10:42:00Z',
    entity_type: 'data_product',
  }
  const edit = { ...actor, id: 1, operation: 'update', entity_id: 18, entity_name: 'Customer 360' }
  const deletion = { ...actor, id: 2, operation: 'delete', entity_id: 42, entity_name: null }
  const fetch = vi.fn(async (input: string) => {
    const query = new URL(input, location.origin).searchParams
    const items = query.get('operation') === 'delete' ? [deletion] : [edit, deletion]
    return new Response(JSON.stringify({ items, total: items.length }))
  })
  vi.stubGlobal('fetch', fetch)
  const wrapper = mount(DomainActivityPanel, { props: { domainId: 11, domainName: 'Customer' } })
  await vi.waitFor(() => expect(wrapper.findAll('tbody tr')).toHaveLength(2))

  const [edited, deleted] = wrapper.findAll('tbody tr')
  expect(edited?.get('a[href="#users/9"]').text()).toBe('Emma van Dijk')
  expect(edited?.get('a[href="#products/18"]').text()).toBe('Customer 360')
  expect(deleted?.text()).toContain('Data product #42')
  expect(deleted?.findAll('a')).toHaveLength(1)
  expect(deleted?.get('button').text()).toBe('View deletion details')

  await chooseSelectOption(wrapper, 'domain-activity-type', 'Deleted')
  await vi.waitFor(() => expect(wrapper.findAll('tbody tr')).toHaveLength(1))
  expect(fetch.mock.lastCall?.[0]).toContain(
    '/domains/11/activity?offset=0&limit=20&operation=delete',
  )
})
