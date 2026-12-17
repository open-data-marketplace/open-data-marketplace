<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue';
import { X } from '@lucide/vue';
import ExternalAgentsPanel from './ExternalAgentsPanel.vue';
import BrandingPanel from './BrandingPanel.vue';
import SemanticServicesPanel from './SemanticServicesPanel.vue';
import ExternalApplicationsPanel from './ExternalApplicationsPanel.vue';
import DomainStatisticsPanel from './DomainStatisticsPanel.vue';
import DomainFeatureScopePanel from './DomainFeatureScopePanel.vue';
import AuditLogPanel from './AuditLogPanel.vue';
import AuditExplorerPanel from './AuditExplorerPanel.vue';
import McpLogPanel from './McpLogPanel.vue';
import SettingsOverviewPanel from './SettingsOverviewPanel.vue';
import { settingsSections } from './settingsSections';
import type { SettingsSection } from './settingsSections';
const emit = defineEmits<{ close: [] }>();
// Settings navigation asks the active workflow to preserve or explicitly discard its draft.
const section = ref<SettingsSection>('overview');
const dialog = ref<HTMLDialogElement | null>(null);
const brandingPanel = ref<InstanceType<typeof BrandingPanel> | null>(null);
const featureScopePanel = ref<InstanceType<typeof DomainFeatureScopePanel> | null>(null);
const applicationsPanel = ref<InstanceType<typeof ExternalApplicationsPanel> | null>(null);
const agentsPanel = ref<InstanceType<typeof ExternalAgentsPanel> | null>(null);
const busy = ref(false);
const agentEditing = ref(false);
const featureScopeBusy = ref(false);
function leaveSettings(action: () => void) {
  // Credential responses and active mutations must finish before the view is destroyed.
  if (busy.value || featureScopeBusy.value) return;
  if (section.value === 'agents' && agentsPanel.value) agentsPanel.value.runLeave(action);
  else if (section.value === 'applications' && applicationsPanel.value)
    applicationsPanel.value.runLeave(action);
  else if (section.value === 'branding' && brandingPanel.value)
    brandingPanel.value.runLeave(action);
  else if (section.value === 'feature-scope' && featureScopePanel.value)
    featureScopePanel.value.runLeave(action);
  else action();
}
function selectSection(value: SettingsSection) {
  // Selecting the current page never discards its form.
  if (value !== section.value)
    leaveSettings(() => {
      section.value = value;
    });
}
function close(event?: Event) {
  // Native Escape and the close button use the same checked transition.
  event?.preventDefault();
  leaveSettings(() => emit('close'));
}
const opener = document.activeElement as HTMLElement | null;
const previousOverflow = document.body.style.overflow;
onMounted(() => {
  dialog.value?.showModal();
  document.body.style.overflow = 'hidden';
});
onBeforeUnmount(() => {
  dialog.value?.close();
  document.body.style.overflow = previousOverflow;
  opener?.focus();
});
function containFocus(event: KeyboardEvent) {
  // Keep Tab navigation within settings, including the browser's first and last controls.
  if (event.key !== 'Tab' || !dialog.value) return;
  const controls = [
    ...dialog.value.querySelectorAll<HTMLElement>(
      'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), a[href], summary, [tabindex="0"]',
    ),
  ].filter((element) => element.getClientRects().length > 0);
  const first = controls[0];
  const last = controls[controls.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last?.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first?.focus();
  }
}
</script>

<template>
  <dialog
    ref="dialog"
    class="server-settings"
    :class="{
      'server-settings--branding': section === 'branding',
      'server-settings--feature-scope': section === 'feature-scope',
      'server-settings--editing': section === 'agents' && agentEditing,
    }"
    aria-labelledby="settings-title"
    @cancel="close"
    @keydown="containFocus"
  >
    <header class="settings-header">
      <div>
        <h2 id="settings-title">Settings</h2>
        <p>Manage your Marketplace configuration and tools.</p>
      </div>
      <button
        class="icon-button"
        type="button"
        aria-label="Close settings"
        autofocus
        :disabled="busy || featureScopeBusy"
        @click="close"
      >
        <X aria-hidden="true" />
      </button>
    </header>
    <div class="settings-layout">
      <aside class="settings-sidebar" aria-label="Settings navigation">
        <p class="settings-label">ADMINISTRATION</p>
        <button
          v-for="destination in settingsSections"
          :key="destination.key"
          class="settings-selected"
          type="button"
          :aria-current="section === destination.key ? 'page' : undefined"
          :disabled="busy || featureScopeBusy"
          @click="selectSection(destination.key)"
        >
          <component :is="destination.icon" aria-hidden="true" />
          <span>{{ destination.label }}</span>
        </button>
        <p class="settings-sidebar-note">
          Manage external access, monitor services and review changes.
        </p>
      </aside>
      <DomainFeatureScopePanel
        v-if="section === 'feature-scope'"
        ref="featureScopePanel"
        class="settings-content"
        @busy="featureScopeBusy = $event"
      />
      <SettingsOverviewPanel
        v-if="section === 'overview'"
        class="settings-content"
        @select="selectSection"
      />
      <BrandingPanel
        v-if="section === 'branding'"
        ref="brandingPanel"
        class="settings-content"
        @busy="busy = $event"
      />
      <ExternalApplicationsPanel
        v-if="section === 'applications'"
        ref="applicationsPanel"
        class="settings-content"
        @busy="busy = $event"
      />
      <AuditLogPanel v-if="section === 'audit'" class="settings-content" />
      <AuditExplorerPanel v-if="section === 'explorer'" class="settings-content" />
      <McpLogPanel v-if="section === 'mcp'" class="settings-content" />
      <DomainStatisticsPanel v-if="section === 'statistics'" class="settings-content" />
      <SemanticServicesPanel v-if="section === 'semantic'" class="settings-content" />
      <ExternalAgentsPanel
        v-if="section === 'agents'"
        ref="agentsPanel"
        class="settings-content"
        @busy="busy = $event"
        @editing="agentEditing = $event"
      />
    </div>
  </dialog>
</template>

<style scoped src="./settings-credentials.css"></style>
<style scoped>
/* Agent editing shares the stacked navigation's scroll area on narrow screens. */
@media (width <= 40rem) {
  .server-settings--editing .settings-layout {
    display: block;
  }
  .server-settings--editing .settings-content {
    overflow-y: visible;
  }
}
</style>
