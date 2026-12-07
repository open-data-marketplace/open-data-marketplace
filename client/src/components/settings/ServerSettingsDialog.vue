<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import { Bot, KeyRound, X } from '@lucide/vue';
import {
  configureExternalAgent,
  listAgentTools,
  listAgentInvocations,
  rotateExternalAgent,
  cleanupExternalAgents,
  deleteExternalAgent,
  expireExternalAgent,
  updateExternalAgentExpiry,
  createExternalAgent,
  listExternalAgents,
  revokeExternalAgent,
} from '../../services/externalAgents';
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
import AgentAuthorityFields from './AgentAuthorityFields.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { listDomains } from '../../services/domains';
import type { AgentConfiguration } from '../../services/generated/agent_configuration';
import type { AgentToolOption } from '../../services/generated/agent_tool_option';
import type { AgentInvocationRead } from '../../services/generated/agent_invocation_read';
import type { Domain } from '../../services/generated/domain';
import type { ExternalAgentTokenRead } from '../../services/generated/external_agent_token_read';

const emit = defineEmits<{ close: [] }>();
// Settings sections share the existing dialog while keeping their workflows independent.
const section = ref<SettingsSection>('overview');
const brandingPanel = ref<InstanceType<typeof BrandingPanel> | null>(null);
const featureScopePanel = ref<InstanceType<typeof DomainFeatureScopePanel> | null>(null);
const featureScopeBusy = ref(false);
const applicationsPanel = ref<InstanceType<typeof ExternalApplicationsPanel> | null>(null);
function leaveSettings(action: () => void) {
  // Each settings workflow owns its draft; closing or navigating must respect the active editor.
  if (featureScopeBusy.value) return;
  if (section.value === 'feature-scope' && featureScopePanel.value)
    featureScopePanel.value.runLeave(action);
  else if (section.value === 'branding' && brandingPanel.value)
    brandingPanel.value.runLeave(action);
  else if (section.value === 'applications' && applicationsPanel.value)
    applicationsPanel.value.runLeave(action);
  else void draft.run(action);
}
const dialog = ref<HTMLDialogElement | null>(null);
const agents = ref<ExternalAgentTokenRead[]>([]);
const loading = ref(true);
const busy = ref(false);
const error = ref('');
const inventoryError = ref('');
const secret = ref('');
const copied = ref(false);
const tokenPanel = ref<HTMLElement | null>(null);
const name = ref('');
const description = ref('');
const domains = ref<Domain[]>([]);
const tools = ref<AgentToolOption[]>([]);
const invocations = ref<AgentInvocationRead[]>([]);
const authority = ref<
  Pick<AgentConfiguration, 'domain_id' | 'domain_role' | 'enabled' | 'permissions'>
>({ domain_id: 0, domain_role: 'reader', enabled: true, permissions: [] });
const editingAgent = ref<number | null>(null);
const editedName = ref('');
const editedDescription = ref('');
const editedAuthority = ref({ ...authority.value });
const lifetime = ref('temporary');
const expiry = ref('');
// Use the shared discard decision for this editor, including Escape, navigation and browser reload.
const draft = useUnsavedChanges(
  () =>
    editingAgent.value === null
      ? {
          name: name.value,
          description: description.value,
          authority: authority.value,
          lifetime: lifetime.value,
          expiry: expiry.value,
        }
      : {
          id: editingAgent.value,
          name: editedName.value,
          description: editedDescription.value,
          authority: editedAuthority.value,
        },
  { ready: () => !loading.value, busy: () => busy.value },
);
const visibleAgents = computed(() =>
  editingAgent.value === null
    ? agents.value
    : agents.value.filter((agent) => agent.id === editingAgent.value),
);
function resetCreationDraft() {
  // A confirmed discard restores a clean creation form rather than retaining silently abandoned grants.
  name.value = '';
  description.value = '';
  authority.value = { domain_id: 0, domain_role: 'reader', enabled: true, permissions: [] };
  lifetime.value = 'temporary';
  expiry.value = '';
}
function selectSection(value: SettingsSection) {
  // Returning to the active section is a view action; leaving it must honor an explicit discard.
  if (value === section.value) return;
  leaveSettings(() => {
    secret.value = '';
    editingAgent.value = null;
    resetCreationDraft();
    section.value = value;
    draft.markSaved();
  });
}
function cancelAuthority() {
  // Cancel leaves the saved identity and its permissions untouched.
  void draft.run(() => {
    editingAgent.value = null;
    draft.markSaved();
  });
}
// Keep one lifecycle editor or confirmation open at a time.
type TokenAction = 'revoke' | 'expire' | 'delete' | 'rotate';
const pendingAction = ref<{ kind: TokenAction; id: number } | null>(null);
const cleanupConfirm = ref(false);
const editingExpiry = ref<number | null>(null);
const editedLifetime = ref('temporary');
const editedExpiry = ref('');
const message = ref('');
const now = ref(Date.now());
const inactiveCount = computed(
  () => agents.value.filter((agent) => status(agent) !== 'Active').length,
);
let expiryClock: ReturnType<typeof setInterval> | undefined;
let active = true;
const opener = document.activeElement as HTMLElement | null;
const previousOverflow = document.body.style.overflow;

onMounted(() => {
  // Native modal behavior keeps keyboard focus inside settings and isolates the page.
  dialog.value?.showModal();
  document.body.style.overflow = 'hidden';
  void load();
  // Refresh expiry labels while administrators leave the inventory open.
  expiryClock = setInterval(() => {
    now.value = Date.now();
  }, 1000);
});
onBeforeUnmount(() => {
  // Discard the one-time credential and restore the administrator's navigation context.
  active = false;
  clearInterval(expiryClock);
  secret.value = '';
  dialog.value?.close();
  document.body.style.overflow = previousOverflow;
  opener?.focus();
});
async function load() {
  // Keep failed loads distinct from an empty agent inventory.
  loading.value = true;
  error.value = '';
  try {
    const [records, domainOptions, toolOptions, audit] = await Promise.all([
      listExternalAgents(),
      listDomains(),
      listAgentTools(),
      listAgentInvocations(),
    ]);
    if (active) {
      agents.value = records;
      domains.value = domainOptions;
      tools.value = toolOptions;
      invocations.value = audit;
    }
  } catch {
    if (active) error.value = 'External agents could not be loaded. Please retry.';
  } finally {
    if (active) loading.value = false;
  }
}
async function generate() {
  // Generate only after the administrator has provided agent identity and lifetime.
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    const record = await createExternalAgent({
      ...authority.value,
      name: name.value,
      description: description.value,
      expires_at: lifetime.value === 'temporary' ? new Date(expiry.value).toISOString() : null,
    });
    if (!active) return;
    const { token, ...metadata } = record;
    secret.value = token;
    copied.value = false;
    agents.value.unshift(metadata);
    authority.value = { domain_id: 0, domain_role: 'reader', enabled: true, permissions: [] };
    name.value = '';
    description.value = '';
    expiry.value = '';
    draft.markSaved();
    // Bring the one-time credential into view after generation so it cannot be missed.
    await nextTick();
    if (active) tokenPanel.value?.focus();
  } catch (caught) {
    if (active)
      error.value = caught instanceof Error ? caught.message : 'Unable to generate token.';
  } finally {
    if (active) busy.value = false;
  }
}
function editAuthority(agent: ExternalAgentTokenRead) {
  // Configuration belongs to the stable identity and applies to every credential of that agent.
  if (busy.value) return;
  void draft.run(() => {
    message.value = '';
    resetCreationDraft();
    editingAgent.value = agent.id;
    editedName.value = agent.name;
    editedDescription.value = agent.description;
    editedAuthority.value = {
      domain_id: agent.domain_id ?? 0,
      domain_role: agent.domain_role,
      enabled: agent.enabled,
      permissions: [...agent.permissions],
    };
    draft.markSaved();
  });
}
async function saveAuthority(id: number) {
  // The server validates domain, role and grants again before persisting current authority.
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  try {
    await configureExternalAgent(id, {
      ...editedAuthority.value,
      name: editedName.value,
      description: editedDescription.value,
    });
    if (!active) return;
    agents.value = await listExternalAgents();
    editingAgent.value = null;
    draft.markSaved();
    message.value = 'Agent configuration saved. Permissions apply to every new invocation.';
  } catch (caught) {
    if (active)
      error.value = caught instanceof Error ? caught.message : 'Configuration could not be saved.';
  } finally {
    if (active) busy.value = false;
  }
}
function domainLabel(id: number | null): string {
  // Deleted or unassigned domains are shown as configuration work, never global access.
  return domains.value.find((domain) => domain.id === id)?.name ?? 'Domain required';
}
function requestAction(kind: TokenAction, id: number) {
  // Keep destructive choices local to the entry and explain the effect before confirmation.
  pendingAction.value = { kind, id };
  editingExpiry.value = null;
  cleanupConfirm.value = false;
}
async function refreshAgentInventory() {
  // A registry retry only reloads metadata; it never changes an agent credential.
  if (busy.value) return;
  busy.value = true;
  try {
    const records = await listExternalAgents();
    if (active) {
      agents.value = records;
      inventoryError.value = '';
    }
  } catch {
    if (active) inventoryError.value = 'Agent inventory could not be refreshed.';
  } finally {
    if (active) busy.value = false;
  }
}
async function manageToken(kind: TokenAction, id: number) {
  // Apply confirmed lifecycle changes and preserve the list when a request fails.
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  message.value = '';
  try {
    if (kind === 'rotate') {
      const record = await rotateExternalAgent(id);
      if (!active) return;
      const { token, ...metadata } = record;
      secret.value = token;
      copied.value = false;
      // Rotation returns the new credential ID and revokes the old one in the same write.
      agents.value = [
        metadata,
        ...agents.value.map((agent) =>
          agent.id === id ? { ...agent, revoked_at: metadata.created_at } : agent,
        ),
      ];
    } else if (kind === 'delete') {
      await deleteExternalAgent(id);
      if (active) agents.value = agents.value.filter((agent) => agent.id !== id);
    } else if (kind === 'expire') {
      const record = await expireExternalAgent(id);
      if (active) replaceAgent(record);
    } else {
      await revokeExternalAgent(id);
      const record = agents.value.find((agent) => agent.id === id);
      if (active && record) record.revoked_at = new Date().toISOString();
    }
    if (!active) return;
    now.value = Date.now();
    pendingAction.value = null;
    message.value =
      kind === 'rotate'
        ? 'Token rotated. The previous credential no longer works.'
        : kind === 'delete'
          ? 'Token entry deleted. Its credential no longer works.'
          : kind === 'expire'
            ? 'Token expired. Access has stopped.'
            : 'Token revoked. Access has stopped.';
    if (kind === 'rotate') {
      await nextTick();
      tokenPanel.value?.focus();
    }
  } catch (caught) {
    if (active)
      error.value =
        caught instanceof Error ? caught.message : 'Token could not be updated. Please retry.';
    return;
  } finally {
    if (active) busy.value = false;
  }
  if (active && kind === 'rotate') await refreshAgentInventory();
}
function replaceAgent(record: ExternalAgentTokenRead) {
  // Use server timestamps when applying a saved lifecycle change.
  agents.value = agents.value.map((agent) => (agent.id === record.id ? record : agent));
}
function startExpiryEdit(agent: ExternalAgentTokenRead) {
  // Translate the stored UTC expiry into the administrator's local date/time control.
  editingExpiry.value = agent.id;
  pendingAction.value = null;
  cleanupConfirm.value = false;
  editedLifetime.value = agent.expires_at ? 'temporary' : 'permanent';
  const value = agent.expires_at ? parseDate(agent.expires_at) : null;
  editedExpiry.value = value
    ? new Date(value.getTime() - value.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
    : '';
}
async function saveExpiry(id: number) {
  // Extending an active lifetime cannot resurrect a revoked or expired credential.
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  message.value = '';
  try {
    const record = await updateExternalAgentExpiry(id, {
      expires_at:
        editedLifetime.value === 'permanent' ? null : new Date(editedExpiry.value).toISOString(),
    });
    if (!active) return;
    replaceAgent(record);
    editingExpiry.value = null;
    message.value = 'Token expiry updated.';
  } catch (caught) {
    if (active)
      error.value =
        caught instanceof Error ? caught.message : 'Expiry could not be updated. Please retry.';
  } finally {
    if (active) busy.value = false;
  }
}
async function cleanup() {
  // The server chooses eligible entries at execution time and preserves active tokens.
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  message.value = '';
  try {
    const remaining = await cleanupExternalAgents();
    if (!active) return;
    agents.value = remaining;
    cleanupConfirm.value = false;
    message.value = 'Expired and revoked entries deleted. Active tokens were kept.';
  } catch (caught) {
    if (active)
      error.value = caught instanceof Error ? caught.message : 'Cleanup failed. Please retry.';
  } finally {
    if (active) busy.value = false;
  }
}
async function copy() {
  // Clipboard failures leave the selectable secret available for manual copying.
  try {
    await navigator.clipboard.writeText(secret.value);
    if (active) copied.value = true;
  } catch {
    if (active) error.value = 'Clipboard unavailable. Select and copy the token below.';
  }
}
function containFocus(event: KeyboardEvent) {
  // Keep Tab navigation within settings, including the browser's first and last controls.
  if (event.key !== 'Tab' || !dialog.value) return;
  const controls = [
    ...dialog.value.querySelectorAll<HTMLElement>(
      'button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex="0"]',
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
function close(event?: Event) {
  // Avoid losing a credential response while its creation is still in progress.
  event?.preventDefault();
  if (!busy.value) leaveSettings(() => emit('close'));
}
function status(agent: ExternalAgentTokenRead) {
  // Agent authority and credential lifetime must both remain active.
  if (agent.revoked_at) return 'Revoked';
  if (agent.expires_at && parseDate(agent.expires_at).getTime() <= now.value) return 'Expired';
  if (!agent.enabled) return agent.domain_id ? 'Disabled' : 'Configuration required';
  return 'Active';
}
function parseDate(value: string) {
  // Accept UTC database timestamps and explicit timezone offsets from API responses.
  return new Date(/(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`);
}
function date(value: string) {
  // Show each administrator the expiry in their own local timezone.
  return parseDate(value).toLocaleString();
}
</script>

<template>
  <dialog
    ref="dialog"
    class="server-settings"
    :class="{
      'server-settings--editing': editingAgent !== null,
      'server-settings--branding': section === 'branding',
      'server-settings--feature-scope': section === 'feature-scope',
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
    <div v-if="message" role="status" aria-live="polite" class="settings-feedback-toast">
      {{ message
      }}<button
        type="button"
        class="icon-button"
        aria-label="Dismiss success message"
        @click="message = ''"
      >
        <X aria-hidden="true" />
      </button>
    </div>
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
      <section
        v-show="section === 'agents'"
        class="settings-content"
        :class="{ 'settings-content--editing': editingAgent !== null }"
        aria-labelledby="external-agents-title"
      >
        <div v-if="editingAgent === null" class="settings-intro">
          <span class="settings-icon"><KeyRound aria-hidden="true" /></span>
          <div>
            <h3 id="external-agents-title">External agents</h3>
            <p>Manage external-agent access, allowed tools and token lifetimes.</p>
          </div>
        </div>
        <div v-if="editingAgent === null" class="settings-tab">
          <KeyRound aria-hidden="true" /> Access and credentials
        </div>
        <p v-if="error" role="alert" class="settings-error">{{ error }}</p>
        <section
          v-if="secret"
          ref="tokenPanel"
          tabindex="-1"
          class="settings-secret"
          aria-labelledby="token-ready-title"
        >
          <h4 id="token-ready-title">Your token is ready</h4>
          <p>Copy this token now. It will not be shown again.</p>
          <code tabindex="0">{{ secret }}</code>
          <div class="settings-actions">
            <button class="button button-secondary" type="button" @click="copy">
              {{ copied ? 'Copied' : 'Copy token' }}</button
            ><button class="text-link" type="button" @click="secret = ''">Dismiss token</button>
          </div>
        </section>
        <form
          v-if="editingAgent === null"
          class="settings-card"
          :aria-busy="busy"
          @submit.prevent="generate"
        >
          <header>
            <h4>Connect an external agent</h4>
            <p>Generate a token to let an external agent call Marketplace MCP services.</p>
          </header>
          <div class="settings-fields">
            <div class="settings-permissions">
              <KeyRound aria-hidden="true" />
              <p>
                Each agent has its own domain, role and allowed tools. Issuing a token grants no
                administrator permissions. New tools remain denied until explicitly selected.
              </p>
            </div>
            <label for="agent-name"
              >Agent name<input
                id="agent-name"
                v-model="name"
                required
                maxlength="255"
                :disabled="busy"
                placeholder="e.g. Catalogue assistant"
            /></label>
            <label for="agent-description"
              >Description<textarea
                id="agent-description"
                v-model="description"
                required
                maxlength="4000"
                :disabled="busy"
                rows="2"
                placeholder="What will this agent do?"
              />
            </label>
            <AgentAuthorityFields
              v-model="authority"
              :domains="domains"
              :tools="tools"
              prefix="agent"
              :disabled="busy || loading"
            />
            <div class="settings-row">
              <label for="agent-lifetime"
                >Token lifetime<select id="agent-lifetime" v-model="lifetime" :disabled="busy">
                  <option value="temporary">Temporary</option>
                  <option value="permanent">Permanent</option>
                </select></label
              ><label v-if="lifetime === 'temporary'" for="agent-expiry"
                >Expires at (local time)<input
                  id="agent-expiry"
                  v-model="expiry"
                  type="datetime-local"
                  required
                  :disabled="busy"
              /></label>
            </div>
            <p class="settings-hint">
              {{
                lifetime === 'permanent'
                  ? 'Permanent tokens remain active until revoked.'
                  : 'Temporary tokens stop working automatically at the selected time.'
              }}
            </p>
          </div>
          <footer>
            <span class="settings-hint">The full token is displayed only once.</span
            ><button
              class="button button-primary"
              type="submit"
              :disabled="busy || loading || !!secret"
            >
              {{ busy ? 'Saving…' : 'Generate token' }}
            </button>
          </footer>
        </form>
        <section
          class="settings-inventory"
          :aria-labelledby="
            editingAgent === null ? 'agent-inventory-title' : 'external-agents-title'
          "
        >
          <div v-if="editingAgent === null" class="settings-inventory-heading">
            <h4 id="agent-inventory-title">Agent inventory</h4>
            <span class="settings-hint">{{ agents.length }} configured</span>
            <button
              class="button button-secondary"
              type="button"
              :disabled="busy || loading || !inactiveCount"
              @click="
                cleanupConfirm = true;
                pendingAction = null;
                editingExpiry = null;
              "
            >
              Clean up inactive entries
            </button>
          </div>

          <div
            v-if="cleanupConfirm"
            class="settings-confirmation"
            role="group"
            aria-label="Confirm cleanup"
          >
            <p>Delete all expired and revoked entries? Active tokens will be kept.</p>
            <div class="settings-actions">
              <button
                class="button button-secondary"
                type="button"
                :disabled="busy"
                @click="cleanupConfirm = false"
              >
                Cancel</button
              ><button class="button button-danger" type="button" :disabled="busy" @click="cleanup">
                Confirm cleanup
              </button>
            </div>
          </div>
          <div v-if="inventoryError">
            <p role="alert" class="settings-error">{{ inventoryError }}</p>
            <button
              class="button button-secondary"
              type="button"
              :disabled="busy"
              @click="refreshAgentInventory"
            >
              Retry inventory refresh
            </button>
          </div>
          <p v-if="loading" role="status">Loading external agents…</p>
          <button
            v-else-if="error && !agents.length"
            class="button button-secondary"
            type="button"
            @click="load"
          >
            Retry loading agents
          </button>
          <div v-else-if="!agents.length" class="settings-empty">
            <Bot aria-hidden="true" />
            <p>No external agents yet. Generate a token to connect your first agent.</p>
          </div>
          <article
            v-for="agent in visibleAgents"
            :key="agent.id"
            class="settings-agent"
            :class="{ 'settings-agent--editing': editingAgent === agent.id }"
          >
            <form
              v-if="editingAgent === agent.id"
              :id="`agent-configuration-${agent.id}`"
              class="settings-configuration"
              :aria-busy="busy"
              @submit.prevent="saveAuthority(agent.id)"
            >
              <header class="settings-editor-heading">
                <h3 id="external-agents-title">External agent · {{ agent.name }}</h3>
                <details class="agent-identity-details">
                  <summary>Edit name and description</summary>
                  <label :for="`edit-name-${agent.id}`"
                    >Agent name<input
                      :id="`edit-name-${agent.id}`"
                      v-model="editedName"
                      required
                      maxlength="255"
                      :disabled="busy"
                  /></label>
                  <label :for="`edit-description-${agent.id}`"
                    >Description<textarea
                      :id="`edit-description-${agent.id}`"
                      v-model="editedDescription"
                      required
                      maxlength="4000"
                      :disabled="busy"
                    />
                  </label>
                </details>
              </header>
              <AgentAuthorityFields
                v-model="editedAuthority"
                :domains="domains"
                :tools="tools"
                :prefix="`edit-${agent.id}`"
                :disabled="busy"
              />
            </form>
            <div v-if="editingAgent === null">
              <h5>
                {{ agent.name }} <span class="settings-status">{{ status(agent) }}</span>
              </h5>
              <p>{{ agent.description }}</p>
              <p class="settings-hint">
                {{ domainLabel(agent.domain_id) }} · {{ agent.domain_role.replace(/_/g, ' ') }} ·
                {{ agent.permissions.length }} allowed tools · Agent
                {{ agent.agent_id ?? 'unconfigured' }}
              </p>
              <p class="settings-hint">
                <code>{{ agent.token_prefix }}…</code> ·
                {{ agent.expires_at ? `Expires ${date(agent.expires_at)}` : 'Permanent' }}
              </p>
            </div>
            <div
              v-if="editingAgent === null"
              class="settings-actions"
              :aria-label="`Manage ${agent.name}`"
            >
              <button
                class="text-link"
                type="button"
                :disabled="busy"
                @click="editAuthority(agent)"
              >
                Configure access
              </button>
              <button
                v-if="status(agent) === 'Active'"
                class="text-link"
                type="button"
                :disabled="busy"
                @click="requestAction('rotate', agent.id)"
              >
                Rotate token
              </button>
              <template v-if="pendingAction?.id === agent.id">
                <span>{{
                  pendingAction.kind === 'rotate'
                    ? 'Replace this credential? The old token will stop working immediately.'
                    : pendingAction.kind === 'delete'
                      ? 'Delete this entry permanently? Its token will stop working.'
                      : pendingAction.kind === 'expire'
                        ? 'Expire this token now and stop access?'
                        : 'Revoke access?'
                }}</span>
                <button
                  class="button button-secondary"
                  type="button"
                  :disabled="busy"
                  @click="pendingAction = null"
                >
                  Cancel
                </button>
                <button
                  class="button button-danger"
                  type="button"
                  :disabled="busy"
                  @click="manageToken(pendingAction.kind, agent.id)"
                >
                  {{
                    pendingAction.kind === 'rotate'
                      ? 'Confirm rotation'
                      : pendingAction.kind === 'delete'
                        ? 'Confirm delete'
                        : pendingAction.kind === 'expire'
                          ? 'Confirm expire'
                          : 'Confirm revoke'
                  }}
                </button>
              </template>
              <template v-else>
                <template v-if="status(agent) === 'Active'">
                  <button
                    class="text-link"
                    type="button"
                    :disabled="busy"
                    @click="startExpiryEdit(agent)"
                  >
                    Change expiry
                  </button>
                  <button
                    class="text-link"
                    type="button"
                    :disabled="busy"
                    @click="requestAction('expire', agent.id)"
                  >
                    Expire now
                  </button>
                  <button
                    class="text-link"
                    type="button"
                    :disabled="busy"
                    @click="requestAction('revoke', agent.id)"
                  >
                    Revoke
                  </button>
                </template>
                <button
                  class="text-link"
                  type="button"
                  :disabled="busy"
                  @click="requestAction('delete', agent.id)"
                >
                  Delete entry
                </button>
              </template>
            </div>
            <form
              v-if="editingExpiry === agent.id"
              class="settings-expiry-editor"
              :aria-label="`Change expiry for ${agent.name}`"
              @submit.prevent="saveExpiry(agent.id)"
            >
              <div class="settings-row">
                <label :for="`edit-lifetime-${agent.id}`"
                  >Token lifetime<select
                    :id="`edit-lifetime-${agent.id}`"
                    v-model="editedLifetime"
                    :disabled="busy"
                  >
                    <option value="temporary">Temporary</option>
                    <option value="permanent">Permanent</option>
                  </select></label
                >
                <label v-if="editedLifetime === 'temporary'" :for="`edit-expiry-${agent.id}`"
                  >Expires at (local time)<input
                    :id="`edit-expiry-${agent.id}`"
                    v-model="editedExpiry"
                    type="datetime-local"
                    required
                    :disabled="busy"
                /></label>
              </div>
              <p class="settings-hint">
                Only active tokens can change expiry. Inactive tokens need a new credential.
              </p>
              <div class="settings-actions">
                <button
                  class="button button-secondary"
                  type="button"
                  :disabled="busy"
                  @click="editingExpiry = null"
                >
                  Cancel</button
                ><button class="button button-primary" type="submit" :disabled="busy">
                  Save expiry
                </button>
              </div>
            </form>
          </article>
        </section>
        <p v-if="editingAgent === null" class="settings-hint">
          Use <code>Authorization: Bearer &lt;token&gt;</code> when connecting to the Marketplace
          MCP endpoint.
        </p>
        <details v-if="editingAgent === null" class="settings-audit">
          <summary>Recent agent activity</summary>
          <p v-if="!invocations.length" class="settings-hint">No recorded agent invocations yet.</p>
          <ul v-else>
            <li v-for="invocation in invocations" :key="invocation.id">
              {{ invocation.agent_name }} · {{ invocation.tool_name
              }}{{ invocation.action ? '.' + invocation.action : '' }} · {{ invocation.outcome }} ·
              {{ date(invocation.created_at) }} · {{ invocation.correlation_id }}
            </li>
          </ul>
        </details>
      </section>
    </div>
    <footer v-if="editingAgent !== null" class="settings-actions settings-editor-footer">
      <button
        class="button button-secondary"
        type="button"
        :disabled="busy"
        @click="cancelAuthority"
      >
        Cancel</button
      ><button
        class="button button-primary"
        type="submit"
        :form="`agent-configuration-${editingAgent}`"
        :disabled="busy"
      >
        {{ busy ? 'Saving…' : 'Save changes' }}
      </button>
    </footer>
  </dialog>
</template>

<style scoped src="./settings-credentials.css"></style>
