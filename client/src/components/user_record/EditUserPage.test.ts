import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { Domain } from '../../services/domains'
import type { User } from '../../services/auth'
import type { UserUpdate } from '../../services/generated/user_update'
import EditUserPage from './EditUserPage.vue'
import { chooseSelectOption } from '../../testUtils'

const { listDomains, updateUser, getAuthProviders } = vi.hoisted(() => ({
  listDomains: vi.fn(),
  updateUser: vi.fn(),
  getAuthProviders: vi.fn(),
}))

vi.mock('../../services/domains', () => ({ listDomains }))
vi.mock('../../services/auth', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../services/auth')>()
  return { ...actual, updateUser, getAuthProviders }
})

const user: User = {
  id: 1,
  username: 'alex.owner',
  firstname: 'Alex',
  lastname: 'Owner',
  email: 'alex@example.test',
  role: 'guest',
  is_disabled: false,
  roles_and_responsibilities: [],
}

const domains: Domain[] = [
  { id: 6, name: 'Customer', description: 'Customer data', functional_owner_id: 2, icon: null },
  { id: 7, name: 'Finance', description: 'Finance data', functional_owner_id: 3, icon: null },
]

function responsibility(
  domain: Domain,
  role: 'steward' | 'lead_data_steward' | 'data_domain_owner',
  id: number,
) {
  const roleLabels = {
    steward: 'Steward',
    lead_data_steward: 'Lead Data Steward',
    data_domain_owner: 'Data Domain Owner',
  }
  const descriptions = {
    steward: 'Responsible for data stewardship within the domain.',
    lead_data_steward: 'Coordinates data stewardship activities across the domain.',
    data_domain_owner: 'Accountable for governance, quality and value in the domain.',
  }
  return {
    id,
    role,
    role_label: roleLabels[role],
    description: descriptions[role],
    domain: { id: domain.id, name: domain.name },
  }
}

function mountPage(userData: User = user, canEditRole = true) {
  return mount(EditUserPage, { props: { user: userData, canEditRole } })
}

const originalShowModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const originalClose = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')

beforeEach(() => {
  vi.clearAllMocks()
  getAuthProviders.mockResolvedValue({ local: true, microsoft: false, google: false })
  listDomains.mockResolvedValue(domains)
  updateUser.mockImplementation(async (_id: number, data: UserUpdate) => ({
    ...user,
    ...data,
    is_disabled: false,
    roles_and_responsibilities:
      data.roles_and_responsibilities?.map((assignment, index) =>
        responsibility(
          domains.find((domain) => domain.id === assignment.domain_id)!,
          assignment.role,
          index + 1,
        ),
      ) ?? [],
  }))
  vi.stubGlobal(
    'ResizeObserver',
    class ResizeObserver {
      observe() {}
      disconnect() {}
    },
  )
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value(this: HTMLDialogElement) {
      this.removeAttribute('open')
    },
  })
})

afterEach(() => {
  if (originalShowModal)
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', originalShowModal)
  else Reflect.deleteProperty(HTMLDialogElement.prototype, 'showModal')
  if (originalClose) Object.defineProperty(HTMLDialogElement.prototype, 'close', originalClose)
  else Reflect.deleteProperty(HTMLDialogElement.prototype, 'close')
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('EditUserPage domain responsibilities', () => {
  it.each(['oidc', 'unavailable'])(
    'hides local password controls when policy is %s',
    async (policy) => {
      // Profile and role administration must remain usable without offering a local credential bypass.
      if (policy === 'oidc') getAuthProviders.mockResolvedValue({ local: false, microsoft: true })
      else getAuthProviders.mockRejectedValue(new Error('Unavailable'))
      const wrapper = mountPage()
      expect(wrapper.find('#edit-password').exists()).toBe(false)
      await flushPromises()
      expect(wrapper.find('#edit-password').exists()).toBe(false)
      expect(wrapper.find('#edit-current-password').exists()).toBe(false)
      await wrapper.get('#edit-firstname').setValue('Updated')
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(updateUser).toHaveBeenCalledOnce()
      expect(updateUser.mock.calls[0][1]).toMatchObject({ firstname: 'Updated', role: 'guest' })
      expect(updateUser.mock.calls[0][1]).not.toHaveProperty('password')
      expect(updateUser.mock.calls[0][1]).not.toHaveProperty('current_password')
      wrapper.unmount()
    },
  )

  it('requires the callers password before submitting a replacement', async () => {
    // Normal users must prove their existing credential before replacing it.
    const wrapper = mountPage(user, false)
    await flushPromises()
    expect(wrapper.find('#edit-current-password').exists()).toBe(false)
    await wrapper.get('#edit-password').setValue('Replacement-Password9!')
    await wrapper.get('#edit-confirmation').setValue('Replacement-Password9!')
    await wrapper.get('form').trigger('submit')
    expect(updateUser).not.toHaveBeenCalled()
    expect(wrapper.text()).toContain('Enter your current password')
    expect(wrapper.get('#edit-current-password').attributes('autocomplete')).toBe(
      'current-password',
    )
    await wrapper.get('#edit-current-password').setValue('Caller-Password9!')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(updateUser).toHaveBeenLastCalledWith(
      user.id,
      expect.objectContaining({
        password: 'Replacement-Password9!',
        current_password: 'Caller-Password9!',
      }),
    )
    expect(wrapper.find('#edit-current-password').exists()).toBe(false)
    expect((wrapper.get('#edit-password').element as HTMLInputElement).value).toBe('')
    wrapper.unmount()
  })

  it('omits credential proof for an ordinary profile save', async () => {
    // Clearing a proposed password must not send a previously entered secret to the API.
    const wrapper = mountPage(user, false)
    await flushPromises()
    await wrapper.get('#edit-password').setValue('Replacement-Password9!')
    await wrapper.get('#edit-current-password').setValue('Caller-Password9!')
    await wrapper.get('#edit-password').setValue('')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(updateUser.mock.calls[0][1]).not.toHaveProperty('current_password')
    expect(updateUser.mock.calls[0][1]).not.toHaveProperty('password')
    wrapper.unmount()
  })

  it('keeps credential rejection visible and permits a corrected retry', async () => {
    // Server errors leave the editor open so the caller can correct their proof.
    updateUser.mockRejectedValueOnce(
      new Error('Your current password is required and must be correct'),
    )
    const wrapper = mountPage(user, false)
    await flushPromises()
    await wrapper.get('#edit-password').setValue('Replacement-Password9!')
    await wrapper.get('#edit-confirmation').setValue('Replacement-Password9!')
    await wrapper.get('#edit-current-password').setValue('Wrong-Password9!')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Your current password is required and must be correct')
    expect(wrapper.emitted('saved')).toBeUndefined()
    await wrapper.get('#edit-current-password').setValue('Caller-Password9!')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.emitted('saved')).toHaveLength(1)
    wrapper.unmount()
  })

  it('lets administrators reset a local password using matching new values only', async () => {
    // Account recovery requires matching replacement values without either existing password.
    const wrapper = mountPage()
    await flushPromises()
    await wrapper.get('#edit-password').setValue('Replacement-Password9!')
    await wrapper.get('#edit-confirmation').setValue('Different-Password9!')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('Passwords do not match.')
    expect(updateUser).not.toHaveBeenCalled()
    expect(wrapper.find('#edit-current-password').exists()).toBe(false)
    await wrapper.get('#edit-confirmation').setValue('Replacement-Password9!')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(updateUser.mock.calls[0][1]).toHaveProperty('password', 'Replacement-Password9!')
    expect(updateUser.mock.calls[0][1]).not.toHaveProperty('current_password')
    expect(wrapper.emitted('saved')).toHaveLength(1)
    wrapper.unmount()
  })

  it('lets administrators suspend and re-enable an account in settings', async () => {
    // Status changes travel with the profile save so ownership assignments remain intact.
    const wrapper = mountPage()
    await flushPromises()
    await chooseSelectOption(wrapper, 'edit-account-status', 'Disabled')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(updateUser).toHaveBeenLastCalledWith(
      user.id,
      expect.objectContaining({ is_disabled: true }),
    )
    await chooseSelectOption(wrapper, 'edit-account-status', 'Active')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(updateUser).toHaveBeenLastCalledWith(
      user.id,
      expect.objectContaining({ is_disabled: false }),
    )
    wrapper.unmount()
  })

  it('does not submit account status from a non-administrator profile editor', async () => {
    // Self-service profile editing cannot request suspension or restoration.
    const wrapper = mount(EditUserPage, { props: { user, canEditRole: false } })
    await flushPromises()
    expect((wrapper.get('#edit-account-status').element as HTMLButtonElement).disabled).toBe(true)
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(updateUser.mock.calls[0][1]).not.toHaveProperty('is_disabled')
    wrapper.unmount()
  })

  it('prevents an administrator from disabling their own account in the editor', async () => {
    const wrapper = mount(EditUserPage, {
      props: { user, canEditRole: true, canDisableAccount: false },
    })
    await flushPromises()

    expect((wrapper.get('#edit-account-status').element as HTMLButtonElement).disabled).toBe(true)
    expect(wrapper.text()).toContain('You cannot disable your own account')
    wrapper.unmount()
  })

  it('shows supported user summary fields without inventing audit dates', async () => {
    // Keep the summary focused on editable identity details rather than repeating activity data.
    const wrapper = mountPage()
    try {
      await flushPromises()
      const summary = wrapper.get('.user-information-card')
      expect(summary.text()).toContain('Alex Owner')
      expect(summary.text()).toContain('alex@example.test')
      expect(summary.text()).toContain('Guest')
      expect(summary.text()).not.toContain('Added on')
      expect(summary.text()).not.toContain('Last active')
      expect(summary.text()).not.toContain('12 Jan 2024')
      expect(summary.text()).not.toContain('2 Oct 2024')
    } finally {
      wrapper.unmount()
    }
  })

  it('keeps platform access separate and shows every assignment domain name', async () => {
    const assignedUser = {
      ...user,
      is_disabled: false,
      roles_and_responsibilities: [
        responsibility(domains[0], 'steward', 10),
        responsibility(domains[1], 'lead_data_steward', 11),
      ],
    }
    const wrapper = mountPage(assignedUser)
    await flushPromises()

    const roleSelect = wrapper.findComponent({ name: 'AppSelect' })
    expect(roleSelect.props('options')).toEqual([
      { value: 'guest', label: 'Guest' },
      { value: 'admin', label: 'Administrator' },
    ])
    expect(wrapper.get('.responsibilities-table').text()).toContain('Customer')
    expect(wrapper.get('.responsibilities-table').text()).toContain('Finance')
    expect(wrapper.get('.responsibilities-table').text()).toContain('Steward')
    expect(wrapper.get('.responsibilities-table').text()).toContain('Lead Data Steward')
    // Every governed assignment displays the shared Domain glyph rather than an unresolved custom tag.
    expect(wrapper.findAll('.domain-icon [data-entity-type="data_domain"] svg')).toHaveLength(2)
    wrapper.unmount()
  })

  it('opens an accessible dialog and prevents duplicate assignments', async () => {
    const assignedUser = {
      ...user,
      is_disabled: false,
      roles_and_responsibilities: [responsibility(domains[0], 'steward', 10)],
    }
    const wrapper = mountPage(assignedUser)
    await flushPromises()
    await wrapper.get('.responsibility-add-button').trigger('click')
    await flushPromises()

    const dialog = wrapper.get('dialog')
    expect(dialog.attributes('aria-modal')).toBe('true')
    expect(dialog.attributes('aria-labelledby')).toBe('add-role-title')
    expect(dialog.text()).toContain('Alex Owner')
    expect(dialog.text()).toContain('alex@example.test')
    await chooseRoleAndDomain(wrapper, 'Steward', 'Customer')
    expect(dialog.text()).toContain('already assigned')
    expect((wrapper.get('dialog .save-button').element as HTMLButtonElement).disabled).toBe(true)
    await wrapper.get('dialog .cancel').trigger('click')
    expect(dialog.element.open).toBe(false)
    wrapper.unmount()
  })

  it('stages role additions and removals with unsaved user fields for one save', async () => {
    const assignedUser = {
      ...user,
      is_disabled: false,
      roles_and_responsibilities: [
        responsibility(domains[0], 'steward', 10),
        responsibility(domains[1], 'lead_data_steward', 11),
      ],
    }
    const wrapper = mountPage(assignedUser)
    await flushPromises()
    await wrapper.get('#edit-firstname').setValue('Alexandra')
    await wrapper.get('[aria-label="Remove Steward responsibility for Customer"]').trigger('click')
    expect(wrapper.get('.responsibilities-table').text()).not.toContain('Customer')

    await wrapper.get('.responsibility-add-button').trigger('click')
    await chooseRoleAndDomain(wrapper, 'Steward', 'Customer')
    await wrapper.get('dialog .save-button').trigger('click')
    await flushPromises()
    expect(wrapper.get('.responsibilities-table').text()).toContain('Customer')
    expect(wrapper.get('.responsibility-status').text()).toContain('Save changes to apply it')

    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(updateUser).toHaveBeenCalledWith(
      1,
      expect.objectContaining({
        firstname: 'Alexandra',
        is_disabled: false,
        roles_and_responsibilities: [
          { domain_id: 7, role: 'lead_data_steward' },
          { domain_id: 6, role: 'steward' },
        ],
      }),
    )
    wrapper.unmount()
  })

  it('keeps removal of the current functional owner responsibility disabled', async () => {
    const ownerDomain = { ...domains[0], functional_owner_id: user.id }
    listDomains.mockResolvedValue([ownerDomain, domains[1]])
    const assignedUser = {
      ...user,
      is_disabled: false,
      roles_and_responsibilities: [responsibility(ownerDomain, 'data_domain_owner', 10)],
    }
    const wrapper = mountPage(assignedUser)
    await flushPromises()

    expect(
      (
        wrapper.get('[aria-label="Remove Data Domain Owner responsibility for Customer"]')
          .element as HTMLButtonElement
      ).disabled,
    ).toBe(true)
    wrapper.unmount()
  })
})

async function chooseRoleAndDomain(
  wrapper: ReturnType<typeof mountPage>,
  role: string,
  domain: string,
) {
  await wrapper.get('#new-responsibility-role[role="combobox"]').trigger('click')
  await flushPromises()
  const dialog = wrapper.get('dialog').element
  const roleList =
    document.getElementById('new-responsibility-role-listbox') ??
    dialog.querySelector('#new-responsibility-role-listbox')
  const roleOption = [...(roleList?.querySelectorAll<HTMLElement>('[role="option"]') ?? [])].find(
    (option) => option.textContent?.includes(role),
  )
  if (!roleOption) throw new Error(`Missing role option ${role}`)
  roleOption.click()
  await flushPromises()
  await wrapper.get('#new-responsibility-domain[role="combobox"]').trigger('click')
  await flushPromises()
  const domainList =
    document.getElementById('new-responsibility-domain-listbox') ??
    dialog.querySelector('#new-responsibility-domain-listbox')
  const domainOption = [
    ...(domainList?.querySelectorAll<HTMLElement>('[role="option"]') ?? []),
  ].find((option) => option.textContent?.includes(domain))
  if (!domainOption) throw new Error(`Missing domain option ${domain}`)
  domainOption.click()
  await flushPromises()
}
