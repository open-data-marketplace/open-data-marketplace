<script setup lang="ts">
import { computed } from 'vue';
import { Activity, ChevronDown, ChevronRight, Download, SearchCheck, Table2, X } from '@lucide/vue';
import AppSelect from '../shared/AppSelect.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import AuditChangeDetails from './AuditChangeDetails.vue';
import { useAuditExplorer } from '../../composables/useAuditExplorer';
import {
  actorLabels,
  changeLabel,
  operationLabels,
  outcomeLabels,
  sourceLabels,
  timestamp,
  subjectHeading,
  subjectDisplay,
} from '../../services/auditPresentation';
import type { AuditSearch } from '../../services/generated/audit_search';
import type { AuditSubjectLink } from '../../services/generated/audit_subject_link';

// The explorer keeps its investigation local to this Settings session.
const {
  draft,
  now,
  period,
  customFrom,
  customTo,
  subjects,
  domainOptions,
  applicationDomainOptions,
  page,
  loading,
  error,
  exporting,
  exportError,
  notice,
  view,
  expanded,
  index,
  canPrevious,
  apply,
  clear,
  navigate,
  download,
  retry,
} = useAuditExplorer();
const subjectOptions = computed(() => [{ value: '', label: 'All 14 subjects' }, ...subjects.value]);
// Exact historical IDs remain visible even when a domain is deleted or outside bounded suggestions.
function domainsWithSelection(
  options: { value: number; label: string; parentValue?: number | null }[],
  selected: number | null | undefined,
  label: string,
) {
  return [
    { value: null, label: `${label}: All` },
    ...options,
    ...(selected && !options.some((option) => option.value === selected)
      ? [{ value: selected, label: `${label} #${selected}` }]
      : []),
  ];
}
const dataDomains = computed(() =>
  domainsWithSelection(domainOptions.value, draft.data_domain_id, 'Data domain'),
);
const applicationDomains = computed(() =>
  domainsWithSelection(
    applicationDomainOptions.value,
    draft.application_domain_id,
    'Application domain',
  ),
);
const actorOptions = [
  { value: '', label: 'All actors' },
  ...Object.entries(actorLabels).map(([value, label]) => ({ value, label })),
];
const actionOptions = [
  { value: '', label: 'All actions' },
  ...Object.entries(operationLabels).map(([value, label]) => ({ value, label })),
];
const sourceOptions = [
  { value: '', label: 'Source: All' },
  ...Object.entries(sourceLabels).map(([value, label]) => ({ value, label })),
];
const outcomeOptions = [
  { value: '', label: 'Outcome: All' },
  ...Object.entries(outcomeLabels).map(([value, label]) => ({ value, label })),
];
const periods = [
  { value: '1', label: 'Last 24 hours' },
  { value: '7', label: 'Last 7 days' },
  { value: '30', label: 'Last 30 days' },
  { value: '90', label: 'Last 90 days' },
  { value: 'custom', label: 'Custom range' },
];
const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone;
const lastEvent = computed(() => {
  // Relative freshness uses the latest matching database event, never sample reference values.
  const value = page.value?.statistics.latest_event_at;
  if (!value) return 'No events';
  const seconds = Math.max(0, Math.floor((now.value - new Date(value).getTime()) / 1000));
  if (seconds < 60) return 'Just now';
  const divisor = seconds < 3600 ? 60 : seconds < 86400 ? 3600 : 86400;
  return new Intl.RelativeTimeFormat(undefined, { numeric: 'auto' }).format(
    -Math.floor(seconds / divisor),
    divisor === 60 ? 'minute' : divisor === 3600 ? 'hour' : 'day',
  );
});
const groups = computed(() => {
  // Timeline groups the exact same ordered page by the administrator's local date.
  const result = new Map<string, NonNullable<typeof page.value>['items']>();
  for (const event of page.value?.items ?? []) {
    const day = new Date(event.timestamp).toLocaleDateString(undefined, { dateStyle: 'long' });
    const group = result.get(day) ?? [];
    group.push(event);
    result.set(day, group);
  }
  return [...result];
});
function filter<K extends keyof AuditSearch>(key: K, value: AuditSearch[K] | '') {
  // Changing a structured filter submits all current controls and resets cursor navigation.
  draft[key] = value === '' ? undefined : value;
  if (key === 'subject_type') draft.subject_id = undefined;
  if (key === 'actor_kind') draft.actor_id = undefined;
  apply();
}
function selectSubject(subject: AuditSubjectLink) {
  // Historical subject chips always offer a safe filter, including deleted subjects.
  draft.subject_type = subject.subject_type;
  draft.subject_id = subject.subject_id;
  apply();
}
function toggle(id: number) {
  // One expanded event keeps the investigation readable in table and timeline modes.
  expanded.value = expanded.value === id ? null : id;
}
</script>

<template>
  <section class="audit-explorer" aria-labelledby="audit-explorer-title">
    <header class="explorer-header">
      <div>
        <h3 id="audit-explorer-title">Audit explorer</h3>
        <p>Search and investigate changes across Marketplace subjects.</p>
      </div>
      <div class="export-actions">
        <button
          type="button"
          class="button button-secondary"
          :disabled="loading || !page || exporting"
          @click="download('csv')"
        >
          <Download aria-hidden="true" />{{ exporting ? 'Exporting…' : 'Export results' }}
        </button>
        <details class="export-menu">
          <summary aria-label="Other export formats">JSON</summary>
          <button
            type="button"
            class="text-link"
            :disabled="loading || !page || exporting"
            @click="download('json')"
          >
            Export JSON
          </button>
        </details>
      </div>
    </header>
    <p v-if="notice" role="status" class="muted">{{ notice }}</p>
    <p v-if="exportError" role="alert" class="explorer-error">{{ exportError }}</p>
    <div class="explorer-stats" :aria-busy="loading">
      <article>
        <span>Audit events</span
        ><strong>{{
          page ? page.statistics.event_count.toLocaleString() : loading ? '…' : 'Unavailable'
        }}</strong>
      </article>
      <article>
        <span>Subjects changed</span
        ><strong>{{
          page ? page.statistics.subjects_changed.toLocaleString() : loading ? '…' : 'Unavailable'
        }}</strong>
      </article>
      <article>
        <span>Actors</span
        ><strong>{{
          page ? page.statistics.unique_actors.toLocaleString() : loading ? '…' : 'Unavailable'
        }}</strong>
      </article>
      <article>
        <span>Last event</span
        ><strong
          :title="
            page?.statistics.latest_event_at
              ? timestamp(page.statistics.latest_event_at)
              : undefined
          "
          >{{ page ? lastEvent : loading ? '…' : 'Unavailable' }}</strong
        >
      </article>
    </div>
    <div class="explorer-search">
      <MarketplaceSearchField
        id="explorer-search"
        :model-value="draft.q ?? ''"
        @update:model-value="draft.q = $event"
        label="Search audit events"
        placeholder="Search by subject name, ID, actor or event ID..."
        :max-length="255"
        compact
        @submit="apply"
      >
        <button
          v-if="draft.q"
          type="button"
          class="icon-button"
          aria-label="Clear search"
          @click="
            draft.q = '';
            apply();
          "
        >
          <X aria-hidden="true" />
        </button>
      </MarketplaceSearchField>
      <button type="button" class="button button-primary" @click="apply">Search</button>
    </div>
    <div class="primary-filters">
      <AppSelect
        id="explorer-subject"
        label="Subject type"
        :model-value="draft.subject_type ?? ''"
        :options="subjectOptions"
        size="compact"
        @update:model-value="filter('subject_type', $event as AuditSearch['subject_type'])"
      />
      <AppSelect
        id="explorer-actor"
        label="Actor"
        :model-value="draft.actor_kind ?? ''"
        :options="actorOptions"
        size="compact"
        @update:model-value="filter('actor_kind', $event as AuditSearch['actor_kind'])"
      />
      <AppSelect
        id="explorer-action"
        label="Action"
        :model-value="draft.operation ?? ''"
        :options="actionOptions"
        size="compact"
        @update:model-value="filter('operation', $event as AuditSearch['operation'])"
      />
      <AppSelect
        id="explorer-period"
        v-model="period"
        label="Date"
        :options="periods"
        size="compact"
        @update:model-value="if ($event !== 'custom') apply();"
      />
    </div>
    <form v-if="period === 'custom'" class="custom-range" @submit.prevent="apply">
      <label
        >From ({{ timezone }})<input v-model="customFrom" type="datetime-local" required /></label
      ><label
        >Until ({{ timezone }}, exclusive)<input
          v-model="customTo"
          type="datetime-local"
          required /></label
      ><button class="button button-secondary" type="submit">Apply range</button>
    </form>
    <div class="secondary-filters">
      <AppSelect
        id="explorer-data-domain"
        mode="tree"
        label="Data Domain"
        label-hidden
        :model-value="draft.data_domain_id ?? null"
        :options="dataDomains"
        searchable
        size="compact"
        @update:model-value="filter('data_domain_id', $event)"
      />
      <AppSelect
        id="explorer-application-domain"
        label="Application Domain"
        label-hidden
        :model-value="draft.application_domain_id ?? null"
        :options="applicationDomains"
        searchable
        size="compact"
        @update:model-value="filter('application_domain_id', $event)"
      />
      <AppSelect
        id="explorer-source"
        label="Source"
        label-hidden
        :model-value="draft.source ?? ''"
        :options="sourceOptions"
        size="compact"
        @update:model-value="filter('source', $event as AuditSearch['source'])"
      />
      <AppSelect
        id="explorer-outcome"
        label="Outcome"
        label-hidden
        :model-value="draft.outcome ?? ''"
        :options="outcomeOptions"
        size="compact"
        @update:model-value="filter('outcome', $event as AuditSearch['outcome'])"
      />
      <details class="identity-filters">
        <summary>More filters</summary>
        <form @submit.prevent="apply">
          <label
            >Data domain ID<input
              :value="draft.data_domain_id ?? ''"
              type="number"
              min="1"
              placeholder="All"
              @input="
                draft.data_domain_id = ($event.target as HTMLInputElement).value
                  ? Number(($event.target as HTMLInputElement).value)
                  : undefined
              "
          /></label>
          <label
            >Application domain ID<input
              :value="draft.application_domain_id ?? ''"
              type="number"
              min="1"
              placeholder="All"
              @input="
                draft.application_domain_id = ($event.target as HTMLInputElement).value
                  ? Number(($event.target as HTMLInputElement).value)
                  : undefined
              "
          /></label>

          <label
            >Subject ID<input
              v-model="draft.subject_id"
              :disabled="!draft.subject_type"
              maxlength="255"
              placeholder="Select a subject type first" /></label
          ><label
            >Actor ID<input
              v-model="draft.actor_id"
              :disabled="!draft.actor_kind"
              maxlength="64"
              placeholder="Select an actor type first" /></label
          ><button class="button button-secondary" type="submit">Apply identities</button>
        </form>
        <p class="muted">
          Domain suggestions show the first 100 domains; use exact IDs for other or deleted domains.
          Name search matches current catalogue and actor names within a bounded period. Deleted
          records remain searchable by ID. Historical names and protected field values are not
          searched. Dates use {{ timezone }}; exports retain UTC. Maximum range: 366 days.
        </p>
      </details>
      <button class="text-link clear-filters" type="button" @click="clear">
        <X aria-hidden="true" />Clear filters
      </button>
    </div>

    <section class="explorer-results" :aria-busy="loading" aria-labelledby="explorer-events-title">
      <header class="results-header">
        <div>
          <h4 id="explorer-events-title">Audit events</h4>
          <p aria-live="polite">
            {{
              page
                ? `${page.statistics.event_count.toLocaleString()} matching events`
                : loading
                  ? 'Loading matching events…'
                  : 'Results unavailable'
            }}
          </p>
        </div>
        <div class="view-switch" role="group" aria-label="Audit view">
          <button
            type="button"
            class="button button-secondary"
            :aria-pressed="view === 'timeline'"
            @click="view = 'timeline'"
          >
            <Activity aria-hidden="true" />Timeline</button
          ><button
            type="button"
            class="button button-secondary"
            :aria-pressed="view === 'table'"
            @click="view = 'table'"
          >
            <Table2 aria-hidden="true" />Table
          </button>
        </div>
      </header>
      <p v-if="loading" role="status" class="loading-state">Loading audit events and statistics…</p>
      <div v-if="error" role="alert" class="explorer-error">
        <p>{{ error }}</p>
        <button type="button" class="button button-secondary" @click="retry">Retry search</button>
      </div>
      <p v-if="page && !page.items.length" role="status" class="empty-state">
        No audit events match these filters. Try a broader date range, another subject or clear the
        filters.
      </p>
      <div
        v-if="page?.items.length && view === 'table'"
        class="table-scroll"
        tabindex="0"
        role="region"
        aria-label="Audit results table"
      >
        <table class="audit-table">
          <caption class="sr-only">
            Matching audit events, newest first. Times in
            {{
              timezone
            }}.
          </caption>
          <thead>
            <tr>
              <th scope="col">Date &amp; Time ↓</th>
              <th scope="col">Subject</th>
              <th scope="col">Change</th>
              <th scope="col">Actor</th>
              <th scope="col">Source</th>
              <th scope="col">Details</th>
            </tr>
          </thead>
          <tbody>
            <template v-for="event in page.items" :key="event.id"
              ><tr :class="{ 'is-expanded': expanded === event.id }">
                <td>
                  <button
                    type="button"
                    class="expand-control"
                    :aria-expanded="expanded === event.id"
                    :aria-controls="`event-details-${event.id}`"
                    :aria-label="`${expanded === event.id ? 'Collapse' : 'Expand'} audit event ${event.id}`"
                    @click="toggle(event.id)"
                  >
                    <ChevronDown v-if="expanded === event.id" aria-hidden="true" /><ChevronRight
                      v-else
                      aria-hidden="true"
                    /></button
                  ><time :datetime="event.timestamp">{{ timestamp(event.timestamp) }}</time>
                </td>
                <td>
                  <strong>{{ subjectHeading(event) }}</strong
                  ><small>{{ subjectDisplay(event) }}</small>
                </td>
                <td>
                  {{ changeLabel(event)
                  }}<small v-if="event.outcome && event.outcome !== 'success'">{{
                    outcomeLabels[event.outcome]
                  }}</small>
                </td>
                <td>{{ event.actor_label }}</td>
                <td>
                  <MarketplaceStatusBadge
                    :label="event.source ? sourceLabels[event.source] : 'Unknown'"
                  />
                </td>
                <td>
                  <button
                    type="button"
                    class="text-link"
                    :aria-expanded="expanded === event.id"
                    :aria-controls="`event-details-${event.id}`"
                    @click="toggle(event.id)"
                  >
                    {{ expanded === event.id ? 'Hide changes' : 'View changes' }}
                  </button>
                </td>
              </tr>
              <tr
                v-if="expanded === event.id"
                :id="`event-details-${event.id}`"
                class="expanded-row"
              >
                <td colspan="6">
                  <AuditChangeDetails :event="event" @subject="selectSubject" />
                </td></tr
            ></template>
          </tbody>
        </table>
      </div>
      <div v-if="page?.items.length && view === 'timeline'" class="audit-timeline">
        <section v-for="[day, events] in groups" :key="day">
          <h5>{{ day }}</h5>
          <article v-for="event in events" :key="event.id">
            <span class="timeline-marker"><SearchCheck aria-hidden="true" /></span>
            <div>
              <time :datetime="event.timestamp">{{ timestamp(event.timestamp) }}</time
              ><strong>{{ subjectHeading(event) }} · {{ subjectDisplay(event) }}</strong>
              <p>{{ changeLabel(event) }}</p>
              <p class="muted">
                {{ event.actor_label }} ·
                {{ event.source ? sourceLabels[event.source] : 'Unknown source' }} ·
                {{ event.outcome ? outcomeLabels[event.outcome] : 'Outcome not recorded' }}
              </p>
              <button
                type="button"
                class="text-link"
                :aria-expanded="expanded === event.id"
                :aria-controls="`timeline-details-${event.id}`"
                @click="toggle(event.id)"
              >
                {{ expanded === event.id ? 'Hide changes' : 'View changes' }}</button
              ><AuditChangeDetails
                v-if="expanded === event.id"
                :id="`timeline-details-${event.id}`"
                :event="event"
                @subject="selectSubject"
              />
            </div>
          </article>
        </section>
      </div>
      <nav v-if="page" class="explorer-pagination" aria-label="Audit event pages">
        <span>Page {{ index + 1 }} · {{ page.items.length }} events · newest first</span
        ><button
          type="button"
          class="button button-secondary"
          :disabled="!canPrevious || loading"
          @click="navigate('previous')"
        >
          Previous</button
        ><button
          type="button"
          class="button button-secondary"
          :disabled="!page.next_cursor || loading"
          @click="navigate('next')"
        >
          Next
        </button>
      </nav>
    </section>
  </section>
</template>

<style scoped src="./audit-explorer.css"></style>
