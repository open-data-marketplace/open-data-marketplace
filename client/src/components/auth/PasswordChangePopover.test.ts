import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { ApiError, type User } from '../../services/auth'
import PasswordChangePopover from './PasswordChangePopover.vue'

const { updateUser } = vi.hoisted(() => ({ updateUser: vi.fn() }))
vi.mock('../../services/auth', async (original) => ({
  ...(await original<typeof import('../../services/auth')>()),
  updateUser,
}))

const user: User = {
  id: 7,
  username: 'emma.vandijk',
  firstname: 'Emma',
  lastname: 'van Dijk',
  email: 'emma@example.test',
  role: 'guest',
  is_disabled: false,
  roles_and_responsibilities: [],
}
let wrapper: VueWrapper<InstanceType<typeof PasswordChangePopover>>
let anchor: HTMLButtonElement

beforeEach(() => {
  // Every scenario starts with its own account trigger and no retained credential drafts.
  updateUser.mockReset().mockResolvedValue(user)
  anchor = document.createElement('button')
  anchor.textContent = 'Account'
  document.body.append(anchor)
  wrapper = mount(PasswordChangePopover, {
    props: { user, anchorName: '--test-password' },
    attachTo: document.body,
  })
})
afterEach(() => {
  // A departed account must leave neither DOM nodes nor document listeners behind.
  wrapper.unmount()
  anchor.remove()
})

async function fillCredentials(confirmation = 'Replacement-Password9!') {
  // Use distinct current and replacement secrets to catch swapped API fields.
  await wrapper.vm.open(anchor)
  await wrapper.get('[name="current_password"]').setValue('Current-Password9!')
  await wrapper.get('[name="password"]').setValue('Replacement-Password9!')
  await wrapper.get('[name="password_confirmation"]').setValue(confirmation)
}

describe('PasswordChangePopover', () => {
  it('requires exact confirmation before making a credential write', async () => {
    // Similar replacements are not confirmation; the caller must enter the exact same value.
    await fillCredentials('Replacement-Password9?')
    await wrapper.get('form').trigger('submit')
    expect(updateUser).not.toHaveBeenCalled()
    expect(wrapper.get('[role="alert"]').text()).toContain('must match exactly')
    expect(document.activeElement).toBe(wrapper.get('[name="password_confirmation"]').element)
    await wrapper.get('[name="password_confirmation"]').setValue('Replacement-Password9!')
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Passwords match.')
  })

  it('changes the authenticated account with current proof and clears all secrets on success', async () => {
    // Password changes must not submit platform roles, suspension or responsibility changes.
    await fillCredentials()
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(updateUser).toHaveBeenCalledExactlyOnceWith(7, {
      username: 'emma.vandijk',
      email: 'emma@example.test',
      password: 'Replacement-Password9!',
      current_password: 'Current-Password9!',
    })
    expect(wrapper.emitted('updated')).toEqual([[user]])
    expect(wrapper.get('[role="status"]').text()).toContain('password has been updated')
    expect(wrapper.find('[name="password"]').exists()).toBe(false)
    expect(document.activeElement).toBe(wrapper.get('[data-password-done]').element)
    await wrapper.get('[data-password-done]').trigger('click')
    expect(document.activeElement).toBe(anchor)
    await wrapper.vm.open(anchor)
    expect((wrapper.get('[name="current_password"]').element as HTMLInputElement).value).toBe('')
    expect((wrapper.get('[name="password"]').element as HTMLInputElement).value).toBe('')
    expect((wrapper.get('[name="password_confirmation"]').element as HTMLInputElement).value).toBe(
      '',
    )
  })

  it.each([403, 422, 503])(
    'retains a failed attempt and allows a corrected retry after HTTP %s',
    async (status) => {
      // Current-password errors and backend policy/outage errors have usable focus and retry paths.
      updateUser.mockRejectedValueOnce(
        new ApiError('Password update rejected. Please retry.', status),
      )
      await fillCredentials()
      wrapper.get<HTMLButtonElement>('[type="submit"]').element.focus()
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(wrapper.get('[role="alert"]').text()).toContain('Password update rejected')
      expect(document.activeElement).toBe(
        wrapper.get(status === 403 ? '[name="current_password"]' : '[role="alert"]').element,
      )
      expect(wrapper.emitted('updated')).toBeUndefined()
      await wrapper.get('[name="current_password"]').setValue('Corrected-Password9!')
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(wrapper.emitted('updated')).toEqual([[user]])
    },
  )

  it('keeps visibility controls independent and forgets revealed drafts on Escape', async () => {
    // Revealing the replacement never reveals the current credential or its confirmation.
    await fillCredentials()
    await wrapper.get('[aria-label="Show new password"]').trigger('click')
    expect(wrapper.get('[name="password"]').attributes('type')).toBe('text')
    expect(wrapper.get('[name="current_password"]').attributes('type')).toBe('password')
    expect(wrapper.get('[name="password_confirmation"]').attributes('type')).toBe('password')
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    await flushPromises()
    expect(wrapper.get('[role="dialog"]').attributes('hidden')).toBeDefined()
    expect(document.activeElement).toBe(anchor)
    await wrapper.vm.open(anchor)
    expect(wrapper.get('[name="password"]').attributes('type')).toBe('password')
    expect((wrapper.get('[name="password"]').element as HTMLInputElement).value).toBe('')
  })

  it('provides manual light-dismiss when native popovers are unavailable', async () => {
    // The dependency-free fallback must still dismiss and clear sensitive fields on outside clicks.
    await fillCredentials()
    document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
    await flushPromises()
    expect(wrapper.get('[role="dialog"]').attributes('hidden')).toBeDefined()
    await wrapper.vm.open(anchor)
    expect((wrapper.get('[name="current_password"]').element as HTMLInputElement).value).toBe('')
  })

  it('blocks duplicate submissions while waiting for the server', async () => {
    // One in-flight credential replacement owns its controls until the server answers.
    let resolve!: (value: User) => void
    updateUser.mockReturnValueOnce(
      new Promise<User>((done) => {
        resolve = done
      }),
    )
    await fillCredentials()
    await wrapper.get('form').trigger('submit')
    await wrapper.get('form').trigger('submit')
    expect(updateUser).toHaveBeenCalledTimes(1)
    expect(
      wrapper
        .findAll('input:not([type="hidden"])')
        .every((input) => (input.element as HTMLInputElement).disabled),
    ).toBe(true)
    expect(wrapper.get('form').attributes('aria-busy')).toBe('true')
    resolve(user)
    await flushPromises()
    expect(wrapper.get('[role="status"]').text()).toContain('updated')
  })

  it('does not publish an old response after the account component leaves', async () => {
    // Signing out or changing accounts cannot carry a previous account's request into the next session.
    let resolve!: (value: User) => void
    updateUser.mockReturnValueOnce(
      new Promise<User>((done) => {
        resolve = done
      }),
    )
    await fillCredentials()
    await wrapper.get('form').trigger('submit')
    wrapper.unmount()
    resolve(user)
    await flushPromises()
    expect(wrapper.emitted('updated')).toBeUndefined()
  })
})
