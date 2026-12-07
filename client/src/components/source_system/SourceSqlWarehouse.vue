<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue';
import { testSqlWarehouse, extractSqlWarehouse } from '../../services/sqlWarehouse';
import { getSourceSyncRun } from '../../services/sourceSystems';
import type { SourceSystemSyncRunRead } from '../../services/generated/source_system_sync_run_read';
import SourceSqlWarehouseOutcome from './SourceSqlWarehouseOutcome.vue';
const props = defineProps<{ systemId: number; enabled: boolean }>();
const busy = ref(false);
const message = ref('');
const run = ref<SourceSystemSyncRunRead | null>(null);
const controller = new AbortController();
let timer: ReturnType<typeof setTimeout> | undefined;
// Leaving settings stops local polling without cancelling a queued or running extraction.
onBeforeUnmount(() => {
  controller.abort();
  clearTimeout(timer);
});
async function test() {
  // Saved-connection testing returns only a sanitized accessibility result.
  busy.value = true;
  try {
    message.value = (await testSqlWarehouse(props.systemId, controller.signal)).message;
  } catch {
    if (!controller.signal.aborted)
      message.value = 'SQL warehouse test failed. Check saved settings and permissions.';
  } finally {
    busy.value = false;
  }
}
async function poll() {
  // The ordinary Source run endpoint reports SQL progress and independent phase outcomes.
  if (!run.value || controller.signal.aborted) return;
  try {
    run.value = await getSourceSyncRun(props.systemId, run.value.id, controller.signal);
    if (['queued', 'running'].includes(run.value.status)) timer = setTimeout(poll, 1500);
  } catch {
    if (!controller.signal.aborted)
      message.value = 'Could not refresh extraction status. View scan history for the result.';
  }
}
async function extract() {
  // Buttons submit work once; navigation never revokes the worker's Source lease.
  busy.value = true;
  try {
    run.value = await extractSqlWarehouse(props.systemId);
    message.value = 'SQL enrichment queued. You can leave this page.';
    await poll();
  } catch {
    message.value = 'Could not queue SQL enrichment. Check saved settings and permissions.';
  } finally {
    busy.value = false;
  }
}
</script>
<template>
  <section class="source-settings-section" aria-labelledby="source-sql-heading">
    <h3 id="source-sql-heading">Databricks SQL Warehouse enrichment</h3>
    <p>
      Enrich the existing Unity Catalog Assets with SQL metadata and governance. Uses the saved
      workspace, credential and warehouse. Lineage has its own independently run adapter.
    </p>
    <p v-if="!enabled">
      Enable SQL Warehouse enrichment in Edit source system → Optional settings.
    </p>
    <div class="source-header-buttons">
      <button
        type="button"
        class="button button-secondary"
        :disabled="!enabled || busy"
        @click="test"
      >
        Test SQL warehouse
      </button>
      <button
        type="button"
        class="button button-secondary"
        :disabled="!enabled || busy || (!!run && ['queued', 'running'].includes(run.status))"
        @click="extract"
      >
        Run SQL enrichment
      </button>
    </div>
    <p v-if="message" role="status">{{ message }}</p>
    <p v-if="run">Extraction #{{ run.id }} · {{ run.status }}</p>
    <SourceSqlWarehouseOutcome
      v-if="run?.sql_warehouse_result"
      :outcome="run.sql_warehouse_result"
    />
  </section>
</template>
