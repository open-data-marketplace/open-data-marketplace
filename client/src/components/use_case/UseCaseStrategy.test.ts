import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { reactive } from 'vue'
import { chooseSelectOption } from '../../testUtils'
import UseCaseForm from './UseCaseForm.vue'
import UseCaseStrategyPanel from './UseCaseStrategyPanel.vue'
import type { UseCaseWrite, UseCaseDetailResponse } from '../../services/useCases'

const drivers = [
  { id: 1, code: 'regulatory_compliance', name: 'Regulatory & Compliance' },
  { id: 2, code: 'risk_management', name: 'Risk Management' },
]
const core: UseCaseWrite = {
  name: 'Regulatory reporting',
  description: 'Mandatory reporting',
  business_objective: 'Meet obligations',
  type: 'defensive',
  status: 'active',
  domain_id: 1,
  use_case_owner_id: 7,
  strategic_importance: null,
  strategic_drivers: [],
  strategic_justification: null,
}
function setupForm(values: UseCaseWrite = core) {
  // Authoring uses the same controlled catalogue as the API, while failed submissions retain the draft.
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json(drivers)),
  )
  const wrapper = mount(UseCaseForm, {
    props: {
      // The editor owns a reactive draft so each driver updates the next checkbox's selection.
      modelValue: reactive(structuredClone(values)),
      mode: 'create',
      saving: false,
      domains: [],
      users: [],
      canEditOwner: false,
    },
  })
  return wrapper
}
afterEach(() => {
  vi.unstubAllGlobals()
  document.body.innerHTML = ''
})

describe('Strategic Use Case assessment', () => {
  it('supports multiple drivers and conditionally requires justification for Critical and High', async () => {
    const wrapper = setupForm()
    await flushPromises()
    await wrapper.get('input[value="regulatory_compliance"]').setValue(true)
    await wrapper.get('input[value="risk_management"]').setValue(true)
    expect(wrapper.props('modelValue').strategic_drivers).toEqual([
      'regulatory_compliance',
      'risk_management',
    ])
    await chooseSelectOption(wrapper, 'use-case-strategic-importance', 'Critical')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('submit')).toBeUndefined()
    expect(wrapper.get('#strategy-error').text()).toContain('High or Critical')
    await wrapper.get('#use-case-strategic-justification').setValue(' \t ')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('submit')).toBeUndefined()
    await wrapper.get('#use-case-strategic-justification').setValue('Required by regulation')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('submit')).toHaveLength(1)
    expect(wrapper.props('modelValue').strategic_importance).toBe('critical')
    wrapper.unmount()
  })

  it('loads saved assessment selections without affecting business narrative', async () => {
    const wrapper = setupForm({
      ...core,
      strategic_importance: 'high',
      strategic_drivers: ['risk_management'],
      strategic_justification: 'Enterprise risk reduction',
    })
    await flushPromises()
    expect(wrapper.get('input[value="risk_management"]').element).toHaveProperty('checked', true)
    expect(wrapper.get('#use-case-strategic-justification').element).toHaveProperty(
      'value',
      'Enterprise risk reduction',
    )
    expect(wrapper.get('#use-case-name').element).toHaveProperty('value', core.name)
    wrapper.unmount()
  })

  it('shows explicit unclassified metadata and real assessor details', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => Response.json(drivers)),
    )
    const record: UseCaseDetailResponse = {
      ...core,
      id: 1,
      created_at: '2026-11-01T10:00:00Z',
      updated_at: '2026-11-01T10:00:00Z',
      business_terms: [],
      owner: {
        id: 7,
        username: 'alex',
        firstname: 'Alex',
        lastname: 'Example',
      },
      domain: {
        id: 1,
        name: 'Risk',
        description: 'Risk management',
        functional_owner_id: 7,
        icon: 'shield',
      },
    }
    const wrapper = mount(UseCaseStrategyPanel, { props: { useCase: record } })
    await flushPromises()
    expect(wrapper.text()).toContain('Not yet assessed')
    expect(wrapper.text()).not.toContain('Medium')
    await wrapper.setProps({
      useCase: {
        ...record,
        strategic_importance: 'high',
        strategic_drivers: ['risk_management'],
        strategic_justification: 'Enterprise risk reduction',
        strategic_assessed_at: '2026-11-01T10:00:00Z',
        strategic_assessed_by: {
          id: 7,
          firstname: 'Alex',
          lastname: 'Example',
          username: 'alex',
        },
      },
    })
    expect(wrapper.text()).toContain('High')
    expect(wrapper.text()).toContain('Risk Management')
    expect(wrapper.text()).toContain('Alex Example')
    expect(wrapper.get('time').attributes('datetime')).toBe('2026-11-01T10:00:00Z')
    wrapper.unmount()
  })
})
