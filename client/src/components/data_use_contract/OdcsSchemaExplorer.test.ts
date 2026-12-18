import { enableAutoUnmount, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import OdcsSchemaExplorer from './OdcsSchemaExplorer.vue'
import { snapshot } from '../../test/fixtures/ducRevision'
enableAutoUnmount(afterEach)
describe('ODCS schema explorer', () => {
  it('bounds policy and property lookups during a wide table edit', async () => {
    // Count identity reads instead of timing a render on a potentially busy CI machine.
    const revision = snapshot()
    const table = revision.bindings![0]
    const binding = table.columns![0]
    const policy = revision.policies!.columns![0]
    const width = 100
    let reads = 0
    table.columns = Array.from({ length: width }, (_, i) => ({
      ...binding,
      column_asset_id: i,
      odcs_property_id: String(i),
    }))
    revision.odcs_document!.schema = [
      {
        id: table.odcs_object_id,
        properties: table.columns.map(({ column_asset_id: id }) => ({
          get id() {
            reads++
            return String(id)
          },
          name: 'field_' + id,
        })),
      },
    ]
    const columns = table.columns.map(({ column_asset_id: id }) => ({
      ...policy,
      get column_asset_id() {
        reads++
        return id
      },
    }))
    const wrapper = mount(OdcsSchemaExplorer, {
      props: { revision, policies: { columns }, productId: 10, editable: true },
    })
    await wrapper.get('.table-toggle').trigger('click')
    const selector = 'select[aria-label="field_99 access"]'
    await wrapper.get(selector).setValue('exclude')
    expect(wrapper.emitted('action')).toEqual([[99, 'exclude']])
    reads = 0
    await wrapper.setProps({
      policies: { columns: [...columns.slice(0, -1), { ...columns[99], action: 'exclude' }] },
    })
    expect(wrapper.get<HTMLSelectElement>(selector).element.value).toBe('exclude')
    expect(wrapper.get('.table-summary').text()).toContain('1 excluded')
    expect(reads).toBeLessThan(width * 12)
  })

  it('keeps both source identifiers and zero counts visible for adjacent collapsed tables', async () => {
    // Missing descriptions must not hide original source evidence or any decision category.
    const revision = snapshot()
    const first = revision.bindings![0]
    first.canonical_location = 'unity_catalog://source/catalog/schema//application_register'
    const schema = revision.odcs_document!.schema as {
      id: string
      physicalName?: string
      description?: string
    }[]
    schema[0].physicalName = 'catalog.schema.application_register'
    schema[0].description = 'Applications and their lifecycle and support context.'
    revision.bindings!.push({
      ...first,
      table_asset_id: 21,
      odcs_object_id: 'table-21',
      columns: [],
      canonical_location: 'unity_catalog://source/catalog/schema/infrastructure_component',
    })
    schema.push({ id: 'table-21', physicalName: 'catalog.schema.infrastructure_component' })
    // A connected table lets jsdom resolve the collapsed content's visibility.
    const wrapper = mount(OdcsSchemaExplorer, {
      attachTo: document.body,
      props: { revision, policies: revision.policies!, productId: 10, editable: true },
    })
    const headings = wrapper.findAll('.schema-table-heading')
    expect(headings).toHaveLength(2)
    expect(headings[0].get('.table-qualified-name').text()).toBe(
      'catalog.schema.application_register',
    )
    expect(headings[0].get('.table-source-uri').text()).toBe(first.canonical_location)
    expect(headings[1].get('.table-qualified-name').text()).toBe(
      'catalog.schema.infrastructure_component',
    )
    expect(headings[1].get('.table-source-uri').text()).toBe(
      revision.bindings![1].canonical_location,
    )
    for (const heading of headings) {
      expect(heading.text()).toContain('Qualified name')
      expect(heading.text()).toContain('Source URI')
      expect(heading.get('.table-summary').text()).toContain('0 excluded')
      expect(heading.get('.table-summary').text()).toContain('0 masked')
    }
    expect(headings[1].get('.table-summary').text()).toContain('0 requested')
    expect(headings[1].get('.table-summary').text()).toContain('0 included')
    expect(wrapper.findAll('.table-content').every((content) => !content.isVisible())).toBe(true)
    const collapsedSummaries = headings.map((heading) => heading.text())
    await wrapper.get('.table-toggle').trigger('click')
    expect(wrapper.findAll('.schema-table-heading').map((heading) => heading.text())).toEqual(
      collapsedSummaries,
    )
    await wrapper.setProps({
      policies: {
        ...revision.policies,
        columns: [{ ...revision.policies!.columns![0], action: 'mask' }],
      },
    })
    expect(headings[0].get('.table-summary').text()).toContain('0 included')
    expect(headings[0].get('.table-summary').text()).toContain('1 masked')
    expect(wrapper.get('.table-toggle').attributes('aria-expanded')).toBe('true')
  })

  it('distinguishes missing qualified names from preserved source URIs', () => {
    // Older snapshots cannot supply a qualified name by reformatting a different identifier.
    const revision = snapshot()
    const schema = revision.odcs_document!.schema as { physicalName?: string }[]
    delete schema[0].physicalName
    const wrapper = mount(OdcsSchemaExplorer, {
      props: { revision, policies: revision.policies!, productId: 10 },
    })
    expect(wrapper.get('.table-qualified-name').text()).toBe('Not captured')
    expect(wrapper.get('.table-source-uri').text()).toBe(revision.bindings![0].canonical_location)
  })

  it.each([true, false])(
    'keeps each expanded column grid and authorized footer within its table card (editable: %s)',
    async (editable) => {
      // Requesters, approvers and readers keep the same table context without gaining editing rights.
      const revision = snapshot()
      const wrapper = mount(OdcsSchemaExplorer, {
        attachTo: document.body,
        props: { revision, policies: revision.policies!, productId: 10, editable },
      })
      const card = wrapper.get('.schema-table')
      expect(card.get('.table-content').isVisible()).toBe(false)
      await card.get('.table-toggle').trigger('click')
      expect(card.classes()).toContain('schema-table--expanded')
      expect(card.get('.columns-heading').text()).toContain('Columns in customer_profile')
      expect(card.get('.columns-heading span').text()).toBe('1')
      expect(card.findAll('th[scope="col"]').map((header) => header.text())).toEqual([
        'Column',
        'Type',
        'Classification',
        'Decision',
      ])
      const cells = card.findAll('.column-values > td')
      expect(cells).toHaveLength(4)
      expect(cells[0].get('.column-description').text()).toBe('Contact address')
      expect(cells[1].text()).toBe('string · VARCHAR(255)')
      expect(cells[2].text()).toContain('CONFIDENTIAL')
      expect(card.find('footer.table-actions').exists()).toBe(editable)
      expect(cells[3].find('select').exists()).toBe(editable)
      if (editable) {
        await card.get('footer button').trigger('click')
        expect(wrapper.emitted('addFilter')?.[0]).toEqual([20])
      } else expect(cells[3].get('.column-decision').text()).toBe('include')
      await card.get('.table-toggle').trigger('click')
      expect(card.classes()).not.toContain('schema-table--expanded')
      expect(card.get('.table-content').isVisible()).toBe(false)
      expect(card.get('.table-source-uri').isVisible()).toBe(true)
    },
  )

  it('links captured table and column identities without changing disclosure or policy decisions', async () => {
    // Catalogue navigation uses stable asset IDs even when saved ODCS names differ from live records.
    const revision = snapshot()
    const wrapper = mount(OdcsSchemaExplorer, {
      props: { revision, policies: revision.policies!, productId: 10 },
    })
    const tableLink = wrapper.get('.table-identity a')
    expect(tableLink.attributes('href')).toBe('#assets/20')
    expect(tableLink.attributes('target')).toBe('_blank')
    expect(tableLink.attributes('rel')).toBe('noopener noreferrer')
    expect(wrapper.find('.table-toggle a').exists()).toBe(false)
    await tableLink.trigger('click')
    expect(wrapper.get('.table-toggle').attributes('aria-expanded')).toBe('false')
    await wrapper.get('.table-toggle').trigger('click')
    const columnLink = wrapper.get('.column-identity a')
    expect(columnLink.attributes('href')).toBe('#assets/30')
    expect(columnLink.attributes('target')).toBe('_blank')
    expect(columnLink.attributes('aria-label')).toContain('opens in a new tab')
    expect(wrapper.emitted('action')).toBeUndefined()
  })

  it('starts read-only tables collapsed and presents saved masking as text', async () => {
    // Saved contract masks remain inspectable without presenting fields that suggest editing is possible.
    const revision = snapshot()
    Object.assign(revision.policies!.columns![0], {
      action: 'mask',
      masking_policy_id: 'redact',
      masking_policy_version: '1',
      expected_output_type: 'string',
      parameters: { replacement: '[REDACTED]' },
      reason: 'Protect contact details',
    })
    const wrapper = mount(OdcsSchemaExplorer, {
      attachTo: document.body,
      props: { revision, policies: revision.policies!, productId: 10 },
    })
    expect(wrapper.get('.table-toggle').attributes('aria-expanded')).toBe('false')
    expect(wrapper.get('.table-content').isVisible()).toBe(false)
    await wrapper.get('.table-toggle').trigger('click')
    expect(wrapper.get('.mask-configuration').text()).toContain('redact')
    expect(wrapper.get('.mask-configuration').text()).toContain('[REDACTED]')
    expect(wrapper.get('.mask-configuration').text()).toContain('Protect contact details')
    expect(wrapper.find('.table-content select, .table-content input').exists()).toBe(false)
    expect(wrapper.emitted('action')).toBeUndefined()
  })

  it('keeps table access separate from expansion and individual column controls', async () => {
    // Excluding a table is an independent decision, not a rewrite of its column editors.
    const revision = snapshot()
    const wrapper = mount(OdcsSchemaExplorer, {
      props: { revision, policies: revision.policies!, productId: 10, editable: true },
    })
    expect(wrapper.get('.table-toggle').attributes('aria-expanded')).toBe('false')
    await wrapper.get('.table-toggle').trigger('click')
    expect(
      wrapper.findAll('button').some((button) => button.text() === 'Exclude table output'),
    ).toBe(false)
    const filterButton = wrapper
      .findAll('button')
      .find((button) => button.text() === 'Add table row filter')!
    await filterButton.trigger('click')
    expect(wrapper.emitted('addFilter')?.[0]).toEqual([20])
    expect(wrapper.emitted('tableAccess')).toBeUndefined()
    const originalContent = wrapper.get('.table-content').html()
    const control = wrapper.get('.table-access select')
    await control.setValue('exclude')
    expect(wrapper.emitted('tableAccess')?.[0]).toEqual([20, 'exclude'])
    expect(wrapper.emitted('action')).toBeUndefined()
    expect(wrapper.get('.table-toggle').attributes('aria-expanded')).toBe('true')
    await wrapper.setProps({
      policies: {
        ...revision.policies,
        tables: [
          { data_product_id: 10, table_asset_id: 20, action: 'exclude', reason: 'Minimum access' },
        ],
      },
    })
    expect(wrapper.text()).toContain('Table excluded')
    expect(wrapper.get('.table-content').html()).toBe(originalContent)
    await wrapper.get('.table-toggle').trigger('click')
    await control.setValue('include')
    expect(wrapper.get('.table-toggle').attributes('aria-expanded')).toBe('false')
    expect(wrapper.emitted('tableAccess')?.[1]).toEqual([20, 'include'])
    await wrapper.setProps({ busy: true })
    expect(control.attributes('disabled')).toBeDefined()
  })
  it('exposes only authorized policy controls and keeps expansion across policy changes', async () => {
    // Client capability is an explicit input; all writes are still checked by the server.
    const revision = snapshot()
    const wrapper = mount(OdcsSchemaExplorer, {
      props: {
        revision,
        policies: revision.policies!,
        productId: 10,
        editable: true,
        catalog: [
          { policy_id: 'redact', version: '1', output_type: 'string', parameter_schema: {} },
        ],
      },
    })
    await wrapper.get('.table-toggle').trigger('click')
    await wrapper.get('select[aria-label="email_address access"]').setValue('exclude')
    expect(wrapper.emitted('action')?.[0]).toEqual([30, 'exclude'])
    await wrapper.setProps({
      policies: { columns: [{ ...revision.policies!.columns![0], action: 'exclude' }] },
    })
    expect(wrapper.get('.table-toggle').attributes('aria-expanded')).toBe('true')
    expect(wrapper.find('.column-row--exclude').exists()).toBe(true)
    await wrapper.setProps({ editable: false })
    expect(wrapper.find('select[aria-label="email_address access"]').exists()).toBe(false)
    expect(
      wrapper.findAll('button').some((button) => button.text().includes('Exclude table')),
    ).toBe(false)
  })
  it('searches locally without mutating immutable requested scope', async () => {
    // Filtering the explorer changes visibility only, including when no columns match.
    const revision = snapshot()
    const wrapper = mount(OdcsSchemaExplorer, {
      props: { revision, policies: revision.policies!, productId: 10, editable: true },
    })
    await wrapper.get('input[aria-label="Search tables and columns"]').setValue('missing')
    expect(wrapper.text()).toContain('No tables or columns match')
    expect(wrapper.find('.column-row').exists()).toBe(false)
    expect(revision.policies!.columns).toHaveLength(1)
    await wrapper.get('input').setValue('email')
    expect(wrapper.find('.column-row').exists()).toBe(true)
  })
})
