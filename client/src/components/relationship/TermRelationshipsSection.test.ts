import { confirmAction } from '../../composables/useActionConfirmation'
import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi, beforeEach } from 'vitest'
import TermRelationshipsSection from './TermRelationshipsSection.vue'
import { addStarterRelationshipTypes } from '../../services/relationships'
import {
  hasUnsavedChanges,
  resolveUnsavedDecision,
  unsavedDecision,
} from '../../composables/useUnsavedChanges'
import {
  accountTerm,
  calls,
  glossaries,
  json,
  ownsType,
  relationship,
  stubFetch,
  subjectTerm,
} from './testData'

afterEach(() => vi.unstubAllGlobals())
enableAutoUnmount(afterEach)

function api(rows = [relationship()], extra?: Parameters<typeof stubFetch>[0]) {
  let current = rows
  const mock = stubFetch((url, init) => {
    const method = init?.method ?? 'GET'
    const path = url.pathname.replace('/api', '')
    const custom = extra?.(url, init)
    if (custom) return custom
    if (path === '/business-terms/30/relationships' && method === 'GET') return json(current)
    if (path === '/business-terms/30/relationships' && method === 'POST') {
      current = [...current, relationship({ id: 101, state: 'draft', object_term_id: 31 })]
      return json(current[current.length - 1], 201)
    }
    if (path === '/business-terms/30') return json(subjectTerm)
    if (path === '/business-terms/31') return json(accountTerm)
    if (path === '/glossaries/relationship-targets') {
      const options = [
        {
          id: 21,
          name: 'Finance glossary',
          description: 'Finance vocabulary.',
          business_term_count: 2,
          is_current_glossary: false,
        },
      ]
      const query = url.searchParams.get('q')?.toLowerCase()
      return json(options.filter((option) => !query || option.name.toLowerCase().includes(query)))
    }
    if (path === '/glossaries') return json(glossaries)
    if (path === '/glossaries/20/relationship-types') return json([ownsType])
    if (path === '/business-terms/relationship-targets' && method === 'GET') {
      return json(
        url.searchParams.getAll('target_glossary_id').includes('21')
          ? [accountTerm]
          : [{ ...accountTerm, glossary_id: 20, name: 'Customer account' }],
      )
    }
    return undefined
  })
  return mock
}

const mountSection = (canEdit: boolean) =>
  mount(TermRelationshipsSection, {
    props: { term: subjectTerm, canEdit },
    attachTo: document.body,
  })

describe('TermRelationshipsSection', () => {
  it('refreshes a mounted type picker only when its glossary receives a starter kit', async () => {
    let installed = false
    const mock = api([], (url, init) => {
      const path = url.pathname.replace('/api', '')
      if (path.endsWith('/starter-kit') && init?.method === 'POST') {
        installed = true
        return json({ created_count: 1, skipped_count: 3, results: [] })
      }
      if (path === '/glossaries/20/relationship-types' && installed) {
        return json([ownsType, { ...ownsType, id: 6, key: 'is_a', label: 'is a kind of' }])
      }
      return undefined
    })
    const wrapper = mountSection(true)
    await flushPromises()
    await addStarterRelationshipTypes(21)
    await flushPromises()
    expect(calls(mock, 'GET', '/glossaries/20/relationship-types')).toHaveLength(1)
    await addStarterRelationshipTypes(20)
    await flushPromises()
    expect(calls(mock, 'GET', '/glossaries/20/relationship-types')).toHaveLength(2)
    // Relationship management stays secondary while publication stays prominent.
    const addRelationship = wrapper
      .findAll('button')
      .find((button) => button.text() === 'Add relationship')!
    expect(addRelationship.classes()).toEqual(
      expect.arrayContaining(['comment-button', 'comment-button--primary']),
    )
    await addRelationship.trigger('click')
    await flushPromises()
    await wrapper.get('#relationship-type').trigger('click')
    expect(document.body.textContent).toContain('is a kind of')
    wrapper.unmount()
  })

  it('shows outgoing and incoming relationships separately with state and glossary', async () => {
    api([
      relationship(),
      relationship({
        id: 7,
        direction: 'incoming',
        subject_term_id: 40,
        subject_name: 'Invoice',
        subject_glossary_id: 21,
        object_term_id: 30,
        object_name: 'Customer',
        object_glossary_id: 20,
        owning_glossary_id: 21,
      }),
      relationship({ id: 8, state: 'draft', object_name: 'Policy', object_term_id: 32 }),
    ])
    const wrapper = mountSection(true)
    await flushPromises()
    const tables = wrapper.findAll('table')
    expect(tables).toHaveLength(2)
    expect(tables[0].text()).toContain('Account')
    expect(tables[0].text()).toContain('Finance glossary')
    expect(tables[0].text()).toContain('Published')
    expect(tables[0].text()).toContain('Draft – not yet published')
    expect(tables[1].text()).toContain('Invoice')
    expect(tables[1].text()).toContain('is owned by')
    expect(tables[1].text()).not.toContain('Retire')
    expect(wrapper.text()).toContain('Publish pending changes')
  })

  it('offers no write actions to readers', async () => {
    api()
    const wrapper = mountSection(false)
    await flushPromises()
    expect(wrapper.text()).not.toContain('Add relationship')
    expect(wrapper.find('table').text()).not.toContain('Retire')
    expect(wrapper.text()).not.toContain('Show retired')
  })

  it('confirms publishing in an HTML dialog before publishing pending changes', async () => {
    const mock = api([relationship({ state: 'draft' })], (url, init) => {
      const path = url.pathname.replace('/api', '')
      if (path === '/business-terms/30' && (init?.method ?? 'GET') === 'GET') {
        return json({ ...subjectTerm, working_revision_id: 90 })
      }
      if (path === '/business-terms/30/working/publish' && init?.method === 'POST') {
        return json({ ...subjectTerm, working_revision_id: null })
      }
      return undefined
    })
    const wrapper = mountSection(true)
    await flushPromises()

    await wrapper.find('.term-relationships__pending-actions button').trigger('click')
    const dialog = wrapper.find('dialog')
    expect(dialog.exists()).toBe(true)
    expect((dialog.element as HTMLDialogElement).open).toBe(true)
    expect(dialog.attributes('aria-labelledby')).toBe('publish-confirmation-title')
    expect(dialog.text()).toContain('Publishing makes every pending change to this term public')
    expect(calls(mock, 'POST', '/business-terms/30/working/publish')).toHaveLength(0)

    await dialog.find('button').trigger('click')
    expect((dialog.element as HTMLDialogElement).open).toBe(false)
    expect(calls(mock, 'POST', '/business-terms/30/working/publish')).toHaveLength(0)

    await wrapper.find('.term-relationships__pending-actions button').trigger('click')
    await wrapper.find('dialog button.save-button').trigger('click')
    await flushPromises()
    const publish = calls(mock, 'POST', '/business-terms/30/working/publish')
    expect(publish).toHaveLength(1)
    expect(JSON.parse(String(publish[0][1]?.body))).toEqual({ revision_id: 90 })
    expect(wrapper.text()).toContain('Pending changes published.')
  })

  it.each([false, true])(
    'creates a relationship as a draft with criticality %s and a directed preview',
    async (critical) => {
      const mock = api([])
      const wrapper = mountSection(true)
      await flushPromises()
      const add = wrapper.findAll('button').find((button) => button.text() === 'Add relationship')!
      await add.trigger('click')
      await flushPromises()
      expect((wrapper.find('#relationship-subject').element as HTMLInputElement).value).toBe(
        'Customer',
      )

      await wrapper.find('#relationship-type').trigger('click')
      const option = [...document.body.querySelectorAll<HTMLElement>('[role="option"]')].find(
        (item) => item.textContent?.includes('owns'),
      )!
      option.click()
      await flushPromises()
      await wrapper.get('#relationship-target-glossary-add').trigger('click')
      await wrapper.get('#relationship-target-glossary-search').setValue('Finance')
      await new Promise((resolve) => setTimeout(resolve, 300))
      await flushPromises()
      await wrapper
        .findAll('[role="option"]')
        .find((item) => item.text().includes('Finance glossary'))!
        .trigger('click')
      await new Promise((resolve) => setTimeout(resolve, 300))
      await flushPromises()
      await wrapper.find('input[type="radio"]').setValue(true)
      await flushPromises()
      expect(wrapper.find('.relationship-preview__sentence').text()).toBe(
        'Customer — owns → Account',
      )
      expect(wrapper.find('.relationship-preview__target').text()).toContain('Finance glossary')
      expect(wrapper.find('.relationship-preview__target').text()).toContain(
        'A ledger of transactions.',
      )
      expect(
        wrapper.findAll<HTMLInputElement>('input[name="relationship-criticality"]')[1].element
          .checked,
      ).toBe(true)
      if (critical) await wrapper.get('input[name="relationship-criticality"]').setValue()

      await wrapper.find('form.relationship-form').trigger('submit')
      await flushPromises()
      const post = calls(mock, 'POST', '/business-terms/30/relationships')
      expect(post).toHaveLength(1)
      expect(JSON.parse(String(post[0][1]?.body))).toEqual({
        relationship_type_id: 5,
        object_term_id: 31,
        is_critical: critical,
      })
      expect(wrapper.text()).toContain('Relationship saved as a draft.')
      expect(wrapper.text()).toContain('Draft – not yet published')
    },
  )

  it('supports keyboard selection of a target glossary', async () => {
    const mock = api([])
    const wrapper = mountSection(true)
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Add relationship')!
      .trigger('click')
    await flushPromises()
    await wrapper.get('#relationship-target-glossary-add').trigger('click')
    const glossarySearch = wrapper.get<HTMLInputElement>('#relationship-target-glossary-search')
    await glossarySearch.setValue('Finance')
    await new Promise((resolve) => setTimeout(resolve, 300))
    await flushPromises()
    await glossarySearch.trigger('keydown', { key: 'ArrowDown' })
    await glossarySearch.trigger('keydown', { key: 'Enter' })
    await new Promise((resolve) => setTimeout(resolve, 300))
    await flushPromises()
    expect(wrapper.text()).toContain('Finance glossary')
    const targetSearches = mock.mock.calls
      .map(([input]) => String(input))
      .filter((input) => input.includes('/business-terms/relationship-targets?'))
    expect(targetSearches[targetSearches.length - 1]).toContain('target_glossary_id=21')
  })

  it('retires a published relationship with its row version and keeps it visible', async () => {
    const mock = api([relationship()])
    vi.mocked(confirmAction).mockResolvedValue(true)
    const wrapper = mountSection(true)
    await flushPromises()
    await wrapper.get('button[aria-label="Actions for relationship to Account"]').trigger('click')
    await wrapper.find('button[aria-label="Retire relationship owns Account"]').trigger('click')
    await flushPromises()
    const retire = mock.mock.calls.find(
      ([input, init]) => String(input).includes('/relationships/100') && init?.method === 'POST',
    )
    expect(retire).toBeTruthy()
    expect((retire![1]?.headers as Record<string, string>)['If-Match']).toBe('"2"')
  })

  it('offers draft editing and removal through the compact actions menu', async () => {
    const mock = api([relationship({ id: 9, state: 'draft' })], (url, init) => {
      if (url.pathname.endsWith('/relationships/9') && init?.method === 'DELETE')
        return json(null, 204)
      return undefined
    })
    const wrapper = mountSection(true)
    await flushPromises()
    await wrapper.get('button[aria-label="Actions for relationship to Account"]').trigger('click')
    expect(wrapper.find('button[aria-label^="Edit draft relationship"]').exists()).toBe(true)
    expect(wrapper.find('button[aria-label^="Retire"]').exists()).toBe(false)
    await wrapper.find('button[aria-label^="Remove draft relationship"]').trigger('click')
    await flushPromises()
    expect(calls(mock, 'DELETE', '/business-terms/30/relationships/9')).toHaveLength(1)
  })

  it('shows server errors without extra detail', async () => {
    api([relationship()], (url, init) => {
      if (init?.method === 'POST' && url.pathname.endsWith('/relationships/100/retire')) {
        return json({ detail: 'Relationship is already retired.' }, 409)
      }
      return undefined
    })
    vi.mocked(confirmAction).mockResolvedValue(true)
    const wrapper = mountSection(true)
    await flushPromises()
    await wrapper.get('button[aria-label="Actions for relationship to Account"]').trigger('click')
    await wrapper.find('button[aria-label^="Retire relationship"]').trigger('click')
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(true)
  })

  it.each(['business_term', 'business_object', 'business_attribute'] as const)(
    'edits published criticality for %s without changing its endpoints',
    async (kind) => {
      const mock = api([relationship({ is_critical: true })], (url, init) => {
        if (url.pathname.endsWith('/relationships/100') && init?.method === 'PUT')
          return json(
            relationship({
              id: 101,
              state: 'draft',
              is_critical: false,
              replaces_relationship_id: 100,
            }),
          )
        return undefined
      })
      const wrapper = mount(TermRelationshipsSection, {
        props: { term: { ...subjectTerm, kind }, canEdit: true },
        attachTo: document.body,
      })
      await flushPromises()
      await wrapper.get('button[aria-label="Actions for relationship to Account"]').trigger('click')
      await wrapper.get('button[aria-label="Edit relationship owns Account"]').trigger('click')
      await flushPromises()
      expect(wrapper.get('#relationship-type').attributes('disabled')).toBeDefined()
      expect(wrapper.find('#relationship-target-search').exists()).toBe(false)
      const radios = wrapper.findAll<HTMLInputElement>('input[name="relationship-criticality"]')
      expect(radios[0].element.checked).toBe(true)
      expect(wrapper.text()).toContain('context of Customer')
      await radios[1].setValue()
      await wrapper.get('form.relationship-form').trigger('submit')
      await flushPromises()
      const edits = calls(mock, 'PUT', '/business-terms/30/relationships/100')
      expect(edits).toHaveLength(1)
      expect(JSON.parse(String(edits[0][1]?.body))).toEqual({
        relationship_type_id: 5,
        object_term_id: 31,
        is_critical: false,
      })
      expect((edits[0][1]?.headers as Record<string, string>)['If-Match']).toBe('"2"')
      expect(wrapper.find('.relationship-form').exists()).toBe(false)
    },
  )

  it('guards criticality-only unsaved changes and retains edits after a concurrency conflict', async () => {
    api([relationship()], (url, init) => {
      if (url.pathname.endsWith('/relationships/100') && init?.method === 'PUT')
        return json({ detail: 'The relationship has changed. Reload and try again.' }, 409)
      return undefined
    })
    const wrapper = mountSection(true)
    await flushPromises()
    await wrapper.get('button[aria-label="Actions for relationship to Account"]').trigger('click')
    await wrapper.get('button[aria-label="Edit relationship owns Account"]').trigger('click')
    await flushPromises()
    expect(hasUnsavedChanges.value).toBe(false)
    await wrapper.get('input[name="relationship-criticality"]').setValue()
    expect(hasUnsavedChanges.value).toBe(true)
    await wrapper.get('form.relationship-form').trigger('submit')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('changed')
    expect(wrapper.find('.relationship-form').exists()).toBe(true)
    await wrapper.get('.relationship-form__cancel').trigger('click')
    expect(unsavedDecision.value).not.toBeNull()
    resolveUnsavedDecision(false)
    await flushPromises()
    expect(wrapper.find('.relationship-form').exists()).toBe(true)
    await wrapper.get('.relationship-form__cancel').trigger('click')
    resolveUnsavedDecision(true)
    await flushPromises()
    expect(wrapper.find('.relationship-form').exists()).toBe(false)
  })

  it('shows independent incoming criticality in the original source contexts without incoming write actions', async () => {
    api([
      relationship({
        id: 1,
        direction: 'incoming',
        subject_name: 'Customer Address',
        subject_kind: 'business_object',
        is_critical: true,
      }),
      relationship({
        id: 2,
        direction: 'incoming',
        subject_name: 'Corporate Address',
        subject_kind: 'business_object',
        is_critical: false,
      }),
    ])
    const wrapper = mountSection(true)
    await flushPromises()
    const incoming = wrapper.get('section[aria-label="Incoming relationships"]')
    const rows = incoming.findAll('tbody tr')
    expect(rows[0].text()).toContain('Critical')
    expect(rows[0].text()).toContain('Business Object')
    expect(rows[1].text()).toContain('Not critical')
    expect(incoming.findAll('button')).toHaveLength(0)
    expect(incoming.text()).toContain('is owned by')
  })
})

// Each workflow starts with an independent explicit confirmation response.
vi.mock('../../composables/useActionConfirmation', () => ({ confirmAction: vi.fn() }))
beforeEach(() => vi.mocked(confirmAction).mockResolvedValue(true))
