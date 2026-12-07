<script setup lang="ts">
import { computed } from 'vue';
import { Info } from '@lucide/vue';
import type { ScanScopeReportItem } from '../../services/generated/scan_scope_report_item';
import { operationNumber, operationTimestamp } from './operationHistory';
const props = defineProps<{ row: ScanScopeReportItem; path: string }>();
const received = computed(() =>
  Object.entries(props.row.received_by_type)
    .map(([kind, count]) => `${operationNumber(count)} ${kind}`)
    .join(', '),
);
</script>
<template>
  <section class="scope-timeline" :aria-label="`Processing timeline for ${path}`">
    <h4>Processing timeline · {{ path }}</h4>
    <div class="scope-timeline-content">
      <ol v-if="row.milestones.length">
        <li v-for="milestone in row.milestones" :key="milestone.key">
          <time :datetime="milestone.at">{{ operationTimestamp(milestone.at) }}</time>
          <div>
            {{ milestone.label }}
            <p v-if="milestone.key === 'discovery_last_received' && received">
              Received records: {{ received }}
            </p>
            <p v-if="milestone.key === 'last_saved'">
              {{ operationNumber(row.direct_counts.created) }} created,
              {{ operationNumber(row.direct_counts.updated) }} updated,
              {{ operationNumber(row.direct_counts.unchanged) }} unchanged (direct scope outcomes).
            </p>
          </div>
        </li>
      </ol>
      <p v-else>Not recorded. Phase milestones were not retained for this scope.</p>
      <aside v-if="row.explanation" class="scope-explanation">
        <Info :size="20" aria-hidden="true" />
        <div>
          <strong>{{
            row.origin === 'retained' ? 'Missing-asset check' : 'Historical evidence unavailable'
          }}</strong>
          <p>{{ row.explanation }}</p>
        </div>
      </aside>
    </div>
    <p class="scope-report-notes">
      Recorded checkpoints only; scopes may overlap. No individual-Asset logs or inferred
      remote-read timings.
    </p>
  </section>
</template>
