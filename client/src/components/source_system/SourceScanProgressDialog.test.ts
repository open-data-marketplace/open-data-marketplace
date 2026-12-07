import { flushPromises, mount } from '@vue/test-utils'
import { afterEach, describe, expect, it } from 'vitest'
import SourceScanProgressDialog from './SourceScanProgressDialog.vue'
import type { SourceSystemSyncRunRead } from '../../services/generated/source_system_sync_run_read'
import type { ScanProgressRead } from '../../services/generated/scan_progress_read'

const wrappers: ReturnType<typeof mount>[] = []
function dialog(overrides: Record<string, unknown> = {}) {
  // Display tests need only historical fields read by this view; no scanner or API is invoked.
  const run = {
    id: 5,
    source_system_id: 18,
    status: 'succeeded',
    assets_created: 999,
  } as SourceSystemSyncRunRead
  const wrapper = mount(SourceScanProgressDialog, {
    attachTo: document.body,
    props: {
      open: true,
      sourceName: 'Controlled source',
      run,
      progress: null,
      submitting: false,
      startError: '',
      connectionError: '',
      ...overrides,
    },
  })
  wrappers.push(wrapper)
  return wrapper
}
afterEach(() => wrappers.splice(0).forEach((wrapper) => wrapper.unmount()))
describe('scan progress presentation', () => {
  it('shows quality evidence counters without physical discovery or processed-scope tabs', async () => {
    const wrapper = dialog({
      connectorType: 'soda',
      run: {
        id: 5,
        source_system_id: 18,
        status: 'succeeded',
        job_kind: 'quality',
        quality_metrics_json: {
          checks_seen: 8,
          checks_created: 3,
          results_created: 3,
          results_duplicate: 2,
        },
      },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('Quality scan progress')
    expect(wrapper.text()).toContain('8 checks seen')
    expect(wrapper.text()).not.toContain('assets discovered')
    expect(wrapper.text()).not.toContain('Processed scopes')
    expect(wrapper.text()).toContain('Only matched quality evidence is saved')
    expect(wrapper.text()).not.toContain('committed asset changes')
    expect(
      wrapper.findAll('.source-progress-counters dd').map((counter) => counter.text()),
    ).toEqual(['8', '3', '3', '2'])
  })
  it('recognizes quality work opened from the shared queue without connector metadata', async () => {
    const wrapper = dialog({
      run: {
        id: 5,
        source_system_id: 18,
        status: 'queued',
        job_kind: 'quality',
        quality_metrics_json: { checks_seen: 4, results_created: 2 },
      },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('Quality scan progress')
    expect(wrapper.text()).toContain('Waiting for a worker to claim the quality scan')
    expect(wrapper.text()).toContain('4 checks seen')
    expect(wrapper.text()).toContain('Only matched quality evidence is saved')
    expect(wrapper.text()).not.toContain('Processed scopes')
    expect(wrapper.text()).not.toContain('assets discovered')
  })
  it('keeps scan timing visible without showing quota telemetry even when measured', async () => {
    // Historical gaps remain visible while effective settings and real measurements are independently displayed.
    const wrapper = dialog({
      progress: {
        run_id: 5,
        source_system_id: 18,
        status: 'succeeded',
        activities: [],
        performance: {
          elapsed_seconds: 12,
          quota_seconds: 8,
          cooldown_seconds: 2,
          quota_database_seconds: 1,
          requests: 10,
          effective_request_rate_min: 10,
          effective_request_rate_max: 10,
          sql_executions: null,
          settings: { worker_processes: 3, request_rate: 25 },
          phases: [{ name: 'discovery', seconds: 20 }],
          availability: 'partial',
        },
      },
    })
    await flushPromises()
    expect(wrapper.text()).toContain('Performance')
    expect(wrapper.text()).toContain('Unavailable')
    expect(wrapper.text()).toContain('Durations are summed across workers and may overlap.')
    expect(wrapper.text()).toContain('25 request starts/second')
    expect(
      wrapper
        .get('.scan-performance-grid .scan-card .scan-values')
        .findAll('dt')
        .map((label) => label.text()),
    ).toEqual([
      'Elapsed wall time',
      'Execution wall time',
      'Queue to first claim',
      'Summed worker time',
    ])
    expect(wrapper.text()).not.toContain('%')
  })
  it('explains connector coverage without claiming owner-wide completeness', async () => {
    // Successful import counters describe observed objects, while the adapter explains coverage limits.
    const wrapper = dialog({
      scopeNotice: 'Only granted objects are inventoried; unseen objects are retained.',
    })
    await flushPromises()
    expect(wrapper.get('[role=note]').text()).toContain('Only granted objects')
    expect(wrapper.get('[role=note]').text()).toContain('unseen objects are retained')
  })
  it('does not reuse historical run identity or counts while queueing a new request', async () => {
    const wrapper = dialog({ submitting: true })
    await flushPromises()
    expect(wrapper.get('[role=status]').text()).toBe('Queueing…')
    expect(wrapper.get('.tag-dialog__heading').text()).not.toContain('Run 5')
    expect(
      wrapper.findAll('.source-progress-counters dd').map((counter) => counter.text()),
    ).toEqual(['0', '0', '0', '0'])
    expect(wrapper.find('[role=progressbar]').exists()).toBe(false)
  })
  it('has a clear close action and sanitized observation errors with reconnect', async () => {
    const wrapper = dialog({
      connectionError: 'Progress connection lost. The scan may still be running.',
    })
    await flushPromises()
    expect(wrapper.get('[role=alert]').text()).toContain('may still be running')
    const reconnect = wrapper.findAll('button').find((button) => button.text() === 'Reconnect')
    await reconnect?.trigger('click')
    expect(wrapper.emitted('reconnect')).toHaveLength(1)
    const close = wrapper.findAll('button').find((button) => button.text() === 'Close')
    await close?.trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })
})

it('shows durable catalog counts and keeps incomplete catalogs out of the percentage and supports cancellation', async () => {
  // Catalog completion and unique staged identities are independent from committed Asset changes.
  const wrapper = dialog({
    progress: {
      run_id: 5,
      status: 'queued',
      assets_discovered: 0,
      discovery: {
        catalogs_pinned: true,
        total: 3,
        queued: 1,
        running: 1,
        complete: 0,
        failed: 1,
        revoked: 0,
        unique_observations: 20,
        replayed_observations: 2,
        requests: 12,
        phase: 'discovery',
      },
      activities: [],
    },
  })
  await flushPromises()
  expect(wrapper.get('[aria-label="Catalog discovery"]').text()).toContain('3 catalogs')
  expect(wrapper.get('[role="alert"]').text()).toContain(
    'Unvisited metadata cannot be marked missing',
  )
  expect(wrapper.get('[role=progressbar]').attributes('aria-valuenow')).toBe('0')
  await wrapper
    .findAll('button')
    .find((button) => button.text() === 'Cancel scan')
    ?.trigger('click')
  expect(wrapper.emitted('cancel')).toHaveLength(1)
  await wrapper.setProps({ cancelling: true })
  expect(
    wrapper
      .findAll('button')
      .find((button) => button.text() === 'Cancelling…')
      ?.attributes('disabled'),
  ).toBeDefined()
  expect(wrapper.emitted('close')).toBeUndefined()
})

it('keeps queued finalization visible after metadata has been applied', async () => {
  // A recovered scan must not look like an unstarted discovery job or claim success from its Asset counters.
  const progress: ScanProgressRead = {
    run_id: 5,
    source_system_id: 18,
    status: 'queued',
    assets_discovered: 12,
    assets_created: 0,
    assets_updated: 0,
    assets_unchanged: 12,
    relationships_created: 0,
    assets_marked_missing: 0,
    error_code: null,
    error_message: null,
    activities: [],
    finalization: {
      epoch: 1,
      phase: 'coverage',
      enumerated: true,
      identity_validated: true,
      applied: true,
      reconciled: true,
      coverage_completed: false,
      lineage_pending: true,
      compatibility_pending: true,
      required_complete: false,
    },
  }
  const wrapper = dialog({ progress })
  await flushPromises()
  expect(wrapper.get('[role=status]').text()).toBe('Scan completion queued')
  expect(wrapper.get('[aria-label="Scan completion"]').text()).toContain('Coverage validation')
  expect(wrapper.get('[aria-label="Scan completion"]').text()).toContain('still pending')
  await wrapper.setProps({ progress: { ...progress, status: 'failed' } })
  expect(wrapper.get('[role=status]').text()).toBe('Failed')
  await wrapper.setProps({ submitting: true })
  expect(wrapper.find('[aria-label="Scan completion"]').exists()).toBe(false)
})

it('uses structured current scopes, never technical worker messages, and retains tabs on refresh', async () => {
  const progress: ScanProgressRead = {
    run_id: 5,
    source_system_id: 18,
    status: 'running',
    assets_discovered: 100,
    assets_created: 0,
    assets_updated: 0,
    assets_unchanged: 100,
    relationships_created: 0,
    assets_marked_missing: 0,
    error_code: null,
    error_message: null,
    current_scope: {
      scope_id: 'unity_catalog://source/finance/customer',
      catalog_name: 'finance',
      schema_name: 'customer',
      started_at: '2026-11-18T10:00:00Z',
    },
    activities: [
      {
        sequence: 1,
        phase: 'saving',
        at: '2026-11-18T10:00:00Z',
        message: 'Received metadata batch: 100 columns.',
      },
    ],
  }
  const wrapper = dialog({ connectorType: 'unity_catalog', progress })
  expect(wrapper.text()).toContain('Unity Catalog scan')
  expect(wrapper.text()).toContain('Processing schema finance.customer')
  expect(wrapper.get('.scan-operation').text()).not.toContain('Received metadata batch')
  expect(wrapper.get('.source-scan-diagnostics').text()).toContain('Received metadata batch')
  const scopes = wrapper.get('[role=tab][id$="-scopes-tab"]')
  await scopes.trigger('click')
  expect(wrapper.text()).toContain('Scope details are unavailable for this scan.')
  await wrapper.setProps({ progress: { ...progress, assets_discovered: 110, status: 'succeeded' } })
  expect(scopes.attributes('aria-selected')).toBe('true')
  expect(wrapper.find('[role=progressbar]').exists()).toBe(false)
  expect(wrapper.get('[role=status]').text()).toBe('Completed successfully')
})

it.each([
  ['partially_succeeded', 'Completed with warnings'],
  ['failed', 'Failed'],
  ['cancelled', 'Cancelled'],
])('keeps the %s terminal outcome distinct from completion', async (status, label) => {
  const wrapper = dialog({ progress: { run_id: 5, status, activities: [] } })
  expect(wrapper.get('[role=status]').text()).toBe(label)
  expect(wrapper.find('[role=progressbar]').exists()).toBe(false)
  expect(wrapper.findAll('button').some((button) => button.text() === 'Cancel scan')).toBe(false)
})

it('explains coalesced acceptance without presenting another scan as new work', () => {
  // Engineers see the existing execution ID, while the server retains this submission separately.
  const wrapper = dialog({
    run: {
      id: 123,
      source_system_id: 18,
      status: 'queued',
      submission_message: 'An equivalent scan is already queued — request #123.',
      submission_outcome: 'coalesced',
      submission_id: 456,
    },
  })
  expect(wrapper.findAll('[role="status"]').map((node) => node.text())).toContain(
    'An equivalent scan is already queued — request #123.',
  )
})

it('combines completed catalogs and partial schema work', async () => {
  // The progress stream can report work before the full catalog list has been pinned.
  const discovery = {
    catalogs_pinned: false,
    total: 10,
    complete: 1,
    queued: 8,
    running: 1,
    failed: 0,
    revoked: 0,
    attempts: 2,
    observation_versions: 20,
    unique_observations: 20,
    replayed_observations: 0,
    requests: 5,
    phase: 'discovery',
  }
  const progress = {
    run_id: 5,
    status: 'running',
    phase: 'reading',
    discovery,
  } as ScanProgressRead
  const wrapper = dialog({ connectorType: 'unity_catalog', progress })
  const bar = () => wrapper.find('[role=progressbar]')
  expect(bar().exists()).toBe(false)
  await wrapper.setProps({
    progress: { ...progress, discovery: { ...discovery, catalogs_pinned: true } },
  })
  expect(bar().attributes('aria-valuenow')).toBe('10')
  expect(wrapper.text()).toContain('1 of 10 catalogs discovered · 10%')
  await wrapper.setProps({
    progress: {
      ...progress,
      discovery: { ...discovery, catalogs_pinned: true, complete: 2 },
    },
  })
  expect(bar().attributes('aria-valuenow')).toBe('20')
  await wrapper.setProps({
    progress: {
      ...progress,
      discovery: { ...discovery, catalogs_pinned: true, complete: 2, partial_catalogs: 0.6 },
    },
  })
  expect(bar().attributes('aria-valuenow')).toBe('26')
  expect(bar().attributes('aria-valuetext')).toBe('2 of 10 catalogs discovered · 26%')
  expect(wrapper.text()).toContain('2 of 10 catalogs discovered · 26%')
  await wrapper.setProps({
    progress: {
      ...progress,
      phase: 'saving',
      discovery: { ...discovery, catalogs_pinned: true, complete: 10 },
    },
  })
  expect(bar().attributes('aria-valuenow')).toBe('100')
  expect(wrapper.text()).toContain('Applying discovered metadata')
})

it.each([
  ['postgresql', 'tables', 'tables discovered'],
  ['soda', 'observations', 'observations processed'],
] as const)('shows measured progress for %s', async (connectorType, unit, label) => {
  // A stream update replaces the prior work snapshot, including after reconnect.
  const progress = { run_id: 5, status: 'running' } as ScanProgressRead
  const wrapper = dialog({ connectorType, progress })
  expect(wrapper.find('[role=progressbar]').exists()).toBe(false)
  await wrapper.setProps({ progress: { ...progress, work: { unit, total: 10, completed: 0 } } })
  const bar = () => wrapper.get('[role=progressbar]')
  expect(bar().attributes('aria-valuenow')).toBe('0')
  await wrapper.setProps({ progress: { ...progress, work: { unit, total: 10, completed: 2 } } })
  expect(bar().attributes('aria-valuenow')).toBe('20')
  expect(wrapper.text()).toContain(`2 of 10 ${label} · 20%`)
})
