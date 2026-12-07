import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest'
import { flushPromises, mount, type VueWrapper } from '@vue/test-utils'
import Wizard from './GlossaryExcelImportWizard.vue'
import * as excel from '../../services/glossaryExcel'
import type { ImportSnapshot, ImportView } from '../../services/glossaryExcel'
import { getUserIdentities } from '../../services/auth'

vi.mock('../../services/glossaryExcel', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../../services/glossaryExcel')>()),
  getExcelImportOptions: vi.fn(),
  stageGlossaryExcel: vi.fn(),
  getExcelImport: vi.fn(),
  patchExcelRow: vi.fn(),
  commitExcelImport: vi.fn(),
  downloadGlossaryExcel: vi.fn(),
}))
vi.mock('../../services/auth', () => ({ getUserIdentities: vi.fn() }))
const originalShow = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'showModal')
const originalClose = Object.getOwnPropertyDescriptor(HTMLDialogElement.prototype, 'close')
const wrappers: VueWrapper[] = []
const receipt = {
  import_id: 'session',
  audit_reference: 'audit_record:12',
  created: 1,
  updated: 1,
  unchanged: 0,
  created_ids: [50],
  updated_ids: [30],
  unchanged_ids: [],
}
function proposal(invalid = false): ImportView {
  // Fixtures use the actual generated response contract, including before/after values supplied by the backend.
  return {
    id: 'session',
    glossary_id: 20,
    uploaded_by: 1,
    filename: 'customers.xlsx',
    status: invalid ? 'invalid' : 'ready',
    uploaded_at: '2026-10-24T10:00:00Z',
    expires_at: '2026-10-25T10:00:00Z',
    committed_at: null,
    row_version: 1,
    offset: 0,
    limit: 100,
    summary: {
      total: 2,
      new: 1,
      updated: invalid ? 0 : 1,
      unchanged: 0,
      invalid: invalid ? 1 : 0,
      conflict: 0,
    },
    rows: [
      {
        id: 1,
        row_number: 2,
        outcome: invalid ? 'invalid' : 'updated',
        term_id: 30,
        owner_id: 1,
        original: { name: 'Customer', definition: 'Old meaning' },
        values: {
          name: 'Customer',
          definition: 'A party receiving services.',
          status: 'published',
          owner_email: invalid ? 'unknown@example.test' : 'jane@example.test',
        },
        changes: [
          { field: 'definition', before: 'Old meaning', after: 'A party receiving services.' },
          { field: 'status', before: 'draft', after: 'published' },
          { field: 'owner_email', before: 'old@example.test', after: 'jane@example.test' },
        ],
        issues: invalid
          ? [
              {
                code: 'unknown_owner',
                field: 'owner_email',
                message: 'Owner Email must resolve to exactly one existing Marketplace user.',
                severity: 'error',
              },
            ]
          : [],
      },
      {
        id: 2,
        row_number: 3,
        outcome: 'new',
        term_id: null,
        owner_id: 1,
        original: {},
        values: {
          name: 'Consent',
          definition: 'An agreed permission',
          owner_email: 'jane@example.test',
        },
        changes: [],
        issues: [],
      },
    ],
  }
}
function snapshot(session = proposal()): ImportSnapshot {
  // Session versions, rather than Term IDs, protect writes to staged data.
  return { session, etag: `"${session.row_version}"` }
}
function button(wrapper: VueWrapper, label: string) {
  // Resolve controls by their visible names, independently of implementation layout classes.
  const result = wrapper.findAll('button').find((item) => item.text() === label)
  if (!result) throw new Error(`Missing ${label}`)
  return result
}
async function open() {
  // Native dialog behavior is stubbed only in jsdom; Playwright exercises actual focus trapping.
  const wrapper = mount(Wizard, {
    attachTo: document.body,
    props: { glossaryId: 20, glossaryName: 'Customer & Party' },
  })
  wrappers.push(wrapper)
  await flushPromises()
  return wrapper
}
async function upload(wrapper: VueWrapper) {
  // File input follows the same event path as a user's chooser.
  const input = wrapper.get('input[type="file"]')
  Object.defineProperty(input.element, 'files', {
    value: [new File(['workbook'], 'customers.xlsx')],
    configurable: true,
  })
  await input.trigger('change')
  await button(wrapper, 'Continue').trigger('click')
  await flushPromises()
}
beforeAll(() => {
  // jsdom does not supply the browser's top-layer dialog implementation.
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', {
    configurable: true,
    value() {
      this.setAttribute('open', '')
    },
  })
  Object.defineProperty(HTMLDialogElement.prototype, 'close', {
    configurable: true,
    value() {
      this.removeAttribute('open')
    },
  })
})
afterAll(() => {
  // Restore native descriptors so neighboring dialog tests retain their own setup.
  for (const [key, descriptor] of [
    ['showModal', originalShow],
    ['close', originalClose],
  ] as const) {
    if (descriptor) Object.defineProperty(HTMLDialogElement.prototype, key, descriptor)
    else Reflect.deleteProperty(HTMLDialogElement.prototype, key)
  }
})
beforeEach(() => {
  // Each scenario starts with a fresh, independently authorized upload session.
  vi.resetAllMocks()
  vi.mocked(excel.getExcelImportOptions).mockResolvedValue({
    max_upload_bytes: 2 * 1024 * 1024,
    max_rows: 5000,
    session_hours: 24,
  })
  vi.mocked(excel.stageGlossaryExcel).mockResolvedValue(snapshot())
  vi.mocked(excel.getExcelImport).mockResolvedValue(snapshot())
  vi.mocked(excel.patchExcelRow).mockResolvedValue(snapshot({ ...proposal(), row_version: 2 }))
  vi.mocked(excel.commitExcelImport).mockResolvedValue(receipt)
  vi.mocked(getUserIdentities).mockResolvedValue([
    {
      id: 1,
      username: 'jane',
      firstname: 'Jane',
      lastname: 'Smith',
    },
  ])
})
afterEach(() => {
  wrappers.splice(0).forEach((wrapper) => wrapper.unmount())
})

describe('Glossary Excel review workflow', () => {
  it('shows actual limits, downloads a template and rejects unsupported files', async () => {
    const wrapper = await open()
    expect(wrapper.text()).toContain('Maximum 2 MiB')
    await button(wrapper, 'Download Excel template').trigger('click')
    expect(excel.downloadGlossaryExcel).toHaveBeenCalledWith(20, 'template', undefined)
    const input = wrapper.get('input[type="file"]')
    Object.defineProperty(input.element, 'files', { value: [new File(['bad'], 'macro.xlsm')] })
    await input.trigger('change')
    expect(wrapper.get('[role="alert"]').text()).toContain('.xlsx')
    expect(button(wrapper, 'Continue').attributes('disabled')).toBeDefined()
    expect(excel.stageGlossaryExcel).not.toHaveBeenCalled()
  })

  it('stages the whole workbook without committing and shows accurate before/after review', async () => {
    const wrapper = await open()
    await upload(wrapper)
    expect(wrapper.text()).toContain('Validate business terms')
    expect(excel.commitExcelImport).not.toHaveBeenCalled()
    await button(wrapper, 'Review changes').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Old meaning')
    expect(wrapper.text()).toContain('A party receiving services.')
    expect(wrapper.text()).toContain('Publication requested')
    expect(wrapper.text()).toContain('old@example.test')
    expect(wrapper.text()).toContain('Jane Smith')
    expect(wrapper.findAll('[aria-current="step"]')[0].text()).toContain('Review')
  })

  it('blocks errors, exposes field issues and saves staged email corrections with the ETag', async () => {
    vi.mocked(excel.stageGlossaryExcel).mockResolvedValue(snapshot(proposal(true)))
    const wrapper = await open()
    await upload(wrapper)
    expect(button(wrapper, 'Review changes').attributes('disabled')).toBeDefined()
    await wrapper.get('[aria-label="Details for row 2"]').trigger('click')
    expect(wrapper.text()).toContain('unknown@example.test')
    await button(wrapper, 'Correct staged row').trigger('click')
    const fields = wrapper.findAll('.excel-row-form input')
    await fields[1].setValue('jane@example.test')
    await wrapper.get('.excel-row-form').trigger('submit')
    await flushPromises()
    expect(excel.patchExcelRow).toHaveBeenCalledWith(
      20,
      'session',
      1,
      expect.objectContaining({ owner_email: 'jane@example.test' }),
      '"1"',
      expect.any(AbortSignal),
    )
    expect(button(wrapper, 'Review changes').attributes('disabled')).toBeUndefined()
    await button(wrapper, 'Download errors').trigger('click')
    expect(excel.downloadGlossaryExcel).toHaveBeenCalledWith(20, 'errors', 'session')
  })

  it('shows complete only after a confirmed receipt and prevents duplicate commit submission', async () => {
    let resolve!: (value: typeof receipt) => void
    vi.mocked(excel.commitExcelImport).mockReturnValue(
      new Promise((done) => {
        resolve = done
      }),
    )
    vi.mocked(excel.getExcelImport)
      .mockResolvedValueOnce(snapshot())
      .mockResolvedValueOnce(
        snapshot({
          ...proposal(),
          status: 'committed',
          committed_at: '2026-10-24T10:12:00Z',
          commit_result: receipt,
        }),
      )
    const wrapper = await open()
    await upload(wrapper)
    await button(wrapper, 'Review changes').trigger('click')
    await flushPromises()
    await button(wrapper, 'Import changes').trigger('click')
    expect(button(wrapper, 'Importing…').attributes('disabled')).toBeDefined()
    await button(wrapper, 'Importing…').trigger('click')
    expect(excel.commitExcelImport).toHaveBeenCalledTimes(1)
    expect(wrapper.text()).not.toContain('imported successfully')
    resolve(receipt)
    await flushPromises()
    expect(wrapper.text()).toContain('Business terms imported successfully')
    expect(wrapper.text()).toContain('audit_record:12')
    expect(wrapper.emitted('completed')).toEqual([[receipt]])
    await button(wrapper, 'Return to glossary').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })

  it('recovers a committed session after a lost response without creating a replacement upload', async () => {
    vi.mocked(excel.commitExcelImport).mockRejectedValue(new TypeError('Network disconnected'))
    vi.mocked(excel.getExcelImport)
      .mockResolvedValueOnce(snapshot())
      .mockResolvedValueOnce(
        snapshot({
          ...proposal(),
          status: 'committed',
          committed_at: '2026-10-24T10:12:00Z',
          commit_result: receipt,
        }),
      )
    const wrapper = await open()
    await upload(wrapper)
    await button(wrapper, 'Review changes').trigger('click')
    await flushPromises()
    await button(wrapper, 'Import changes').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Business terms imported successfully')
    expect(excel.stageGlossaryExcel).toHaveBeenCalledTimes(1)
  })

  it('refreshes conflicts and never shows false success after a rejected commit', async () => {
    vi.mocked(excel.commitExcelImport).mockRejectedValue(
      new excel.GlossaryExcelError('Terms changed after export.', 409),
    )
    vi.mocked(excel.getExcelImport)
      .mockResolvedValueOnce(snapshot())
      .mockResolvedValueOnce(snapshot(proposal(true)))
    const wrapper = await open()
    await upload(wrapper)
    await button(wrapper, 'Review changes').trigger('click')
    await flushPromises()
    await button(wrapper, 'Import changes').trigger('click')
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Terms changed')
    expect(button(wrapper, 'Review changes').attributes('disabled')).toBeDefined()
    expect(wrapper.emitted('completed')).toBeUndefined()
    await button(wrapper, 'Upload corrected workbook').trigger('click')
    expect(wrapper.text()).toContain('Choose your workbook')
  })

  it('handles revoked authorization and upload configuration failure without guessing limits', async () => {
    vi.mocked(excel.getExcelImportOptions).mockRejectedValueOnce(
      new excel.GlossaryExcelError('Not permitted', 403),
    )
    const wrapper = await open()
    expect(wrapper.get('[role="alert"]').text()).toContain('Not permitted')
    expect(button(wrapper, 'Continue').attributes('disabled')).toBeDefined()
    await button(wrapper, 'Retry loading upload limits').trigger('click')
    await flushPromises()
    expect(wrapper.text()).toContain('Maximum 2 MiB')
    // Continue still requires a file even after a newly authorized settings response succeeds.
    expect(button(wrapper, 'Continue').attributes('disabled')).toBeDefined()
  })

  it('uses server pagination for rows beyond the current review page', async () => {
    const first = { ...proposal(), summary: { ...proposal().summary, total: 102 }, limit: 2 }
    vi.mocked(excel.stageGlossaryExcel).mockResolvedValue(snapshot(first))
    const wrapper = await open()
    await upload(wrapper)
    await button(wrapper, 'Next rows').trigger('click')
    await flushPromises()
    expect(excel.getExcelImport).toHaveBeenCalledWith(20, 'session', 2, expect.any(AbortSignal))
  })
})
