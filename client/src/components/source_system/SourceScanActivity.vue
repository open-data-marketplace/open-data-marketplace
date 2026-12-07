<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue';
import { getSourceScanProgress } from '../../services/sourceScanProgress';
import type { ScanActivity } from '../../services/generated/scan_activity';
import { formatExactDateTime } from '../../utils/relativeDateTime';

const props = defineProps<{ sourceId: number; runId: number; activities?: ScanActivity[] }>();
const recorded = ref<ScanActivity[] | null>(null);
const loading = ref(false);
const error = ref('');
let controller: AbortController | undefined;
async function load(event?: Event) {
  // Technical detail is secondary and lazy in history; the live dialog already has its journal.
  if (event && !(event.target as HTMLDetailsElement).open) return;
  if (props.activities || recorded.value || loading.value) return;
  controller = new AbortController();
  loading.value = true;
  error.value = '';
  try {
    const snapshot = await getSourceScanProgress(props.sourceId, props.runId, controller.signal);
    if (!controller.signal.aborted) recorded.value = snapshot.activities ?? [];
  } catch {
    if (!controller.signal.aborted)
      error.value = 'Technical activity is unavailable. Retry to read the scan journal.';
  } finally {
    loading.value = false;
  }
}
onBeforeUnmount(() => controller?.abort());
</script>

<template>
  <details class="source-scan-diagnostics" @toggle="load">
    <summary>Technical activity</summary>
    <p v-if="loading">Loading technical activity…</p>
    <p v-else-if="error" role="alert">
      {{ error }}
      <button type="button" class="button button-secondary" @click="load()">Retry</button>
    </p>
    <template v-else>
      <p v-if="!(activities ?? recorded)?.length">
        No technical activity was recorded for this scan.
      </p>
      <p v-else-if="((activities ?? recorded)?.[0]?.sequence ?? 0) > 1">
        Showing the most recent {{ (activities ?? recorded)?.length.toLocaleString() }}
        {{ (activities ?? recorded)?.length === 1 ? 'event' : 'events' }}.
      </p>
      <ol>
        <li v-for="entry in activities ?? recorded ?? []" :key="entry.sequence">
          <time :datetime="entry.at">{{ formatExactDateTime(entry.at) }}</time>
          <span
            ><strong v-if="entry.level && entry.level !== 'info'"
              >{{ entry.level === 'error' ? 'Error' : 'Warning' }}: </strong
            >{{ entry.message }}</span
          >
        </li>
      </ol>
    </template>
  </details>
</template>

<style scoped>
.source-scan-diagnostics {
  margin-top: var(--space-4);
  font-size: var(--font-size-caption);
}
.source-scan-diagnostics summary {
  min-height: var(--space-8);
  align-content: center;
  cursor: pointer;
}
.source-scan-diagnostics ol {
  padding: 0;
  list-style: none;
}
.source-scan-diagnostics li {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2) var(--space-3);
  padding-block: var(--space-2);
  border-bottom: var(--border-width) solid var(--border-subtle);
}
.source-scan-diagnostics time {
  flex: none;
  color: var(--fg-secondary);
}
</style>
