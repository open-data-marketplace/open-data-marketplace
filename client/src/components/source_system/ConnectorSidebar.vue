<script setup lang="ts">
import { computed } from 'vue';
import { Check, Lightbulb } from '@lucide/vue';
import type { ConnectorConfiguration } from '../../services/generated/connector_configuration';
import ConnectorIcon from './ConnectorIcon.vue';
import { connectorPresentation } from './connectorPresentation';

const props = defineProps<{ configuration: ConnectorConfiguration; lineageSupported: boolean }>();
const presentation = computed(() => connectorPresentation(props.configuration));
const configurationOnly = computed(() => props.configuration.flow === 'configuration');
const features = computed(() =>
  configurationOnly.value
    ? ['Connection testing', 'Encrypted credential storage', 'Saved connection settings']
    : [
        'Metadata discovery',
        props.configuration.dataset_type === 'collection'
          ? 'Collection and field metadata'
          : 'Table and column metadata',
        ...(props.configuration.option_fields?.some(
          (field) => field.key === 'include_view_definitions',
        )
          ? ['Optional view definitions']
          : []),
        ...(props.configuration.option_fields?.some((field) => field.key === 'sampling')
          ? ['Optional bounded document sampling']
          : []),
        ...(props.lineageSupported ? ['Native lineage collection'] : []),
        'Automatic scanning',
      ],
);
</script>
<template>
  <aside class="connector-sidebar" aria-label="Connector guidance">
    <section class="connector-info" aria-labelledby="connector-sidebar-title">
      <header>
        <ConnectorIcon />
        <div>
          <h3 id="connector-sidebar-title">{{ configuration.name }}</h3>
          <p>{{ presentation.category }}</p>
        </div>
      </header>
      <p>{{ presentation.description }}</p>
      <dl v-if="configuration.code !== 'odbc'">
        <dt>
          Default port{{ configuration.protocol_label ? ` (${configuration.protocol_label})` : '' }}
        </dt>
        <dd>{{ configuration.default_port }}</dd>
      </dl>
      <h4>Supported features</h4>
      <ul class="connector-features">
        <li v-for="feature in features" :key="feature">
          <Check aria-hidden="true" />{{ feature }}
        </li>
      </ul>
    </section>
    <section class="connector-tips" aria-labelledby="connector-tips-title">
      <h3 id="connector-tips-title"><Lightbulb aria-hidden="true" /> Tips</h3>
      <ul>
        <li v-for="tip in presentation.tips" :key="tip">{{ tip }}</li>
        <li>Test the connection before creating the source system.</li>
        <li v-if="!configurationOnly">Automatic scans require the scheduler to be running.</li>
      </ul>
    </section>
  </aside>
</template>
<style scoped>
.connector-sidebar {
  display: grid;
  align-content: start;
  gap: var(--space-3);
  min-width: 0;
  font-size: var(--font-size-small);
  line-height: var(--line-height-body);
}
.connector-info,
.connector-tips {
  padding: var(--space-4);
  border-radius: var(--radius-card);
}
.connector-info {
  background: var(--status-info-bg);
}
.connector-info > p {
  margin: var(--space-4) 0;
}
.connector-tips {
  background: color-mix(in srgb, var(--entity-data-domain-primary) 8%, var(--bg-surface));
}
.connector-sidebar header,
.connector-tips h3 {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}
.connector-sidebar h3 {
  margin: 0;
  font-size: var(--font-size-body);
  color: var(--fg-primary);
}
.connector-sidebar header p {
  margin: var(--space-1) 0 0;
  color: var(--fg-secondary);
  font-size: var(--font-size-caption);
}
.connector-sidebar h4,
.connector-sidebar dl {
  margin: var(--space-3) 0 var(--space-2);
  font-size: var(--font-size-small);
}
.connector-sidebar dl {
  padding-top: var(--space-3);
  border-top: var(--border-width) solid var(--border-default);
}
.connector-sidebar dt {
  font-weight: var(--font-weight-semibold);
}
.connector-sidebar dd {
  margin: var(--space-1) 0 0;
}
.connector-sidebar ul {
  display: grid;
  gap: var(--space-1);
  margin: var(--space-3) 0 0;
  padding-left: var(--space-4);
}
.connector-sidebar .connector-features {
  padding: 0;
  margin-top: 0;
  list-style: none;
}
.connector-features li {
  display: flex;
  align-items: start;
  gap: var(--space-2);
}
.connector-sidebar svg:not(.connector-icon) {
  flex-shrink: 0;
  width: var(--icon-size-control);
  height: var(--icon-size-control);
}
.connector-features svg {
  color: var(--status-success);
}
</style>
