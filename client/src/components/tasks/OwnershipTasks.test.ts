import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import OwnershipTasks from './OwnershipTasks.vue'

// Exercise the real request boundary so acceptance cannot become a local-only UI decision.
const task = { id: 18, name: 'Customer Master', domain_name: 'Customer' }
const originalShowModal = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const originalClose = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
beforeEach(() => {
  // jsdom lacks modal dialogs; model only the open state the component relies on.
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
  vi.unstubAllGlobals()
  if (originalShowModal)
    Object.defineProperty(HTMLDialogElement.prototype, 'showModal', originalShowModal)
  else delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).showModal
  if (originalClose) Object.defineProperty(HTMLDialogElement.prototype, 'close', originalClose)
  else delete (HTMLDialogElement.prototype as Partial<HTMLDialogElement>).close
})

async function openDialog(wrapper: VueWrapper) {
  // The row action only asks for a motivation; it never saves on its own.
  await wrapper
    .get('button[aria-label="Acknowledge ownership of Customer Master"]')
    .trigger('click')
  return wrapper.get('dialog')
}

it('asks for a motivation and stores it when acknowledging ownership', async () => {
  let accepted = false
  const fetch = vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
    if (init?.method === 'POST') {
      accepted = true
      return Promise.resolve(Response.json({ ownership_acknowledged: true }))
    }
    return Promise.resolve(
      Response.json({ items: accepted ? [] : [task], total: accepted ? 0 : 1 }),
    )
  })
  vi.stubGlobal('fetch', fetch)
  const wrapper = mount(OwnershipTasks, { attachTo: document.body })
  await flushPromises()
  expect(wrapper.get('thead').text()).toContain('Action')
  const dialog = await openDialog(wrapper)
  expect(dialog.attributes('open')).toBeDefined()
  expect(dialog.text()).toContain('Customer Master')
  expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(0)
  const submit = dialog.get('button[type="submit"]')
  expect(submit.attributes('disabled')).toBeDefined()
  await dialog.get('textarea').setValue('   ')
  expect(submit.attributes('disabled')).toBeDefined()
  await dialog.get('textarea').setValue('  I maintain the customer pipelines.  ')
  await dialog.get('form').trigger('submit')
  await flushPromises()
  expect(fetch).toHaveBeenCalledWith(
    '/api/data-products/18/acknowledge-ownership',
    expect.objectContaining({
      method: 'POST',
      body: JSON.stringify({ motivation: 'I maintain the customer pipelines.' }),
    }),
  )
  expect(wrapper.find('dialog').exists()).toBe(false)
  expect(wrapper.text()).toContain('Ownership acknowledged.')
  expect(wrapper.text()).toContain(
    'There are no ownership acknowledgements waiting for your action.',
  )
  expect(wrapper.emitted('taskCompleted')).toHaveLength(1)
  wrapper.unmount()
})

it('keeps the request pending when the motivation dialog is cancelled', async () => {
  const fetch = vi.fn((_input: RequestInfo | URL, _init?: RequestInit) =>
    Promise.resolve(Response.json({ items: [task], total: 1 })),
  )
  vi.stubGlobal('fetch', fetch)
  const wrapper = mount(OwnershipTasks)
  await flushPromises()
  const dialog = await openDialog(wrapper)
  await dialog.get('textarea').setValue('Not yet')
  await dialog.get('button[type="button"]').trigger('click')
  expect(wrapper.find('dialog').exists()).toBe(false)
  expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(0)
  expect(wrapper.findAll('tbody tr')).toHaveLength(1)
  wrapper.unmount()
})

it('reports reassignment errors and refreshes the stale task', async () => {
  // Ownership may change while the proposed owner is looking at their queue.
  let attempted = false
  vi.stubGlobal(
    'fetch',
    vi.fn((_input: RequestInfo | URL, init?: RequestInit) => {
      if (init?.method === 'POST') {
        attempted = true
        return Promise.resolve(
          Response.json(
            { detail: 'Only the assigned owner can acknowledge ownership' },
            { status: 403 },
          ),
        )
      }
      return Promise.resolve(
        Response.json({ items: attempted ? [] : [task], total: attempted ? 0 : 1 }),
      )
    }),
  )
  const wrapper = mount(OwnershipTasks)
  await flushPromises()
  const dialog = await openDialog(wrapper)
  await dialog.get('textarea').setValue('I own it')
  await dialog.get('form').trigger('submit')
  await flushPromises()
  expect(wrapper.find('dialog').exists()).toBe(false)
  expect(wrapper.get('[role="alert"]').text()).toContain('Only the assigned owner')
  expect(wrapper.findAll('tbody tr')).toHaveLength(0)
  wrapper.unmount()
})

it('keeps the typed motivation when saving fails temporarily', async () => {
  // A temporary failure must not discard what the owner wrote.
  vi.stubGlobal(
    'fetch',
    vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
      Promise.resolve(
        init?.method === 'POST'
          ? Response.json({ detail: 'Service unavailable' }, { status: 503 })
          : Response.json({ items: [task], total: 1 }),
      ),
    ),
  )
  const wrapper = mount(OwnershipTasks)
  await flushPromises()
  const dialog = await openDialog(wrapper)
  await dialog.get('textarea').setValue('I own it')
  await dialog.get('form').trigger('submit')
  await flushPromises()
  expect(dialog.get('[role="alert"]').text()).toContain('Service unavailable')
  expect((dialog.get('textarea').element as HTMLTextAreaElement).value).toBe('I own it')
  wrapper.unmount()
})

it('prevents duplicate acknowledgment while saving', async () => {
  // One submission must represent one deliberate acknowledgment even on a slow connection.
  let resolve!: (response: Response) => void
  const fetch = vi.fn((_input: RequestInfo | URL, init?: RequestInit) =>
    init?.method === 'POST'
      ? new Promise<Response>((done) => {
          resolve = done
        })
      : Promise.resolve(Response.json({ items: [task], total: 1 })),
  )
  vi.stubGlobal('fetch', fetch)
  const wrapper = mount(OwnershipTasks)
  await flushPromises()
  const dialog = await openDialog(wrapper)
  await dialog.get('textarea').setValue('I own it')
  await dialog.get('form').trigger('submit')
  const submit = dialog.get('button[type="submit"]')
  expect(submit.attributes('disabled')).toBeDefined()
  expect(submit.text()).toBe('Acknowledging...')
  await dialog.get('form').trigger('submit')
  expect(fetch.mock.calls.filter(([, init]) => init?.method === 'POST')).toHaveLength(1)
  resolve(Response.json({ ownership_acknowledged: true }))
  await flushPromises()
  wrapper.unmount()
})

it('shows completed acknowledgements as read-only history', async () => {
  const fetch = vi.fn((_input: RequestInfo | URL) =>
    Promise.resolve(
      Response.json({
        items: [
          {
            task_id: 51,
            id: 18,
            name: 'Customer Master',
            domain_name: 'Customer',
            status: 'completed',
            assigned_at: '2026-10-01T10:00:00Z',
            completed_at: '2026-10-12T10:24:00Z',
          },
        ],
        total: 1,
      }),
    ),
  )
  vi.stubGlobal('fetch', fetch)
  const wrapper = mount(OwnershipTasks, { props: { status: 'completed' } })
  await flushPromises()
  expect(String(fetch.mock.calls[0]?.[0])).toContain('status=completed')
  expect(wrapper.get('thead').text()).toContain('Assigned on')
  expect(wrapper.get('thead').text()).toContain('Completed on')
  expect(wrapper.get('tbody').text()).toContain('Acknowledged')
  expect(wrapper.find('button[aria-label^="Acknowledge ownership"]').exists()).toBe(false)
  wrapper.unmount()
})
