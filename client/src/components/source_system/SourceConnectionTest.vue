<script setup lang="ts">
import { CircleCheck, CircleAlert, LoaderCircle, PlugZap } from '@lucide/vue';
import { useId } from 'vue';
import type { ConnectionTestResult } from '../../services/sourceSystems';

defineProps<{
  disabled: boolean;
  testing: boolean;
  result: ConnectionTestResult | null;
  error: string;
  failure: string;
  connectorName?: string;
  savedConnection: boolean;
  guided?: boolean;
  compact?: boolean;
  unity?: boolean;
  catalogSelected?: boolean;
}>();
// Keep the sample catalog separate from saved connection settings.
const catalog = defineModel<string>('catalog', { default: '' });
// Each connection tester labels its optional sample field independently.
const catalogInputId = useId();
const emit = defineEmits<{ test: [] }>();
</script>
<template>
  <aside
    class="source-test"
    :class="{
      'source-test--guided': guided,
      'source-test--compact': compact,
      'source-test--unity': unity,
      'source-test--sample': unity && !catalogSelected,
    }"
    aria-label="Test connection"
  >
    <h4 v-if="!guided">Test connection</h4>
    <p v-if="!guided">Verify that the connection details are correct before saving.</p>
    <label v-if="unity && !catalogSelected" :for="catalogInputId" class="source-test-catalog">
      Catalog to sample (optional)
    </label>
    <input
      v-if="unity && !catalogSelected"
      :id="catalogInputId"
      v-model="catalog"
      class="source-test-catalog-input"
      type="text"
      maxlength="255"
      :disabled="testing"
    />
    <button
      type="button"
      class="secondary-button"
      :disabled="disabled || testing"
      @click="emit('test')"
    >
      <PlugZap v-if="compact" aria-hidden="true" />
      {{
        testing
          ? 'Testing connection...'
          : catalogSelected
            ? 'Test catalog metadata'
            : 'Test connection'
      }}
    </button>
    <div
      class="source-test-result"
      :class="{
        'source-test-result--success': result?.success,
        'source-test-result--error': error || (result && !result.success),
      }"
      role="status"
      aria-live="polite"
    >
      <LoaderCircle v-if="compact && testing" aria-hidden="true" />
      <CircleCheck v-else-if="compact && result?.success" aria-hidden="true" />
      <CircleAlert v-else-if="compact && (result || error)" aria-hidden="true" />
      <span v-else-if="compact" class="source-test-dot" aria-hidden="true" />
      <div>
        <template v-if="testing"><strong>Testing connection...</strong></template>
        <template v-else-if="result?.success">
          <strong>{{
            result.catalogs_visible === false
              ? 'Connected · no catalogs visible'
              : 'Connection successful'
          }}</strong>
          <span v-for="sample in result.metadata_samples" :key="sample.kind">
            {{ sample.kind === 'table' ? 'Table' : 'View' }} —
            {{
              sample.status === 'verified'
                ? 'Metadata verified for sample'
                : sample.status === 'limited'
                  ? 'Limited metadata'
                  : sample.status === 'access_denied'
                    ? 'Access denied while sampling'
                    : 'Unavailable in sample'
            }}
            <template v-if="sample.missing_fields?.length"
              >({{ sample.missing_fields.join(', ') }})</template
            >
          </span>
          <span v-if="result.server_version"
            >{{ connectorName || 'source system' }} {{ result.server_version }}</span
          >
          <span v-if="result.latency_ms != null"
            >Response time: {{ Math.round(result.latency_ms) }} ms</span
          >
        </template>
        <template v-else-if="result || error"
          ><strong>{{
            unity && result?.error_code === 'authentication_failed'
              ? 'Credential rejected'
              : unity && result?.error_code === 'permission_denied'
                ? 'Access denied'
                : 'Connection failed'
          }}</strong
          ><span>{{ error || failure }}</span></template
        >
        <template v-else-if="savedConnection"
          ><strong>Saved connection loaded</strong
          ><span
            >Unchanged settings can be reused. Test again to check availability.</span
          ></template
        >
        <template v-else
          ><strong>Not tested yet</strong><span>Test the connection before saving.</span></template
        >
      </div>
    </div>
  </aside>
</template>
<style scoped>
.source-test {
  min-width: 0;
  padding: var(--space-4);
  border-radius: var(--radius-md);
  background: var(--bg-canvas);
}
@media (max-width: 700px) {
  .source-test--unity.source-test--compact {
    flex-basis: 100%;
  }
}
.source-test-catalog {
  display: block;
  margin-bottom: var(--space-1);
}
.source-test-catalog-input {
  width: 100%;
  min-width: 0;
  margin-bottom: var(--space-3);
}
.source-test h4 {
  margin: 0;
  font-size: var(--font-size-small);
}
.source-test p {
  margin-block: var(--space-2) var(--space-4);
  color: var(--fg-secondary);
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.source-test-result {
  display: flex;
  align-items: start;
  gap: var(--space-2);
  min-height: calc(var(--space-6) * 3);
  margin-top: var(--space-4);
  padding: var(--space-3);
  border-radius: var(--radius-md);
  font-size: var(--font-size-caption);
  overflow-wrap: anywhere;
}
.source-test-result > div {
  display: grid;
  align-content: start;
  gap: var(--space-1);
}
.source-test-result--success {
  color: var(--status-success);
  background: var(--status-success-bg);
}
.source-test-result--error {
  color: var(--status-danger);
  background: var(--status-danger-bg);
}
.source-test--guided {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-3);
  padding: 0;
  background: transparent;
}
.source-test--guided .source-test-result {
  flex: 1;
  min-height: 0;
  margin: 0;
}
.source-test--compact {
  flex-wrap: nowrap;
  align-items: center;
}
.source-test--compact .source-test-result {
  padding: var(--space-2);
}
.source-test--compact .source-test-result > div {
  gap: 0;
}
.source-test--compact button {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  white-space: nowrap;
}
.source-test svg {
  flex-shrink: 0;
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.source-test-dot {
  width: var(--space-2);
  height: var(--space-2);
  flex-shrink: 0;
  border-radius: var(--radius-pill);
  margin-top: var(--space-1);
  background: var(--fg-muted);
}
/* Align standard-height controls without stretching them to a multiline result. */
.source-test--guided.source-test--sample {
  display: grid;
  grid-template-columns: minmax(0, 1fr) max-content minmax(0, 3fr);
  align-items: center;
  gap: var(--space-1) var(--space-3);
}
.source-test--guided.source-test--sample .source-test-catalog {
  grid-column: 1 / -1;
  margin: 0;
}
.source-test--guided.source-test--sample > :is(input, button, .source-test-result) {
  box-sizing: border-box;
  min-height: var(--form-control-height);
  height: auto;
  margin: 0;
}
.source-test--guided.source-test--sample .source-test-result {
  align-items: center;
}
.source-test--guided.source-test--sample > :is(input, button) {
  height: var(--form-control-height);
}
@media (max-width: 700px) {
  /* Stack controls when a readable result no longer fits alongside the input. */
  .source-test--guided.source-test--sample {
    grid-template-columns: minmax(0, 1fr);
    gap: var(--space-2);
  }
  .source-test--compact {
    flex-wrap: wrap;
  }
  .source-test--compact button {
    width: 100%;
    justify-content: center;
  }
  .source-test--compact .source-test-result {
    flex-basis: 100%;
  }
}
</style>
