import { confirmAction } from '../../composables/useActionConfirmation'
import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi, beforeEach } from 'vitest'
import type { User } from '../../services/auth'
import type { Glossary } from '../../services/glossaries'
import type { RelationshipTypeCreate } from '../../services/generated/relationship_type_create'
import type { StarterRelationshipResponse } from '../../services/generated/starter_relationship_response'
import GlossaryRelationshipTypesPanel from './GlossaryRelationshipTypesPanel.vue'
import { calls, glossaries, json, ownsType, stubFetch } from './testData'
import { getEffectiveCapabilities } from '../../services/authorization'

afterEach(() => vi.unstubAllGlobals())

const user = (id: number, role: User['role'] = 'guest'): User => ({
  id,
  username: 'u',
  firstname: 'U',
  lastname: 'V',
  email: 'u@v.w',
  is_disabled: false,
  roles_and_responsibilities: [],
  role,
})
const glossary: Glossary = {
  ...glossaries[0],
  status: 'public',
  allow_incoming_cross_glossary_relationships: false,
  allow_outgoing_cross_glossary_relationships: false,
}
const retiredType = { ...ownsType, id: 7, key: 'old', label: 'old link', state: 'retired' as const }

function setup(list = [ownsType, retiredType]) {
  return stubFetch((url, init) => {
    const path = url.pathname.replace('/api', '')
    const method = init?.method ?? 'GET'
    if (path === '/glossaries/20/relationship-types' && method === 'GET') return json(list)
    if (path === '/glossaries/20/relationship-types' && method === 'POST') {
      return json(
        { detail: 'A relationship type with this key already exists in the glossary' },
        409,
      )
    }
    if (path === '/glossaries/20/relationship-types/5' && method === 'PUT')
      return json({ detail: 'stale' }, 412)
    if (path === '/glossaries/20/relationship-types/5/retire')
      return json({ ...ownsType, state: 'retired' })
    return undefined
  })
}

const mountPanel = (currentUser: User) => {
  const wrapper = mount(GlossaryRelationshipTypesPanel, { props: { glossary, currentUser } })
  const dialog = wrapper.find('dialog')
  if (dialog.exists()) {
    const element = dialog.element as HTMLDialogElement
    element.showModal = () => element.setAttribute('open', '')
    element.close = () => element.removeAttribute('open')
  }
  return wrapper
}

const starterDefinitions: RelationshipTypeCreate[] = [
  {
    key: 'is_a',
    label: 'is a kind of',
    inverse_label: 'has subtype',
    description: 'Indicates that the subject is a subtype or specialization of the object.',
    hierarchical: true,
    acyclic: true,
    allow_self: false,
  },
  {
    key: 'part_of',
    label: 'is part of',
    inverse_label: 'has part',
    description: 'Indicates that the subject is a constituent part of the object.',
    hierarchical: true,
    acyclic: true,
    allow_self: false,
  },
  {
    key: 'derived_from',
    label: 'is derived from',
    inverse_label: 'is source of',
    description: 'Indicates that the subject originates from or is based on the object.',
    hierarchical: false,
    acyclic: false,
    allow_self: false,
  },
  {
    key: 'related_to',
    label: 'is related to',
    inverse_label: 'is related to',
    description: 'Indicates a general association between the subject and the object.',
    hierarchical: false,
    acyclic: false,
    allow_self: false,
  },
]

function starterApi(result?: StarterRelationshipResponse, status = 200, existing = [ownsType]) {
  let list = existing
  return stubFetch((url, init) => {
    const path = url.pathname.replace('/api', '')
    const method = init?.method ?? 'GET'
    if (path === '/glossaries/20/relationship-types') return json(list)
    if (path === '/glossaries/20/relationship-types/starter-kit' && method === 'GET')
      return json(starterDefinitions)
    if (path === '/glossaries/20/relationship-types/starter-kit' && method === 'POST') {
      if (status !== 200) return json({ detail: 'Unable to install the kit' }, status)
      list = [
        ...list,
        ...starterDefinitions.map((type, index) => ({ ...ownsType, ...type, id: index + 50 })),
      ]
      return json(
        result ?? {
          created_count: 4,
          skipped_count: 0,
          results: starterDefinitions.map((type, index) => ({
            key: type.key,
            relationship_type_id: index + 50,
            outcome: 'created',
          })),
        },
      )
    }
    return undefined
  })
}

describe('GlossaryRelationshipTypesPanel', () => {
  it('lists active types by default and filters by state and search', async () => {
    vi.mocked(getEffectiveCapabilities).mockResolvedValue({
      resource_type: 'glossary',
      manage_relationships: false,
    })
    setup()
    const wrapper = mountPanel(user(9))
    await flushPromises()
    expect(wrapper.find('table').text()).toContain('owns')
    expect(wrapper.find('table').text()).not.toContain('old link')
    expect(wrapper.text()).not.toContain('Add relationship type')
    expect(wrapper.text()).not.toContain('Add starter relationships')
    await wrapper.find('#relationship-type-search').setValue('zzz')
    expect(wrapper.text()).toContain('No relationship types match')
  })

  describe('starter relationships confirmation', () => {
    it('preserves the current pagination after installation', async () => {
      starterApi(
        undefined,
        200,
        Array.from({ length: 12 }, (_, index) => ({
          ...ownsType,
          id: index + 100,
          key: `owns_${index}`,
        })),
      )
      const wrapper = mountPanel(user(1))
      await flushPromises()
      await wrapper
        .findAll('button')
        .find((button) => button.text() === 'Next')!
        .trigger('click')
      expect(wrapper.text()).toContain('Page 2 of 2')
      await wrapper.get('.relationship-types-header .secondary-button').trigger('click')
      await flushPromises()
      await wrapper.get('dialog .save-button').trigger('click')
      await flushPromises()
      expect(wrapper.text()).toContain('Page 2 of 2')
      wrapper.unmount()
    })

    it('shows loading and lets users retry a failed vocabulary preview', async () => {
      const mock = starterApi()
      const handler = mock.getMockImplementation()!
      let complete!: (response: Response) => void
      mock.mockImplementation((input, init) => {
        if (String(input).endsWith('/starter-kit') && init?.method === 'GET') {
          return new Promise<Response>((resolve) => {
            complete = resolve
          })
        }
        return handler(input, init)
      })
      const wrapper = mountPanel(user(1))
      await flushPromises()
      await wrapper.get('.relationship-types-header .secondary-button').trigger('click')
      expect(wrapper.get('dialog').text()).toContain('Loading starter relationships...')
      expect(wrapper.get('dialog .save-button').attributes('disabled')).toBeDefined()
      complete(json({ detail: 'Preview unavailable' }, 500))
      await flushPromises()
      expect(wrapper.get('dialog [role="alert"]').text()).toContain('Retry loading')
      mock.mockImplementation(handler)
      await wrapper
        .get('dialog')
        .findAll('button')
        .find((button) => button.text() === 'Retry loading')!
        .trigger('click')
      await flushPromises()
      expect(wrapper.get('dialog').findAll('li')).toHaveLength(4)
      expect(wrapper.get('dialog .save-button').attributes('disabled')).toBeUndefined()
      wrapper.unmount()
    })

    it('shows the starter action beside manual creation for owners and admins', async () => {
      starterApi()
      for (const currentUser of [user(1), user(9, 'admin')]) {
        const wrapper = mountPanel(currentUser)
        await flushPromises()
        const actions = wrapper.find('.relationship-types-header .relationship-type-actions')
        expect(actions.findAll('button').map((button) => button.text())).toEqual([
          'Add starter relationships',
          'Add relationship type',
        ])
        wrapper.unmount()
      }
    })

    it('previews server definitions and existing active/retired keys, and cancels without writing', async () => {
      const mock = starterApi(undefined, 200, [
        { ...ownsType, key: 'related_to' },
        { ...retiredType, key: 'is_a' },
      ])
      const wrapper = mountPanel(user(1))
      await flushPromises()
      await wrapper.get('.relationship-types-header .secondary-button').trigger('click')
      await flushPromises()
      const dialog = wrapper.get('dialog[open]')
      expect(dialog.attributes('aria-labelledby')).toBe('starter-relationships-title')
      expect(dialog.attributes('aria-describedby')).toBe('starter-relationships-help')
      expect(dialog.text()).toContain('Existing types will remain unchanged.')
      expect(dialog.findAll('li')).toHaveLength(4)
      for (const definition of starterDefinitions) {
        expect(dialog.text()).toContain(definition.label)
        expect(dialog.text()).toContain(definition.description)
        expect(dialog.text()).toContain(definition.inverse_label)
      }
      expect(dialog.findAll('li')[0].text()).toContain('Already exists (retired)')
      expect(dialog.findAll('li')[1].text()).toContain(
        'Hierarchical: Yes. Acyclic: Yes. Allow self: No.',
      )
      expect(dialog.findAll('li')[2].text()).toContain('Missing; will be added.')
      expect(dialog.findAll('li')[3].text()).toContain('Already exists (active)')
      await dialog.get('.secondary-button').trigger('click')
      expect(wrapper.find('dialog[open]').exists()).toBe(false)
      expect(calls(mock, 'POST', '/glossaries/20/relationship-types/starter-kit')).toHaveLength(0)
      wrapper.unmount()
    })

    it('submits no client definitions or actor ids, refreshes the list and preserves search', async () => {
      const mock = starterApi()
      const wrapper = mountPanel(user(1))
      await flushPromises()
      await wrapper.get('#relationship-type-search').setValue('owns')
      await wrapper.get('.relationship-types-header .secondary-button').trigger('click')
      await flushPromises()
      await wrapper.get('dialog .save-button').trigger('click')
      await flushPromises()
      const posts = calls(mock, 'POST', '/glossaries/20/relationship-types/starter-kit')
      expect(posts).toHaveLength(1)
      expect(posts[0][1]?.body).toBeUndefined()
      expect(calls(mock, 'GET', '/glossaries/20/relationship-types')).toHaveLength(2)
      expect(wrapper.text()).toContain('Added 4 starter relationship types. 0 already existed.')
      expect((wrapper.get('#relationship-type-search').element as HTMLInputElement).value).toBe(
        'owns',
      )
      expect(wrapper.get('table').text()).toContain('owns')
      expect(wrapper.get('table').text()).not.toContain('is a kind of')
      wrapper.unmount()
    })

    it.each([
      [3, 1, 'Added 3 starter relationship types. 1 already existed.'],
      [0, 4, 'All starter relationship keys already exist. No types were added.'],
    ])(
      'reports counts and retired keys for a %i-created result',
      async (created, skipped, message) => {
        starterApi({
          created_count: created,
          skipped_count: skipped,
          results: [{ key: 'is_a', relationship_type_id: 7, outcome: 'existing_retired' }],
        })
        const wrapper = mountPanel(user(1))
        await flushPromises()
        await wrapper.get('.relationship-types-header .secondary-button').trigger('click')
        await flushPromises()
        await wrapper.get('dialog .save-button').trigger('click')
        await flushPromises()
        expect(wrapper.text()).toContain(message)
        expect(wrapper.text()).toContain(
          'Some starter keys belong to retired types and were not reactivated.',
        )
        wrapper.unmount()
      },
    )

    it('prevents duplicate pending submissions and Escape dismissal', async () => {
      const mock = starterApi()
      const handler = mock.getMockImplementation()!
      let complete!: (response: Response) => void
      mock.mockImplementation((input, init) => {
        if (String(input).endsWith('/starter-kit') && init?.method === 'POST') {
          return new Promise<Response>((resolve) => {
            complete = resolve
          })
        }
        return handler(input, init)
      })
      const wrapper = mountPanel(user(1))
      await flushPromises()
      await wrapper.get('.relationship-types-header .secondary-button').trigger('click')
      await flushPromises()
      await wrapper.get('dialog .save-button').trigger('click')
      expect(wrapper.get('dialog .save-button').attributes('disabled')).toBeDefined()
      expect(wrapper.get('dialog').text()).toContain('Adding starter relationships...')
      await wrapper.get('dialog .save-button').trigger('click')
      await wrapper.get('dialog').trigger('cancel')
      expect(wrapper.find('dialog[open]').exists()).toBe(true)
      expect(calls(mock, 'POST', '/glossaries/20/relationship-types/starter-kit')).toHaveLength(1)
      complete(json({ created_count: 0, skipped_count: 4, results: [] }))
      await flushPromises()
      wrapper.unmount()
    })

    it('keeps the dialog open with an actionable error and enables retry', async () => {
      starterApi(undefined, 500)
      const wrapper = mountPanel(user(1))
      await flushPromises()
      await wrapper.get('.relationship-types-header .secondary-button').trigger('click')
      await flushPromises()
      await wrapper.get('dialog .save-button').trigger('click')
      await flushPromises()
      expect(wrapper.get('dialog[open] [role="alert"]').text()).toContain('Please retry.')
      expect(wrapper.get('dialog .save-button').attributes('disabled')).toBeUndefined()
      expect(wrapper.text()).not.toContain('Added 4 starter')
      wrapper.unmount()
    })
  })

  it('shows the empty state with a create action for the owner', async () => {
    setup([])
    const wrapper = mountPanel(user(1))
    await flushPromises()
    expect(wrapper.text()).toContain('No relationship types have been defined for this glossary.')
    expect(
      wrapper.findAll('button').some((button) => button.text() === 'Add relationship type'),
    ).toBe(true)
  })

  it('shows field errors and reports a duplicate key on the key field', async () => {
    const mock = setup()
    const wrapper = mountPanel(user(1))
    await flushPromises()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Add relationship type')!
      .trigger('click')
    await wrapper.find('#relationship-type-key').setValue('Bad Key')
    await wrapper.find('form').trigger('submit')
    expect(calls(mock, 'POST', '/glossaries/20/relationship-types')).toHaveLength(0)
    expect(wrapper.find('#relationship-type-key-error').exists()).toBe(true)
    expect(wrapper.find('#relationship-type-label-error').exists()).toBe(true)
    expect(wrapper.find('#relationship-type-description-error').exists()).toBe(true)
    await wrapper.find('#relationship-type-key').setValue('owns')
    await wrapper.find('#relationship-type-label').setValue('owns')
    await wrapper.find('#relationship-type-description').setValue('Ownership')
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    const post = calls(mock, 'POST', '/glossaries/20/relationship-types')
    expect(JSON.parse(String(post[0][1]?.body))).toMatchObject({
      key: 'owns',
      label: 'owns',
      description: 'Ownership',
    })
    expect(wrapper.find('#relationship-type-key-error').text()).toContain('already exists')
  })

  it('offers to reload after a stale edit', async () => {
    setup()
    const wrapper = mountPanel(user(1))
    await flushPromises()
    await wrapper.find('button[aria-label="Edit relationship type owns"]').trigger('click')
    await wrapper.find('#relationship-type-description').setValue('Changed')
    await wrapper.find('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('changed by someone else')
    expect(wrapper.findAll('button').some((button) => button.text() === 'Reload latest')).toBe(true)
  })

  it('retires a type for an admin using its row version', async () => {
    const mock = setup()
    vi.mocked(confirmAction).mockResolvedValue(true)
    const wrapper = mountPanel(user(9, 'admin'))
    await flushPromises()
    await wrapper.find('button[aria-label="Retire relationship type owns"]').trigger('click')
    await flushPromises()
    const retire = calls(mock, 'POST', '/glossaries/20/relationship-types/5/retire')
    expect((retire[0][1]?.headers as Record<string, string>)['If-Match']).toBe('"1"')
  })
})

// Each workflow starts with an independent explicit confirmation response.
vi.mock('../../composables/useActionConfirmation', () => ({ confirmAction: vi.fn() }))
beforeEach(() => vi.mocked(confirmAction).mockResolvedValue(true))
