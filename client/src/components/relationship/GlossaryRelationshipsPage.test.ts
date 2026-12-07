import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { User } from '../../services/auth'
import GlossaryRelationshipsPage from './GlossaryRelationshipsPage.vue'
import { glossaries, json, ownsType, relationship, stubFetch } from './testData'

afterEach(() => vi.unstubAllGlobals())

const user: User = {
  id: 1,
  username: 'a',
  firstname: 'A',
  lastname: 'B',
  email: 'a@b.c',
  is_disabled: false,
  roles_and_responsibilities: [],
  role: 'guest',
}

function setup(total = 30) {
  return stubFetch((url) => {
    const path = url.pathname.replace('/api', '')
    if (path === '/glossaries/20') return json(glossaries[0])
    if (path === '/glossaries') return json(glossaries)
    if (path === '/glossaries/20/relationship-types') return json([ownsType])
    if (path === '/glossaries/20/relationships') {
      const offset = Number(url.searchParams.get('offset'))
      return json({ items: [relationship({ id: offset + 1 })], total, offset, limit: 25 })
    }
    return undefined
  })
}

const overviewCalls = (mock: ReturnType<typeof setup>) =>
  mock.mock.calls
    .map(([input]) => new URL(String(input), 'http://localhost'))
    .filter((url) => url.pathname.endsWith('/relationships'))

describe('GlossaryRelationshipsPage', () => {
  it('lists relationships read-only with range text and pages', async () => {
    const mock = setup()
    const wrapper = mount(GlossaryRelationshipsPage, {
      props: { glossaryId: 20, currentUser: user },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('Showing 1–1 of 30')
    expect(wrapper.find('table').text()).toContain('Finance glossary')
    expect(wrapper.find('table button').exists()).toBe(false)
    const next = wrapper.findAll('button').find((button) => button.text() === 'Next')!
    await next.trigger('click')
    await flushPromises()
    expect(overviewCalls(mock).slice(-1)[0].searchParams.get('offset')).toBe('25')
  })

  it('sends subject, predicate, target, direction and state filters', async () => {
    const mock = setup()
    const wrapper = mount(GlossaryRelationshipsPage, {
      props: { glossaryId: 20, currentUser: user },
    })
    await flushPromises()
    await wrapper.find('#relationship-filter-subject').setValue('Cust')
    await wrapper.find('#relationship-filter-target').setValue('Acc')
    await wrapper.find('#relationship-filter-type').setValue('5')
    await wrapper.find('#relationship-filter-direction').setValue('incoming')
    await wrapper.find('#relationship-filter-state').setValue('draft')
    await new Promise((resolve) => setTimeout(resolve, 400))
    await flushPromises()
    const params = overviewCalls(mock).slice(-1)[0].searchParams
    expect(params.get('subject')).toBe('Cust')
    expect(params.get('target')).toBe('Acc')
    expect(params.get('relationship_type_id')).toBe('5')
    expect(params.get('direction')).toBe('incoming')
    expect(params.get('state')).toBe('draft')
    expect(params.get('offset')).toBe('0')
  })

  it('shows an error for an unreadable glossary without naming endpoints', async () => {
    stubFetch((url) =>
      url.pathname.endsWith('/relationships')
        ? json({ detail: 'Glossary not found' }, 404)
        : json({}, 404),
    )
    const wrapper = mount(GlossaryRelationshipsPage, {
      props: { glossaryId: 20, currentUser: user },
    })
    await flushPromises()
    expect(wrapper.find('[role="alert"]').text()).not.toMatch(/\/api|relationships\b.*endpoint/i)
  })
})
