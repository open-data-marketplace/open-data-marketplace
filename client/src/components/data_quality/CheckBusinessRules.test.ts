import { mount, flushPromises } from '@vue/test-utils'
import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest'
import * as api from '../../services/businessRules'
import { ApiError } from '../../services/auth'
import { setAnonymousVisitor } from '../../services/accessState'
import CheckBusinessRuleCard from './CheckBusinessRuleCard.vue'
import CheckBusinessRuleDialog from './CheckBusinessRuleDialog.vue'
import MarketplaceDialog from '../shared/MarketplaceDialog.vue'

vi.mock('../../services/businessRules', () => ({
  getCheckBusinessRules: vi.fn(),
  getCheckBusinessRuleChoices: vi.fn(),
  changeCheckBusinessRule: vi.fn(),
  listRuleManagementDomains: vi.fn(),
}))
const rule: api.CheckBusinessRuleItem = {
  id: 11,
  rule_key: 'identifier',
  name: 'Customer profiles need an identifier',
  code: 'BR-001',
  description: 'Every customer profile needs an identifier.',
  version: 3,
  status: 'published',
  data_domain: { id: 1, name: 'Customer' },
  can_manage: true,
}
const target = {
  ...rule,
  id: 12,
  rule_key: 'identity',
  name: 'Customer identification is mandatory',
  code: 'BR-014',
  version: 2,
}
const page: api.CheckBusinessRulePage = {
  items: [rule],
  total: 1,
  offset: 0,
  limit: 25,
  can_link: true,
}
const global = {
  stubs: { MarketplaceDialog: { template: '<div><slot /><slot name="footer" /></div>' } },
}

beforeEach(() => {
  // A manageable current requirement is the default; individual cases narrow authority explicitly.
  vi.clearAllMocks()
  setAnonymousVisitor(false)
  vi.mocked(api.getCheckBusinessRules).mockResolvedValue(page)
  vi.mocked(api.getCheckBusinessRuleChoices).mockResolvedValue({ ...page, items: [target] })
  vi.mocked(api.listRuleManagementDomains).mockResolvedValue([rule.data_domain])
  vi.mocked(api.changeCheckBusinessRule).mockResolvedValue({
    ...page,
    items: [{ ...target, version: 3 }],
  })
})
afterEach(() => {
  setAnonymousVisitor(false)
})

describe('Check Business Rule evidence', () => {
  it('requires confirmation before unlinking and leaves the Rule and check available', async () => {
    // Reviewing or cancelling removal never changes the evidence relationship.
    vi.mocked(api.changeCheckBusinessRule).mockResolvedValue({ ...page, items: [], total: 0 })
    const wrapper = mount(CheckBusinessRuleCard, { props: { checkId: 7 }, global })
    await flushPromises()
    await wrapper.get('button[aria-label="Unlink business rule BR-001"]').trigger('click')
    let dialog = wrapper.getComponent(MarketplaceDialog)
    expect(dialog.text()).toContain(rule.name)
    expect(dialog.text()).toContain('business rule and check will remain available')
    expect(api.changeCheckBusinessRule).not.toHaveBeenCalled()
    await dialog
      .findAll('button')
      .find((button) => button.text() === 'Cancel')!
      .trigger('click')
    expect(wrapper.findComponent(MarketplaceDialog).exists()).toBe(false)
    expect(api.changeCheckBusinessRule).not.toHaveBeenCalled()
    await wrapper.get('button[aria-label="Unlink business rule BR-001"]').trigger('click')
    dialog = wrapper.getComponent(MarketplaceDialog)
    await dialog
      .findAll('button')
      .find((button) => button.text() === 'Unlink business rule')!
      .trigger('click')
    await flushPromises()
    expect(api.changeCheckBusinessRule).toHaveBeenCalledWith(7, {
      source_rule_id: 11,
      target_rule_id: null,
    })
    expect(wrapper.findComponent(MarketplaceDialog).exists()).toBe(false)
    expect(wrapper.text()).toContain('No business rules linked.')
    expect(wrapper.get('[role=status]').text()).toContain('Business rule unlinked.')
    wrapper.unmount()
  })

  it('retains the link after a failed unlink and supports retry', async () => {
    // An unavailable save does not remove a row or ask the user to find it again.
    vi.mocked(api.changeCheckBusinessRule).mockRejectedValueOnce(new Error('Unavailable'))
    const wrapper = mount(CheckBusinessRuleCard, { props: { checkId: 7 }, global })
    await flushPromises()
    await wrapper.get('button[aria-label="Unlink business rule BR-001"]').trigger('click')
    const dialog = wrapper.getComponent(MarketplaceDialog)
    const confirm = dialog
      .findAll('button')
      .find((button) => button.text() === 'Unlink business rule')!
    await confirm.trigger('click')
    await flushPromises()
    expect(dialog.get('[role=alert]').text()).toContain('Try again')
    expect(wrapper.findAll('.rule-evidence__row')).toHaveLength(1)
    vi.mocked(api.changeCheckBusinessRule).mockResolvedValueOnce({ ...page, items: [], total: 0 })
    await confirm.trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('No business rules linked.')
    wrapper.unmount()
  })

  it('blocks duplicate unlink requests and dismissal while the confirmed save is pending', async () => {
    // A slow server response must not submit removal twice or leave an ambiguous closed dialog.
    let finish!: (value: api.CheckBusinessRulePage) => void
    vi.mocked(api.changeCheckBusinessRule).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve
        }),
    )
    const wrapper = mount(CheckBusinessRuleCard, { props: { checkId: 7 }, global })
    await flushPromises()
    await wrapper.get('button[aria-label="Unlink business rule BR-001"]').trigger('click')
    const dialog = wrapper.getComponent(MarketplaceDialog)
    const confirm = dialog
      .findAll('button')
      .find((button) => button.text() === 'Unlink business rule')!
    await confirm.trigger('click')
    await confirm.trigger('click')
    dialog.vm.$emit('close')
    await flushPromises()
    expect(api.changeCheckBusinessRule).toHaveBeenCalledTimes(1)
    expect(confirm.attributes('disabled')).toBeDefined()
    expect(wrapper.findComponent(MarketplaceDialog).exists()).toBe(true)
    finish({ ...page, items: [], total: 0 })
    await flushPromises()
    expect(wrapper.findComponent(MarketplaceDialog).exists()).toBe(false)
    wrapper.unmount()
  })

  it('requires a fresh review after an unlink version conflict', async () => {
    // A successor version cannot be unlinked using an older confirmation.
    vi.mocked(api.changeCheckBusinessRule).mockRejectedValueOnce(new ApiError('Stale', 409))
    const wrapper = mount(CheckBusinessRuleCard, { props: { checkId: 7 }, global })
    await flushPromises()
    await wrapper.get('button[aria-label="Unlink business rule BR-001"]').trigger('click')
    const dialog = wrapper.getComponent(MarketplaceDialog)
    const confirm = dialog
      .findAll('button')
      .find((button) => button.text() === 'Unlink business rule')!
    await confirm.trigger('click')
    await flushPromises()
    expect(confirm.attributes('disabled')).toBeDefined()
    expect(dialog.get('[role=alert]').text()).toContain('Reload linked rules')
    await dialog
      .findAll('button')
      .find((button) => button.text() === 'Reload linked rules')!
      .trigger('click')
    await flushPromises()
    expect(api.getCheckBusinessRules).toHaveBeenCalledTimes(2)
    expect(api.changeCheckBusinessRule).toHaveBeenCalledTimes(1)
    expect(wrapper.findAll('.rule-evidence__row')).toHaveLength(1)
    wrapper.unmount()
  })

  it('does not apply an old unlink response after switching checks', async () => {
    // The reviewed check may finish saving, but its response must not replace another check's links.
    let finish!: (value: api.CheckBusinessRulePage) => void
    vi.mocked(api.changeCheckBusinessRule).mockImplementationOnce(
      () =>
        new Promise((resolve) => {
          finish = resolve
        }),
    )
    const wrapper = mount(CheckBusinessRuleCard, { props: { checkId: 7 }, global })
    await flushPromises()
    await wrapper.get('button[aria-label="Unlink business rule BR-001"]').trigger('click')
    await wrapper
      .getComponent(MarketplaceDialog)
      .findAll('button')
      .find((button) => button.text() === 'Unlink business rule')!
      .trigger('click')
    await wrapper.setProps({ checkId: 8 })
    await flushPromises()
    finish({ ...page, items: [], total: 0 })
    await flushPromises()
    expect(wrapper.findAll('.rule-evidence__row')).toHaveLength(1)
    expect(wrapper.text()).not.toContain('Business rule unlinked.')
    wrapper.unmount()
  })
  it('shows current requirement context and refreshes it after an atomic replacement', async () => {
    // Saving must replace the displayed immutable version, not leave a stale source link behind.
    const wrapper = mount(CheckBusinessRuleCard, { props: { checkId: 7 }, global })
    await flushPromises()
    expect(wrapper.text()).toContain('BR-001')
    expect(wrapper.text()).toContain('v3')
    await wrapper.get('button[aria-label="Change linked rule BR-001"]').trigger('click')
    await flushPromises()
    await wrapper.get('input[type=radio]').setValue()
    const dialog = wrapper.getComponent(CheckBusinessRuleDialog)
    await dialog
      .findAll('button')
      .find((button) => button.text() === 'Save change')!
      .trigger('click')
    await flushPromises()
    expect(api.changeCheckBusinessRule).toHaveBeenCalledWith(7, {
      source_rule_id: 11,
      target_rule_id: 12,
    })
    expect(wrapper.text()).toContain('BR-014')
    expect(wrapper.text()).not.toContain('BR-001')
    expect(wrapper.text()).toContain('Linked business rule changed.')
    wrapper.unmount()
  })

  it('does not request protected Rule metadata for anonymous visitors', async () => {
    // Public quality inspection keeps the existing authenticated Business Rule boundary.
    setAnonymousVisitor(true)
    const wrapper = mount(CheckBusinessRuleCard, { props: { checkId: 7 }, global })
    await flushPromises()
    expect(api.getCheckBusinessRules).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Sign in to view linked business rules.')
    wrapper.unmount()
  })

  it('shows links to readers without offering management actions', async () => {
    // Server-projected Domain authority controls the available actions independently of readability.
    vi.mocked(api.getCheckBusinessRules).mockResolvedValue({
      ...page,
      can_link: false,
      items: [{ ...rule, can_manage: false }],
    })
    const wrapper = mount(CheckBusinessRuleCard, { props: { checkId: 7 }, global })
    await flushPromises()
    expect(wrapper.text()).toContain(rule.name)
    expect(wrapper.findAll('button')).toHaveLength(0)
    wrapper.unmount()
  })

  it('does not mutate links when a pending selection is cancelled', async () => {
    // Choosing a radio card is a local draft until the person explicitly saves.
    const wrapper = mount(CheckBusinessRuleDialog, { props: { checkId: 7, source: null }, global })
    await flushPromises()
    await wrapper.get('input[type=radio]').setValue()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Cancel')!
      .trigger('click')
    expect(api.changeCheckBusinessRule).not.toHaveBeenCalled()
    expect(wrapper.emitted('close')).toHaveLength(1)
    wrapper.unmount()
  })

  it('requires a fresh reviewed selection after a version conflict', async () => {
    // A stale reviewed Rule cannot silently advance to a newer version during retry.
    vi.mocked(api.changeCheckBusinessRule).mockRejectedValue(new ApiError('stale', 409))
    const wrapper = mount(CheckBusinessRuleDialog, { props: { checkId: 7, source: rule }, global })
    await flushPromises()
    await wrapper.get('input[type=radio]').setValue()
    const save = wrapper.findAll('button').find((button) => button.text() === 'Save change')!
    await save.trigger('click')
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('Reload linked rules')
    expect(save.attributes('disabled')).toBeDefined()
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Reload linked rules')!
      .trigger('click')
    expect(wrapper.emitted('refresh')).toHaveLength(1)
    expect(wrapper.emitted('close')).toHaveLength(1)
    wrapper.unmount()
  })
})
