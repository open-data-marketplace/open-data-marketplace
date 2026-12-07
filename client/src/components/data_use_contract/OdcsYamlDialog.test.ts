import { enableAutoUnmount, flushPromises, mount } from '@vue/test-utils'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import OdcsYamlDialog from './OdcsYamlDialog.vue'
import { odcsYaml } from '../../services/odcsPresentation'
import { snapshot } from '../../test/fixtures/ducRevision'
enableAutoUnmount(afterEach)
beforeEach(() => {
  vi.stubGlobal('matchMedia', () => ({ matches: false }))
  // JSDOM supplies dialog elements without the browser's modal methods; browser tests cover native focus containment.
  vi.spyOn(HTMLDialogElement.prototype, 'showModal').mockImplementation(function (
    this: HTMLDialogElement,
  ) {
    this.setAttribute('open', '')
  })
  vi.spyOn(HTMLDialogElement.prototype, 'close').mockImplementation(function (
    this: HTMLDialogElement,
  ) {
    this.removeAttribute('open')
  })
})
afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})
describe('immutable ODCS YAML viewer', () => {
  it('copies the exact displayed serialization and switches revisions without retaining a stale export', async () => {
    // Each revision selection fetches its own persisted document and disables export until that fetch completes.
    const first = snapshot()
    const second = {
      ...snapshot(),
      id: 2,
      revision_number: 2,
      odcs_document: { apiVersion: 'v3.2.0', name: 'Second immutable snapshot' },
    }
    first.odcs_yaml = '# Original stored formatting\n' + first.odcs_yaml
    second.odcs_yaml = odcsYaml(second.odcs_document)
    let finish: (value: Response) => void = () => {}
    vi.stubGlobal(
      'fetch',
      vi.fn(async (url: string) =>
        url.includes('/revisions/2?')
          ? new Promise<Response>((resolve) => {
              finish = resolve
            })
          : Response.json(first),
      ),
    )
    const clipboard = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: clipboard },
      configurable: true,
    })
    const wrapper = mount(OdcsYamlDialog, {
      attachTo: document.body,
      props: { open: true, contractId: 42, revisionId: 1, revisions: [first, second] },
    })
    await flushPromises()
    const modal = document.querySelector('dialog')!
    expect(modal.textContent).toContain('apiVersion: "v3.2.0"')
    Array.from(modal.querySelectorAll('button'))
      .find((button) => button.textContent?.includes('Copy YAML'))!
      .click()
    await flushPromises()
    expect(clipboard).toHaveBeenCalledWith(first.odcs_yaml)
    const select = modal.querySelector('select')!
    select.value = '2'
    select.dispatchEvent(new Event('change'))
    await flushPromises()
    expect(modal.querySelector('pre')).toBeNull()
    expect(
      Array.from(modal.querySelectorAll('button')).find((button) =>
        button.textContent?.includes('Copy YAML'),
      )!.disabled,
    ).toBe(true)
    finish(Response.json(second))
    await flushPromises()
    expect(modal.textContent).toContain('Second immutable snapshot')
    expect(modal.textContent).not.toContain('email_address')
    await wrapper.setProps({ open: false })
  })
})

it('does not fabricate YAML when a historical stored artifact is unavailable', async () => {
  // Missing evidence stays explicit; exports cannot silently serialize a replacement declaration.
  const missing = { ...snapshot(), odcs_yaml: undefined }
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => Response.json(missing)),
  )
  const wrapper = mount(OdcsYamlDialog, {
    attachTo: document.body,
    props: { open: true, contractId: 42, revisionId: 1, revisions: [missing] },
  })
  await flushPromises()
  const dialog = document.querySelector('dialog')!
  expect(dialog.textContent).toContain('Stored ODCS YAML is unavailable')
  expect(dialog.querySelector('pre')).toBeNull()
  const copy = Array.from(dialog.querySelectorAll('button')).find((button) =>
    button.textContent?.includes('Copy YAML'),
  )!
  expect(copy.disabled).toBe(true)
  await wrapper.setProps({ open: false })
})
