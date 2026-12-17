<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import { KeyRound } from '@lucide/vue';
import AgentAuthorityFields from './AgentAuthorityFields.vue';
import MarketplaceConfirmationDialog from '../shared/MarketplaceConfirmationDialog.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { listDomains } from '../../services/domains';
import type { Domain } from '../../services/generated/domain';
import type { AgentConfiguration } from '../../services/generated/agent_configuration';
import type { ExternalAgentRead } from '../../services/generated/external_agent_read';
import type { ExternalAgentTokenRead } from '../../services/generated/external_agent_token_read';
import type { AgentInvocationRead } from '../../services/generated/agent_invocation_read';
import type { AgentToolOption } from '../../services/generated/agent_tool_option';
import {
  listAgentRegistrations,
  registerExternalAgent,
  updateAgentRegistration,
  archiveAgentRegistration,
  generateRegisteredAgentCredential,
  listAgentTools,
  rotateExternalAgent,
  revokeExternalAgent,
  expireExternalAgent,
  deleteExternalAgent,
  updateExternalAgentExpiry,
  cleanupExternalAgents,
  listAgentInvocations,
} from '../../services/externalAgents';

const emit = defineEmits<{ busy: [value: boolean]; editing: [value: boolean] }>();
// One draft belongs to a stable identity; credentials never become an authority editor.
const records = ref<ExternalAgentRead[]>([]);
const domains = ref<Domain[]>([]);
const tools = ref<AgentToolOption[]>([]);
const invocations = ref<AgentInvocationRead[]>([]);
const auditError = ref('');
const loading = ref(true);
const inventoryLoaded = ref(false);
const busy = ref(false);
const error = ref('');
const message = ref('');
const editing = ref<number | null>(null);
function emptyDraft(): AgentConfiguration {
  // Every new role starts with zero selected grants, including publication capabilities.
  return {
    name: '',
    description: '',
    domain_id: 0,
    domain_role: 'reader',
    enabled: true,
    permissions: [],
  };
}
const form = ref<AgentConfiguration>(emptyDraft());
const tokenTarget = ref<number | null>(null);
const expiryTarget = ref<number | null>(null);
const lifetime = ref('temporary');
const expiry = ref('');
const secret = ref('');
const secretPanel = ref<HTMLElement | null>(null);
const formHeading = ref<HTMLElement | null>(null);
const lifetimeInput = ref<HTMLSelectElement | null>(null);
const copied = ref(false);
const now = ref(Date.now());
type Decision = {
  kind: 'archive' | 'rotate' | 'revoke' | 'expire' | 'delete' | 'cleanup';
  id: number;
};
const pending = ref<Decision | null>(null);
const confirmationLabel = computed(() => {
  // Name the pending lifecycle decision so the final action is clear to the administrator.
  const labels = {
    archive: 'Confirm archive',
    rotate: 'Confirm rotation',
    revoke: 'Confirm revocation',
    expire: 'Confirm expiry',
    delete: 'Confirm deletion',
    cleanup: 'Confirm cleanup',
  };
  return pending.value ? labels[pending.value.kind] : 'Confirm change';
});
const draft = useUnsavedChanges(
  () => ({
    editing: editing.value,
    form: form.value,
    tokenTarget: tokenTarget.value,
    expiryTarget: expiryTarget.value,
    lifetime: lifetime.value,
    expiry: expiry.value,
  }),
  { ready: () => inventoryLoaded.value, busy: () => busy.value },
);
let active = true;
let clock: ReturnType<typeof setInterval> | undefined;
watch(busy, (value) => emit('busy', value), { flush: 'sync' });
watch(editing, (value) => emit('editing', value !== null), { flush: 'sync', immediate: true });
function runLeave(action: () => void) {
  // Closing Settings and changing sections share the same explicit discard decision.
  void draft.run(action);
}
defineExpose({ runLeave });
onMounted(() => {
  void load();
  void loadAudit();
  clock = setInterval(() => {
    now.value = Date.now();
  }, 1000);
});
onBeforeUnmount(() => {
  // One-time secrets never survive leaving this panel or enter persisted browser state.
  active = false;
  clearInterval(clock);
  secret.value = '';
});
async function loadAudit() {
  // Audit availability is independent of registration; failure never means empty history.
  auditError.value = '';
  try {
    const result = await listAgentInvocations();
    if (active) invocations.value = result;
  } catch {
    if (active) auditError.value = 'Recent agent activity could not be loaded.';
  }
}
async function load() {
  // A failed catalogue or inventory is an error, never a successful empty registration list.
  loading.value = true;
  error.value = '';
  try {
    const [agents, choices, catalogue] = await Promise.all([
      listAgentRegistrations(),
      listDomains(),
      listAgentTools(),
    ]);
    if (!active) return;
    records.value = agents;
    domains.value = choices;
    tools.value = catalogue;
    inventoryLoaded.value = true;
  } catch (caught) {
    if (active)
      error.value =
        caught instanceof Error ? caught.message : 'External agents could not be loaded.';
  } finally {
    if (active) loading.value = false;
  }
}
async function perform(operation: () => Promise<void>) {
  // Serialize mutations and keep rejected form values available for correction.
  if (busy.value) return;
  busy.value = true;
  error.value = '';
  message.value = '';
  try {
    await operation();
  } catch (caught) {
    if (active)
      error.value = caught instanceof Error ? caught.message : 'The change could not be saved.';
  } finally {
    if (active) busy.value = false;
  }
}
async function save() {
  // Selecting a role or saving an incomplete dependency set never silently enables another grant.
  await perform(async () => {
    const record =
      editing.value === null
        ? await registerExternalAgent(form.value)
        : await updateAgentRegistration(editing.value, form.value);
    if (!active) return;
    records.value = [record, ...records.value.filter((item) => item.id !== record.id)];
    editing.value = null;
    form.value = emptyDraft();
    draft.markSaved();
    message.value = 'Agent registration saved. Credentials are managed separately.';
  });
}
function edit(record: ExternalAgentRead) {
  // Copy every saved grant exactly, even when a prerequisite or role is currently missing.
  void draft.run(() => {
    editing.value = record.id;
    form.value = {
      name: record.name,
      description: record.description,
      domain_id: record.domain_id ?? 0,
      domain_role: record.domain_role,
      enabled: record.enabled,
      permissions: [...record.permissions],
    };
    tokenTarget.value = expiryTarget.value = null;
    draft.markSaved();
    secret.value = '';
    void nextTick(() => formHeading.value?.focus());
  });
}
function cancel() {
  // Discard restores the creation defaults without changing the saved identity.
  void draft.run(() => {
    editing.value = null;
    form.value = emptyDraft();
    tokenTarget.value = expiryTarget.value = null;
    expiry.value = '';
    draft.markSaved();
  });
}
function chooseCredential(agentId: number, token?: ExternalAgentTokenRead) {
  // Lifetime changes and issuance have their own explicit form, separate from registration.
  void draft.run(() => {
    editing.value = null;
    form.value = emptyDraft();
    tokenTarget.value = token ? null : agentId;
    expiryTarget.value = token?.id ?? null;
    lifetime.value = token && !token.expires_at ? 'permanent' : 'temporary';
    expiry.value = '';
    draft.markSaved();
    void nextTick(() => lifetimeInput.value?.focus());
  });
}
async function credential() {
  // Capture the secret before refreshing inventory so a failed refresh cannot lose an issued credential.
  await perform(async () => {
    const data = {
      expires_at: lifetime.value === 'temporary' ? new Date(expiry.value).toISOString() : null,
    };
    if (expiryTarget.value !== null) await updateExternalAgentExpiry(expiryTarget.value, data);
    else if (tokenTarget.value !== null) {
      const result = await generateRegisteredAgentCredential(tokenTarget.value, data);
      if (!active) return;
      secret.value = result.token;
      copied.value = false;
    }
    if (!active) return;
    tokenTarget.value = expiryTarget.value = null;
    expiry.value = '';
    draft.markSaved();
    records.value = await listAgentRegistrations();
    await nextTick();
    secretPanel.value?.focus();
  });
}
async function decide(accepted: boolean) {
  // Destructive credential actions always require the administrator's specific decision.
  const decision = pending.value;
  pending.value = null;
  if (!accepted || !decision) return;
  await perform(async () => {
    if (decision.kind === 'archive') await archiveAgentRegistration(decision.id);
    else if (decision.kind === 'rotate') {
      const result = await rotateExternalAgent(decision.id);
      if (!active) return;
      secret.value = result.token;
      copied.value = false;
    } else if (decision.kind === 'revoke') await revokeExternalAgent(decision.id);
    else if (decision.kind === 'expire') await expireExternalAgent(decision.id);
    else if (decision.kind === 'cleanup') await cleanupExternalAgents();
    else await deleteExternalAgent(decision.id);
    if (!active) return;
    records.value = await listAgentRegistrations();
    message.value =
      decision.kind === 'cleanup'
        ? 'Expired and revoked entries deleted. Active credentials and registrations were kept.'
        : 'Credential or registration updated.';
    await nextTick();
    if (secret.value) secretPanel.value?.focus();
  });
}
async function copy() {
  // Failed clipboard access leaves the selectable secret visible for manual copying.
  try {
    await navigator.clipboard.writeText(secret.value);
    copied.value = true;
  } catch {
    error.value = 'Select and copy the token; clipboard access is unavailable.';
  }
}
function status(token: ExternalAgentTokenRead) {
  // The token may remain in history after its ability to authenticate has ended.
  return token.revoked_at
    ? 'Revoked'
    : token.expires_at &&
        new Date(
          /(?:Z|[+-]\d\d:\d\d)$/.test(token.expires_at) ? token.expires_at : `${token.expires_at}Z`,
        ).getTime() <= now.value
      ? 'Expired'
      : 'Active';
}
</script>

<template>
  <section
    aria-label="External agents"
    :class="{
      'settings-content--editing': editing !== null,
      'settings-agent--editing': editing !== null,
    }"
  >
    <div v-if="editing === null" class="settings-intro">
      <span class="settings-icon"><KeyRound aria-hidden="true" /></span>
      <div>
        <h3 id="external-agents-title">External agents</h3>
        <p>Register agents, configure MCP access, and manage credentials.</p>
      </div>
    </div>
    <p v-if="error" role="alert" class="settings-error">
      {{ error }} <button type="button" class="text-link" @click="load">Retry inventory</button>
    </p>
    <p v-if="message" role="status">{{ message }}</p>
    <section
      v-if="secret"
      ref="secretPanel"
      tabindex="-1"
      class="settings-secret"
      aria-label="New agent credential"
    >
      <h4>Your token is ready</h4>
      <p>Copy this token now. It will not be shown again.</p>
      <code tabindex="0">{{ secret }}</code>
      <div class="settings-actions">
        <button type="button" class="button button-secondary" @click="copy">
          {{ copied ? 'Copied' : 'Copy token' }}</button
        ><button type="button" class="text-link" @click="secret = ''">Dismiss token</button>
      </div>
    </section>
    <p v-if="loading" role="status">Loading external agents…</p>
    <form
      v-else-if="inventoryLoaded"
      class="settings-card agent-form settings-configuration"
      aria-labelledby="agent-form-title"
      :aria-busy="busy"
      @submit.prevent="save"
    >
      <h4 id="agent-form-title" ref="formHeading" tabindex="-1">
        {{ editing === null ? 'Register an external agent' : `External agent · ${form.name}` }}
      </h4>
      <p v-if="editing === null">
        Register identity first, then generate credentials. New agents have no permissions. Global
        reads remain separate from assigned-domain operations.
      </p>
      <details class="agent-identity-details" :open="editing === null">
        <summary>Agent identity</summary>
        <label for="registered-agent-name"
          >Agent name<input
            id="registered-agent-name"
            v-model="form.name"
            required
            maxlength="255"
            :disabled="busy"
        /></label>
        <label for="registered-agent-description"
          >Description<textarea
            id="registered-agent-description"
            v-model="form.description"
            required
            maxlength="4000"
            :disabled="busy"
          />
        </label>
      </details>
      <AgentAuthorityFields
        :model-value="form"
        :domains="domains"
        :tools="tools"
        prefix="registered-agent"
        :disabled="busy"
        @update:model-value="form = { ...form, ...$event }"
      />
      <div class="settings-actions agent-form-actions">
        <button type="button" class="button button-secondary" :disabled="busy" @click="cancel">
          Cancel</button
        ><button type="submit" class="button button-primary" :disabled="busy || !tools.length">
          {{ busy ? 'Saving…' : editing === null ? 'Register agent' : 'Save changes' }}
        </button>
      </div>
    </form>
    <template v-if="!loading && inventoryLoaded && editing === null">
      <h4>Registered agents</h4>
      <p v-if="!records.length">No external agents yet.</p>
      <article
        v-for="agent in records"
        :key="agent.id"
        class="settings-card agent-registration"
        :aria-label="agent.name"
      >
        <h4>{{ agent.name }}</h4>
        <p>{{ agent.description }}</p>
        <p>
          {{ agent.enabled ? 'Enabled' : 'Disabled' }} ·
          {{
            domains.find((item) => item.id === agent.domain_id)?.name ?? 'Configuration required'
          }}
          · {{ agent.domain_role }} · {{ agent.permissions.length }} permissions
        </p>
        <div class="settings-actions">
          <button type="button" class="text-link" :disabled="busy" @click="edit(agent)">
            Configure access</button
          ><button
            type="button"
            class="button button-secondary"
            :disabled="busy"
            @click="chooseCredential(agent.id)"
          >
            Generate credential</button
          ><button
            type="button"
            class="text-link"
            :disabled="busy"
            @click="pending = { kind: 'archive', id: agent.id }"
          >
            Archive agent
          </button>
        </div>
        <p v-if="!(agent.tokens ?? []).length">No credentials issued.</p>
        <ul class="agent-credentials">
          <li v-for="token in agent.tokens" :key="token.id">
            <code>{{ token.token_prefix }}…</code> · {{ status(token) }} ·
            {{ token.expires_at ? `Expires ${token.expires_at} UTC` : 'Permanent' }}
            <div class="settings-actions">
              <template v-if="status(token) === 'Active'"
                ><button
                  type="button"
                  class="text-link"
                  :disabled="busy"
                  @click="chooseCredential(agent.id, token)"
                >
                  Change expiry</button
                ><button
                  v-for="kind in ['rotate', 'revoke', 'expire'] as const"
                  :key="kind"
                  type="button"
                  class="text-link"
                  :disabled="busy"
                  @click="pending = { kind, id: token.id }"
                >
                  {{
                    kind === 'rotate' ? 'Rotate token' : kind === 'revoke' ? 'Revoke' : 'Expire now'
                  }}
                </button></template
              ><button
                type="button"
                class="text-link"
                :disabled="busy"
                @click="pending = { kind: 'delete', id: token.id }"
              >
                Delete entry
              </button>
            </div>
          </li>
        </ul>
      </article>
    </template>
    <form
      v-if="tokenTarget !== null || expiryTarget !== null"
      class="settings-card agent-lifetime"
      aria-label="Agent credential lifetime"
      @submit.prevent="credential"
    >
      <h4>
        {{ expiryTarget !== null ? 'Change credential expiry' : 'Generate agent credential' }}
      </h4>
      <label for="agent-credential-lifetime"
        >Token lifetime<select
          id="agent-credential-lifetime"
          ref="lifetimeInput"
          v-model="lifetime"
          :disabled="busy"
        >
          <option value="temporary">Temporary</option>
          <option value="permanent">Permanent</option>
        </select></label
      ><label v-if="lifetime === 'temporary'" for="agent-credential-expiry"
        >Expires at (local time)<input
          id="agent-credential-expiry"
          v-model="expiry"
          type="datetime-local"
          required
          :disabled="busy"
      /></label>
      <div class="settings-actions">
        <button type="button" class="button button-secondary" :disabled="busy" @click="cancel">
          Cancel</button
        ><button type="submit" class="button button-primary" :disabled="busy">
          {{ expiryTarget !== null ? 'Save expiry' : 'Generate token' }}
        </button>
      </div>
    </form>
    <p v-if="editing === null" class="settings-hint">
      Connect to <code>/mcp/</code> using <code>Authorization: Bearer &lt;token&gt;</code>.
      Application credentials cannot call MCP.
      <a href="/#developer-portal?section=mcp" target="_blank" rel="noopener noreferrer"
        >MCP developer reference (opens in a new tab)</a
      >
    </p>
    <details v-if="editing === null" class="settings-audit">
      <summary>Recent agent activity</summary>
      <p v-if="auditError" role="alert">
        {{ auditError }}
        <button type="button" class="text-link" @click="loadAudit">Retry activity</button>
      </p>
      <p v-else-if="!invocations.length">No recorded agent invocations yet.</p>
      <ul v-else>
        <li v-for="entry in invocations" :key="entry.id">
          {{ entry.agent_name }} · {{ entry.tool_name }} · {{ entry.outcome }} ·
          {{ entry.created_at }} · {{ entry.correlation_id }}
        </li>
      </ul>
    </details>
    <button
      v-if="editing === null"
      type="button"
      class="text-link"
      :disabled="busy"
      @click="pending = { kind: 'cleanup', id: 0 }"
    >
      Delete expired and revoked entries
    </button>
    <MarketplaceConfirmationDialog
      :open="pending !== null"
      :title="confirmationLabel"
      message="This changes the selected credential or registration. Rotation revokes the old credential; archiving disables all credentials. Recorded audit history is retained."
      :confirm-label="confirmationLabel"
      danger
      @decide="decide"
    />
  </section>
</template>

<style scoped>
.agent-form,
.agent-lifetime,
.agent-registration {
  display: grid;
  gap: var(--space-4);
  margin-bottom: var(--space-5);
  min-width: 0;
  padding: var(--space-4);
}
.agent-form h4,
.agent-form p {
  margin: 0;
}
.agent-identity-details[open] label {
  margin-top: var(--space-3);
}
.settings-content--editing .agent-form {
  padding: 0;
  border: 0;
  overflow: visible;
  margin-bottom: 0;
}
.agent-form label,
.agent-lifetime label {
  display: grid;
  gap: var(--space-2);
}
.agent-form-actions {
  justify-content: flex-end;
  position: sticky;
  bottom: 0;
  background: var(--bg-surface);
  padding-block: var(--space-3);
  z-index: 1;
}
.agent-credentials {
  list-style: none;
  padding: 0;
  display: grid;
  gap: var(--space-3);
}
.agent-credentials li {
  padding: var(--space-3);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
</style>
<style scoped src="./settings-credentials.css"></style>
