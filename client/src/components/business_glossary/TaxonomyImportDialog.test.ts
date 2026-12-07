import { flushPromises, mount } from '@vue/test-utils'
import { describe, expect, it, vi } from 'vitest'
import TaxonomyImportDialog from './TaxonomyImportDialog.vue'

const validation = {
  success: true,
  glossary_id: 20,
  filename: 'customers.ttl',
  summary: 'Taxonomy is valid and ready to import.',
  error_code: null,
  preview_token: 'resolved-preview',
  classes_discovered: 1,
  new_terms: 1,
  existing_terms: 0,
  relationship_types_discovered: 0,
  new_relationship_types: 0,
  existing_relationship_types: 0,
  relationships_to_create: 0,
  existing_relationships_to_skip: 0,
  warnings: [],
  errors: [],
  preview: {
    terms: [
      {
        source_uri: 'https://example.test/Customer',
        name: 'Customer',
        definition: 'A customer.',
        existing: false,
      },
    ],
    relationship_types: [],
    relationships: [],
  },
}

const result = {
  success: true,
  glossary_id: 20,
  summary: 'Taxonomy imported as draft content.',
  error_code: null,
  relationship_types_created: 0,
  relationship_types_reused: 0,
  terms_created: 1,
  terms_reused: 0,
  relationships_created: 0,
  relationships_skipped: 0,
  warnings: [],
  errors: [],
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  })
}

async function selectFile(root: Element, file: File) {
  const fileInput = root.querySelector<HTMLInputElement>('input[type="file"]')
  if (!fileInput) throw new Error('Taxonomy file input was not rendered')
  Object.defineProperty(fileInput, 'files', { configurable: true, value: [file] })
  fileInput.dispatchEvent(new Event('change', { bubbles: true }))
  await flushPromises()
}

describe('TaxonomyImportDialog', () => {
  it('automatically offers import after successful validation and imports only when pressed', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) => {
      return String(input).endsWith('/validate') ? jsonResponse(validation) : jsonResponse(result)
    })
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(TaxonomyImportDialog, { props: { glossaryId: 20 } })
    const file = new File(['@prefix ex: <https://example.test/> .'], 'customers.ttl', {
      type: 'text/turtle',
    })

    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('button[type="submit"]').text()).toBe('Validate taxonomy')
    await selectFile(wrapper.element, file)

    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(String(fetchMock.mock.calls[0][0])).toBe('/api/glossaries/20/taxonomy-import/validate')
    expect((fetchMock.mock.calls[0][1]?.body as FormData).get('file')).toBe(file)
    expect(wrapper.text()).toContain('Customer')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.text()).toContain('Taxonomy validation passed')

    expect((wrapper.get('input[value="import-draft"]').element as HTMLInputElement).checked).toBe(
      true,
    )
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
    expect(wrapper.get('button[type="submit"]').text()).toBe('Import taxonomy')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(String(fetchMock.mock.calls[1][0])).toBe('/api/glossaries/20/taxonomy-import')
    expect(wrapper.emitted('completed')).toEqual([[result]])
  })

  it('keeps import disabled and displays validation errors for invalid files', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse({
          ...validation,
          success: false,
          summary: 'Taxonomy validation failed. No records were imported.',
          errors: [{ message: 'The uploaded file is not valid Turtle.', resource: null }],
        }),
      ),
    )
    const wrapper = mount(TaxonomyImportDialog, { props: { glossaryId: 20 } })
    await selectFile(
      wrapper.element,
      new File(['bad input'], 'broken.ttl', { type: 'text/turtle' }),
    )
    await wrapper.get('input[value="import-draft"]').setValue(true)

    expect(wrapper.text()).toContain('The uploaded file is not valid Turtle.')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  })

  it('revalidates without importing when the primary action is used in validate-only mode', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL) =>
      jsonResponse({
        ...validation,
        success: false,
        errors: [{ message: 'Invalid taxonomy.', resource: null }],
      }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(TaxonomyImportDialog, { props: { glossaryId: 20 } })
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()

    await selectFile(wrapper.element, new File(['taxonomy'], 'customers.ttl'))
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(fetchMock.mock.calls.every((call) => String(call[0]).endsWith('/validate'))).toBe(true)
    expect(wrapper.emitted('completed')).toBeUndefined()
  })

  it('allows importing successful validation with warnings and sends the selected file', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) =>
      String(input).endsWith('/validate')
        ? jsonResponse({ ...validation, warnings: [{ message: 'Missing label.', resource: null }] })
        : jsonResponse(result),
    )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(TaxonomyImportDialog, { props: { glossaryId: 20 } })
    const file = new File(['taxonomy'], 'warnings.ttl')
    await selectFile(wrapper.element, file)

    expect(wrapper.text()).toContain('Missing label.')
    expect(wrapper.get('button[type="submit"]').text()).toBe('Import taxonomy')
    expect(fetchMock).toHaveBeenCalledTimes(1)
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(String(fetchMock.mock.calls[1][0])).toBe('/api/glossaries/20/taxonomy-import')
    expect((fetchMock.mock.calls[1][1]?.body as FormData).get('file')).toBe(file)
    expect(wrapper.emitted('completed')).toEqual([[result]])
  })

  it('does not offer import when validation reports errors even if marked successful', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL) =>
      jsonResponse({
        ...validation,
        errors: [{ message: 'Unresolved class.', resource: null }],
      }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(TaxonomyImportDialog, { props: { glossaryId: 20 } })
    await selectFile(wrapper.element, new File(['taxonomy'], 'errors.ttl'))
    expect(wrapper.get('button[type="submit"]').text()).toBe('Validate taxonomy')
    await wrapper.get('input[value="import-draft"]').setValue(true)
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    await wrapper.get('form').trigger('submit')
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('shows a selected-file card and clears the file and validation when removed', async () => {
    const fetchMock = vi.fn(async () => jsonResponse(validation))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(TaxonomyImportDialog, {
      props: { glossaryId: 20 },
      attachTo: document.body,
    })
    await selectFile(wrapper.element, new File(['taxonomy'], 'customers.ttl'))

    expect(wrapper.get('.taxonomy-import-dialog__filename').text()).toBe('customers.ttl')
    expect(wrapper.text()).not.toContain('Selected file:')
    expect(wrapper.get('.taxonomy-import-dialog__choose').isVisible()).toBe(false)
    await wrapper.get('button[aria-label="Remove selected file"]').trigger('click')

    expect(wrapper.find('.taxonomy-import-dialog__filename').exists()).toBe(false)
    expect(wrapper.find('.taxonomy-import-dialog__validation').exists()).toBe(false)
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    expect(wrapper.get('button[type="submit"]').text()).toBe('Validate taxonomy')
    expect(document.activeElement).toBe(wrapper.get('.taxonomy-import-dialog__choose').element)

    await selectFile(wrapper.element, new File(['taxonomy'], 'customers.ttl'))
    expect(fetchMock).toHaveBeenCalledTimes(2)
    const dialogElement = wrapper.get('dialog').element as HTMLDialogElement
    dialogElement.close = vi.fn()
    wrapper.unmount()
  })

  it('validates dropped files using the same upload endpoint', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
      jsonResponse(validation),
    )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(TaxonomyImportDialog, { props: { glossaryId: 20 } })
    const file = new File(['taxonomy'], 'dropped.ttl', { type: 'text/turtle' })
    const upload = wrapper.get('.taxonomy-import-dialog__upload')

    await upload.trigger('dragover')
    expect(upload.classes()).toContain('taxonomy-import-dialog__upload--dragging')
    await upload.trigger('drop', { dataTransfer: { files: [file] } })
    await flushPromises()

    expect(upload.classes()).not.toContain('taxonomy-import-dialog__upload--dragging')
    expect(wrapper.get('.taxonomy-import-dialog__filename').text()).toBe('dropped.ttl')
    expect((fetchMock.mock.calls[0][1]?.body as FormData).get('file')).toBe(file)
  })

  it('distinguishes errors and warnings and displays their RDF resources separately', async () => {
    const resource = `https://example.test/${'long-uri/'.repeat(40)}`
    vi.stubGlobal(
      'fetch',
      vi.fn(async () =>
        jsonResponse({
          ...validation,
          success: false,
          errors: [{ message: 'Unknown class.', resource }],
          warnings: [{ message: 'Missing label.', resource: 'https://example.test/property' }],
        }),
      ),
    )
    const wrapper = mount(TaxonomyImportDialog, { props: { glossaryId: 20 } })
    await selectFile(wrapper.element, new File(['taxonomy'], 'broken.ttl'))

    expect(wrapper.text()).toContain('Taxonomy validation failed')
    expect(wrapper.text()).toContain('No records were imported.')
    expect(wrapper.text()).toContain('Errors (1)')
    expect(wrapper.text()).toContain('Warnings (1)')
    expect(
      wrapper.get('ul[aria-label="Validation errors"] .taxonomy-import-dialog__source').text(),
    ).toBe(`Source: ${resource}`)
    expect(wrapper.get('ul[aria-label="Validation warnings"]').text()).toContain(
      'https://example.test/property',
    )
    expect(wrapper.get('[aria-label="Validation details"]').attributes('tabindex')).toBe('0')
  })

  it('locks upload, dismissal and submission while validating and supports retry after an API error', async () => {
    let resolveResponse!: (response: Response) => void
    const fetchMock = vi.fn(
      () =>
        new Promise<Response>((resolve) => {
          resolveResponse = resolve
        }),
    )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(TaxonomyImportDialog, { props: { glossaryId: 20 } })
    await selectFile(wrapper.element, new File(['taxonomy'], 'customers.ttl'))

    expect(wrapper.get('button[type="submit"]').text()).toBe('Validating...')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
    expect(
      wrapper.get('button[aria-label="Close import dialog"]').attributes('disabled'),
    ).toBeDefined()
    expect(wrapper.get('input[type="file"]').attributes('disabled')).toBeDefined()
    await wrapper.get('.taxonomy-import-dialog__upload').trigger('drop', {
      dataTransfer: { files: [new File(['other'], 'other.ttl')] },
    })
    await wrapper.get('dialog').trigger('cancel')
    expect(wrapper.emitted('cancel')).toBeUndefined()
    expect(fetchMock).toHaveBeenCalledTimes(1)

    resolveResponse(jsonResponse({ summary: 'Validation service unavailable.' }, 503))
    await flushPromises()
    expect(wrapper.get('[role="alert"]').text()).toContain('Validation service unavailable.')
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeUndefined()
    await wrapper.get('form').trigger('submit')
    resolveResponse(jsonResponse(validation))
    await flushPromises()
    expect(wrapper.find('[role="alert"]').exists()).toBe(false)
    expect(wrapper.text()).toContain('Taxonomy validation passed')
  })

  it('invalidates the preview after changing archaic options and sends the exact new plan', async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL, _init?: RequestInit) =>
      jsonResponse(String(input).endsWith('/validate') ? validation : result),
    )
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(TaxonomyImportDialog, { props: { glossaryId: 20 } })
    await selectFile(wrapper.element, new File(['taxonomy'], 'foaf.ttl'))
    await wrapper.get('input[type="checkbox"]').setValue(true)
    expect(wrapper.get('button[type="submit"]').text()).toBe('Validate taxonomy')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(
      JSON.parse(String((fetchMock.mock.calls[1][1]?.body as FormData).get('options'))),
    ).toEqual({
      skip_archaic_terms: true,
      references: [],
    })
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect((fetchMock.mock.calls[2][1]?.body as FormData).get('preview_token')).toBe(
      'resolved-preview',
    )
  })

  it.each(['map', 'create-reference', 'skip'])(
    'offers explicit %s resolution and revalidates before import',
    async (action) => {
      const uri = 'https://external.example/Resource'
      const fetchMock = vi.fn(async (_input: RequestInfo | URL, _init?: RequestInit) =>
        jsonResponse({
          ...validation,
          success: false,
          preview_token: null,
          errors: [
            {
              message: 'Unresolved external class.',
              category: 'mapping',
              subject: 'https://example.test/Document',
              predicate: 'http://www.w3.org/2000/01/rdf-schema#subClassOf',
              object: uri,
              source_uri: uri,
              resolution: 'Map, create-reference, or skip.',
            },
          ],
          preview: { ...validation.preview, external_references: [{ source_uri: uri }] },
        }),
      )
      vi.stubGlobal('fetch', fetchMock)
      const wrapper = mount(TaxonomyImportDialog, { props: { glossaryId: 20 } })
      await selectFile(wrapper.element, new File(['taxonomy'], 'foaf.ttl'))
      expect(wrapper.text()).toContain('Mapping conflict')
      expect(wrapper.text()).toContain('Map, create-reference, or skip.')
      await wrapper.get('select').setValue(action)
      if (action === 'map') await wrapper.get('input[type="number"]').setValue('123')
      expect(wrapper.get('button[type="submit"]').text()).toBe('Validate taxonomy')
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      const options = JSON.parse(
        String((fetchMock.mock.calls[1][1]?.body as FormData).get('options')),
      )
      expect(options.references).toEqual([
        {
          source_uri: uri,
          action,
          ...(action === 'map' ? { term_id: 123 } : {}),
        },
      ])
      expect(fetchMock.mock.calls.every((call) => String(call[0]).endsWith('/validate'))).toBe(true)
    },
  )

  it('does not import a successful response without a preview token', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(async () => jsonResponse({ ...validation, preview_token: null })),
    )
    const wrapper = mount(TaxonomyImportDialog, { props: { glossaryId: 20 } })
    await selectFile(wrapper.element, new File(['taxonomy'], 'foaf.ttl'))
    await wrapper.get('input[value="import-draft"]').setValue(true)
    expect(wrapper.get('button[type="submit"]').attributes('disabled')).toBeDefined()
  })

  it('honors validate-only mode even after a successful resolved preview', async () => {
    const fetchMock = vi.fn(async (_input: RequestInfo | URL) => jsonResponse(validation))
    vi.stubGlobal('fetch', fetchMock)
    const wrapper = mount(TaxonomyImportDialog, { props: { glossaryId: 20 } })
    await selectFile(wrapper.element, new File(['taxonomy'], 'foaf.ttl'))
    await wrapper.get('input[value="validate-only"]').setValue(true)
    expect(wrapper.get('button[type="submit"]').text()).toBe('Validate taxonomy')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(fetchMock.mock.calls.every((call) => String(call[0]).endsWith('/validate'))).toBe(true)
    expect(wrapper.emitted('completed')).toBeUndefined()
  })
})
