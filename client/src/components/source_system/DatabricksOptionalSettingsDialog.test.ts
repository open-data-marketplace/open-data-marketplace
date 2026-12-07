import { mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import DatabricksOptionalSettingsDialog from './DatabricksOptionalSettingsDialog.vue'
import type { OptionValues } from './connectorOptions'
const wrappers: ReturnType<typeof mount>[] = []
afterEach(() => {
  wrappers.splice(0).forEach((w) => w.unmount())
})
function dialog(options: OptionValues = {}) {
  // Use the actual modal and draft controls, keeping the Source's original option object independent.
  const wrapper = mount(DatabricksOptionalSettingsDialog, {
    attachTo: document.body,
    props: {
      native: true,
      options: { sql_enrichment_enabled: true, ...options },
      lineage: { import_lineage: false, provider: 'native', fixture: null },
      rate: '',
      scheduled: false,
      interval: 1440,
    },
  })
  wrappers.push(wrapper)
  return wrapper
}
describe('Databricks optional settings', () => {
  it('opens with REST metadata visible and summarizes draft scan settings when collapsed', async () => {
    // Surface the current schedule without requiring users to open the scan controls.
    const wrapper = dialog()
    const [rest, warehouse, scan] = wrapper.findAll('details')
    expect(rest.attributes('open')).toBeDefined()
    expect(warehouse.attributes('open')).toBeUndefined()
    expect(scan.attributes('open')).toBeUndefined()
    expect(scan.get('summary').text()).toContain('Automatic scans are off')
    await scan.get('#unity-automatic-scans').setValue(true)
    expect(scan.get('summary').text()).toContain('Automatic scans every 24 hours')
    await scan.get('#source-scan-interval').setValue(45)
    expect(scan.get('summary').text()).toContain('Automatic scans every 45 minutes')
  })

  it('shows required enrichment as a lock and retains existing defaults on save', async () => {
    const wrapper = dialog()
    expect(wrapper.text()).toContain('Required for this source')
    expect(wrapper.text()).toContain('Scans structural metadata through the SQL warehouse')
    expect(wrapper.text()).not.toContain('REST-discovered')
    expect(
      wrapper
        .findAll('input:disabled')
        .some((input) =>
          input.element.parentElement?.textContent?.includes('Enable SQL Warehouse enrichment'),
        ),
    ).toBe(false)
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('save')?.[0]?.[0]).toEqual({ sql_enrichment_enabled: true })
  })
  it('retains numeric drafts when their controlling capability is hidden and shown', async () => {
    const wrapper = dialog()
    const audit = wrapper
      .findAll('label')
      .find((label) => label.text() === 'Collect minimized audit events')!
    await audit.get('input').setValue(true)
    await wrapper.get('#sql_audit_retention_days').setValue(45)
    await audit.get('input').setValue(false)
    expect(wrapper.find('#sql_audit_retention_days').exists()).toBe(false)
    await audit.get('input').setValue(true)
    expect(wrapper.get('#sql_audit_retention_days').element).toHaveProperty('value', '45')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.emitted('save')?.[0]?.[0]).toMatchObject({ sql_audit_retention_days: 45 })
  })
  it('cancels without publishing its draft to the Source form', async () => {
    const options = { sql_enrichment_enabled: true, sql_maximum_rows: 50000 }
    const wrapper = dialog(options)
    await wrapper.get('#sql_maximum_rows').setValue(1000)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Cancel')!
      .trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
    expect(wrapper.emitted('save')).toBeUndefined()
    expect(options.sql_maximum_rows).toBe(50000)
  })
  it('tests runtime access against its private draft without applying Source changes', async () => {
    // A capability check may inspect draft options but cannot publish them as saved settings.
    const wrapper = dialog({ import_runtime_lineage: true, sql_warehouse_id: 'warehouse-1' })
    await wrapper.setProps({ runtimeReady: true })
    await wrapper.get('#sql_maximum_rows').setValue(1000)
    await wrapper
      .findAll('button')
      .find((button) => button.text() === 'Test runtime lineage')!
      .trigger('click')
    expect(wrapper.emitted('test-runtime')?.[0]?.[0]).toMatchObject({
      sql_warehouse_id: 'warehouse-1',
      sql_maximum_rows: 1000,
    })
    expect(wrapper.emitted('save')).toBeUndefined()
  })
  it('requires a selected lineage mechanism and validates retained hidden limits', async () => {
    const wrapper = dialog({
      import_runtime_lineage: true,
      sql_table_lineage: false,
      sql_column_lineage: false,
    })
    await wrapper.get('form').trigger('submit')
    expect(wrapper.get('[role=alert]').text()).toContain('Select observed table or column lineage')
    expect(wrapper.emitted('save')).toBeUndefined()
    const invalid = dialog({ sql_audit: false, sql_audit_retention_days: 0 })
    await invalid.get('form').trigger('submit')
    expect(invalid.get('[role=alert]').text()).toContain('Review the extraction limits')
    expect(invalid.emitted('save')).toBeUndefined()
  })
})
