<script setup lang="ts">
import { AppWindow, KeyRound } from '@lucide/vue';
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue';
import AppSelect from '../shared/AppSelect.vue';
import { useUnsavedChanges } from '../../composables/useUnsavedChanges';
import { listDomains } from '../../services/domains';
import type { Domain } from '../../services/generated/domain';
import type { ExternalApplicationRead } from '../../services/generated/external_application_read';
import type { ExternalApplicationConfiguration } from '../../services/generated/external_application_configuration';
import type { ExternalApplicationTokenRead } from '../../services/generated/external_application_token_read';
import {
  listExternalApplications,
  createExternalApplication,
  updateExternalApplication,
  deleteExternalApplication,
  generateApplicationToken,
  rotateApplicationToken,
  updateApplicationTokenExpiry,
  expireApplicationToken,
  revokeApplicationToken,
  deleteApplicationToken,
} from '../../services/externalApplications';

const emit = defineEmits<{ busy: [value: boolean] }>();
const applications = ref<ExternalApplicationRead[]>([]);
const domains = ref<Domain[]>([]);
const loading = ref(true);
const busy = ref(false);
const error = ref('');
const inventoryError = ref('');
const message = ref('');
const editing = ref<number | null>(null);
const name = ref('');
const description = ref('');
const domainId = ref<number | null>(null);
const enabled = ref(true);
// Additional API operations are administrator opt-ins; Product publication capability is unchanged.
const scanPermissions = ref<NonNullable<ExternalApplicationConfiguration['scan_permissions']>>([]);
const scanningOptions = [
  { value: 'catalog_scan_scope_read', label: 'Read authorized catalog scope' },
  { value: 'catalog_scan_submit', label: 'Submit catalog scans' },
  { value: 'catalog_scan_job_read', label: 'Read own scan job status' },
] as const;
const qualityOptions = [
  { value: 'data_quality_mapping_read', label: 'Read own catalog quality mappings' },
  { value: 'data_quality_scan_submit', label: 'Submit catalog quality scans' },
  { value: 'data_quality_scan_job_read', label: 'Read own quality scan job status' },
  { value: 'data_quality_check_read', label: 'Read Data Domain checks' },
  { value: 'data_quality_check_create', label: 'Create own checks' },
  { value: 'data_quality_result_read', label: 'Read Data Domain results' },
  { value: 'data_quality_result_publish', label: 'Publish results for own checks' },
] as const;
const tokenTarget = ref<{ application: number; token?: number } | null>(null);
const lifetime = ref('temporary');
const expiry = ref('');
const secret = ref('');
const secretApplication = ref<number | null>(null);
const copied = ref(false);
const tokenPanel = ref<HTMLElement | null>(null);
const now = ref(Date.now());
type Action = 'delete' | 'rotate' | 'revoke' | 'expire' | 'delete-token';
const pending = ref<{ application: number; token?: number; action: Action } | null>(null);
const draft = useUnsavedChanges(
  () => ({
    editing: editing.value,
    name: name.value,
    description: description.value,
    domainId: domainId.value,
    enabled: enabled.value,
    scanPermissions: scanPermissions.value,
    tokenTarget: tokenTarget.value,
    lifetime: lifetime.value,
    expiry: expiry.value,
  }),
  { ready: () => !loading.value, busy: () => busy.value },
);
const domainOptions = computed(() =>
  domains.value.map((domain) => ({ value: domain.id, label: domain.name })),
);
let active = true;
let clock: ReturnType<typeof setInterval> | undefined;
watch(busy, (value) => emit('busy', value), { flush: 'sync' });

function runLeave(action: () => void) {
  // Settings close and section navigation use the same discard protection as the active form.
  void draft.run(action);
}
defineExpose({ runLeave });
onMounted(() => {
  // Credential status follows the server expiry while this administration view remains open.
  void load();
  clock = setInterval(() => {
    now.value = Date.now();
  }, 1000);
});
onBeforeUnmount(() => {
  // One-time secrets stay in component memory and are discarded when leaving Settings.
  active = false;
  clearInterval(clock);
  secret.value = '';
});
async function load() {
  // A failed inventory request must never look like an empty application registry.
  loading.value = true;
  error.value = '';
  try {
    const [records, options] = await Promise.all([listExternalApplications(), listDomains()]);
    if (!active) return;
    applications.value = records;
    domains.value = options;
  } catch (caught) {
    if (active)
      error.value =
        caught instanceof Error
          ? caught.message
          : 'External applications could not be loaded. Please retry.';
  } finally {
    if (active) loading.value = false;
  }
}
async function refreshInventory() {
  // Refresh committed changes independently so retry only reads the registry.
  if (busy.value) return;
  busy.value = true;
  try {
    const records = await listExternalApplications();
    if (active) {
      applications.value = records;
      inventoryError.value = '';
    }
  } catch {
    if (active) inventoryError.value = 'Application inventory could not be refreshed.';
  } finally {
    if (active) busy.value = false;
  }
}
function updateTokens(
  applicationId: number,
  update: (tokens: ExternalApplicationTokenRead[]) => ExternalApplicationTokenRead[],
) {
  // Keep confirmed credential changes visible while the full inventory is refreshed.
  const application = applications.value.find((item) => item.id === applicationId);
  if (application) application.tokens = update(application.tokens);
}
function clearForm() {
  // Clear only after a successful save or an explicit discard decision.
  editing.value = null;
  name.value = '';
  description.value = '';
  domainId.value = null;
  enabled.value = true;
  scanPermissions.value = [];
  tokenTarget.value = null;
  expiry.value = '';
  lifetime.value = 'temporary';
  pending.value = null;
}
function edit(application: ExternalApplicationRead) {
  // Editing an application never introduces agent roles or MCP grants.
  runLeave(() => {
    clearForm();
    editing.value = application.id;
    name.value = application.name;
    description.value = application.description;
    domainId.value = application.domain_id;
    enabled.value = application.enabled;
    scanPermissions.value = [...(application.scan_permissions ?? [])];
    error.value = '';
    draft.markSaved();
  });
}
function cancel() {
  // Cancellation restores saved authority and preserves the separate token inventory.
  runLeave(() => {
    clearForm();
    error.value = '';
    draft.markSaved();
  });
}
async function save() {
  // Authoritative domain validation is repeated by the server; recoverable errors retain all entered fields.
  if (busy.value) return;
  if (!domainId.value) {
    error.value = 'Select an accountable Data Domain.';
    return;
  }
  busy.value = true;
  error.value = '';
  message.value = '';
  try {
    const data = {
      name: name.value,
      description: description.value,
      domain_id: domainId.value,
      enabled: enabled.value,
      scan_permissions: [...scanPermissions.value],
    };
    const record =
      editing.value === null
        ? await createExternalApplication(data)
        : await updateExternalApplication(editing.value, data);
    if (!active) return;
    applications.value = [record, ...applications.value.filter((item) => item.id !== record.id)];
    if (!record.enabled && secretApplication.value === record.id) secret.value = '';
    clearForm();
    draft.markSaved();
    message.value =
      'Application saved. Publication and selected catalog scanning access are limited to its Data Domain.';
  } catch (caught) {
    if (active)
      error.value = caught instanceof Error ? caught.message : 'Application could not be saved.';
  } finally {
    if (active) busy.value = false;
  }
}
function startToken(application: number, token?: ExternalApplicationTokenRead) {
  // Generation and expiry editing share the established temporary/permanent lifetime controls.
  runLeave(() => {
    clearForm();
    tokenTarget.value = { application, token: token?.id };
    lifetime.value = token?.expires_at ? 'temporary' : token ? 'permanent' : 'temporary';
    const date = token?.expires_at ? parseDate(token.expires_at) : null;
    expiry.value = date
      ? new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
      : '';
    error.value = '';
    draft.markSaved();
  });
}
async function saveToken() {
  // A pending request disables every submission, and only successful generation replaces the one-time secret.
  if (busy.value || !tokenTarget.value) return;
  busy.value = true;
  error.value = '';
  message.value = '';
  const target = tokenTarget.value;
  try {
    const data = {
      expires_at: lifetime.value === 'permanent' ? null : new Date(expiry.value).toISOString(),
    };
    if (target.token) {
      const metadata = await updateApplicationTokenExpiry(target.application, target.token, data);
      if (!active) return;
      updateTokens(target.application, (tokens) =>
        tokens.map((token) => (token.id === metadata.id ? metadata : token)),
      );
    } else {
      // Store credential metadata in the inventory and display the one-time secret separately.
      const { token, ...metadata } = await generateApplicationToken(target.application, data);
      if (!active) return;
      secret.value = token;
      secretApplication.value = target.application;
      copied.value = false;
      updateTokens(target.application, (tokens) => [metadata, ...tokens]);
    }
    clearForm();
    draft.markSaved();
    message.value = target.token
      ? 'Token expiry updated.'
      : 'Token generated. Copy it now; it will not be shown again.';
    await nextTick();
    if (secret.value) tokenPanel.value?.focus();
  } catch (caught) {
    if (active)
      error.value = caught instanceof Error ? caught.message : 'Token could not be saved.';
    return;
  } finally {
    if (active) busy.value = false;
  }
  if (active) await refreshInventory();
}
async function confirmAction() {
  // Every destructive or rotating action is explicit and checked against both registration and credential identity.
  if (busy.value || !pending.value) return;
  busy.value = true;
  error.value = '';
  message.value = '';
  const target = pending.value;
  try {
    if (target.action === 'delete') {
      await deleteExternalApplication(target.application);
      if (!active) return;
      applications.value = applications.value.filter((item) => item.id !== target.application);
      if (secretApplication.value === target.application) secret.value = '';
    } else if (target.token) {
      const tokenId = target.token;
      if (target.action === 'rotate') {
        const { token, ...metadata } = await rotateApplicationToken(target.application, tokenId);
        if (!active) return;
        secret.value = token;
        secretApplication.value = target.application;
        copied.value = false;
        updateTokens(target.application, (tokens) => [
          metadata,
          ...tokens.map((item) =>
            item.id === tokenId ? { ...item, revoked_at: metadata.created_at } : item,
          ),
        ]);
      } else if (target.action === 'expire') {
        const result = await expireApplicationToken(target.application, tokenId);
        if (!active) return;
        updateTokens(target.application, (tokens) =>
          tokens.map((token) => (token.id === tokenId ? result : token)),
        );
      } else if (target.action === 'delete-token') {
        await deleteApplicationToken(target.application, tokenId);
        if (!active) return;
        updateTokens(target.application, (tokens) =>
          tokens.filter((token) => token.id !== tokenId),
        );
      } else {
        await revokeApplicationToken(target.application, tokenId);
        if (!active) return;
        const revokedAt = new Date().toISOString();
        updateTokens(target.application, (tokens) =>
          tokens.map((token) =>
            token.id === tokenId ? { ...token, revoked_at: revokedAt } : token,
          ),
        );
      }
    }
    // Successful deletion clears only a draft that belonged to the removed registration or credential.
    if (
      (target.action === 'delete' &&
        (editing.value === target.application ||
          tokenTarget.value?.application === target.application)) ||
      (target.action === 'delete-token' && tokenTarget.value?.token === target.token)
    ) {
      clearForm();
      draft.markSaved();
    }
    pending.value = null;
    now.value = Date.now();
    message.value =
      target.action === 'rotate'
        ? 'Token rotated. The previous credential no longer works.'
        : target.action === 'delete'
          ? 'Application deleted. All credentials have been revoked.'
          : 'Token updated. Inactive credentials no longer work.';
    await nextTick();
    if (target.action === 'rotate') tokenPanel.value?.focus();
  } catch (caught) {
    if (active)
      error.value = caught instanceof Error ? caught.message : 'Action could not be completed.';
    return;
  } finally {
    if (active) busy.value = false;
  }
  if (active) await refreshInventory();
}
async function copy() {
  // Clipboard failure leaves the selectable secret available without persisting it in browser storage.
  try {
    await navigator.clipboard.writeText(secret.value);
    if (active) copied.value = true;
  } catch {
    if (active) error.value = 'Clipboard unavailable. Select and copy the token below.';
  }
}
function domainLabel(id: number | null) {
  // Deleted domains require reconfiguration rather than conferring cross-domain authority.
  return domains.value.find((domain) => domain.id === id)?.name ?? 'Domain required';
}
function parseDate(value: string) {
  // Stored MySQL timestamps are UTC, while the expiry editor uses the administrator's local time.
  return new Date(/(?:Z|[+-]\d{2}:\d{2})$/.test(value) ? value : `${value}Z`);
}
function date(value: string) {
  // Display credential expiry in the administrator's local timezone.
  return parseDate(value).toLocaleString();
}
function status(application: ExternalApplicationRead, token: ExternalApplicationTokenRead) {
  // Identity state and credential lifetime must both permit the next publication request.
  if (token.revoked_at) return 'Revoked';
  if (token.expires_at && parseDate(token.expires_at).getTime() <= now.value) return 'Expired';
  if (!application.domain_id) return 'Domain required';
  return application.enabled ? 'Active' : 'Disabled';
}
function requestAction(application: number, action: Action, token?: number) {
  // Inline confirmation matches the existing agent inventory without exposing a credential.
  pending.value = { application, action, token };
}
</script>

<template>
  <section aria-labelledby="external-applications-title" :aria-busy="busy || loading">
    <div class="settings-intro">
      <span class="settings-icon"><AppWindow aria-hidden="true" /></span>
      <div>
        <h3 id="external-applications-title">External apps</h3>
        <p>Register applications and manage their application API credentials.</p>
      </div>
    </div>
    <div class="settings-tab"><KeyRound aria-hidden="true" />Access and credentials</div>
    <p v-if="error" role="alert" class="settings-error">{{ error }}</p>
    <p v-if="message" role="status" class="settings-feedback">{{ message }}</p>
    <section
      v-if="secret"
      ref="tokenPanel"
      class="settings-secret"
      tabindex="-1"
      aria-labelledby="application-token-ready"
    >
      <h4 id="application-token-ready">Your token is ready</h4>
      <p>Copy this token now. It will not be shown again.</p>
      <code tabindex="0">{{ secret }}</code>
      <div class="settings-actions">
        <button class="button button-secondary" type="button" @click="copy">
          {{ copied ? 'Copied' : 'Copy token' }}</button
        ><button class="text-link" type="button" @click="secret = ''">Dismiss token</button>
      </div>
    </section>
    <form class="settings-card" @submit.prevent="save">
      <header>
        <h4>
          {{ editing === null ? 'Register an external application' : 'Edit external application' }}
        </h4>
        <p>Data Product publication API access is limited to the accountable Data Domain.</p>
      </header>
      <div class="settings-fields">
        <label for="external-application-name"
          >Application name<input
            id="external-application-name"
            v-model="name"
            required
            maxlength="255"
            :disabled="busy || loading"
            placeholder="e.g. Portfolio publication pipeline"
        /></label>
        <label for="external-application-description"
          >Description<textarea
            id="external-application-description"
            v-model="description"
            required
            maxlength="4000"
            rows="2"
            :disabled="busy || loading"
            placeholder="What will this application publish?"
          />
        </label>
        <AppSelect
          id="external-application-domain"
          v-model="domainId"
          label="Accountable Data Domain"
          :options="domainOptions"
          required
          :disabled="busy || loading"
          placeholder="Select a domain"
        />
        <label class="application-enabled" for="external-application-enabled"
          ><input
            id="external-application-enabled"
            v-model="enabled"
            type="checkbox"
            :disabled="busy || loading"
          />Application enabled</label
        >
        <div class="settings-permissions">
          <KeyRound aria-hidden="true" />
          <p>
            <strong>Data Product publication API</strong><br />No MCP tools or interactive sign-in.
            Ownership acknowledgement and publication validation remain required.
          </p>
        </div>
        <fieldset class="application-scan-permissions" :disabled="busy || loading">
          <legend>Catalog scanning permissions</legend>
          <p class="settings-hint">
            Opt in separately. Scans stay within this Data Domain and never grant configuration
            access.
          </p>
          <label v-for="option in scanningOptions" :key="option.value" class="application-enabled">
            <input v-model="scanPermissions" type="checkbox" :value="option.value" />{{
              option.label
            }}
          </label>
        </fieldset>
        <fieldset class="application-scan-permissions" :disabled="busy || loading">
          <legend>Data quality permissions</legend>
          <p class="settings-hint">
            Read quality evidence in this Data Domain, publish results for this application's own
            checks, or collect Soda results for one mapped catalog. No physical assets are created.
          </p>
          <label v-for="option in qualityOptions" :key="option.value" class="application-enabled">
            <input v-model="scanPermissions" type="checkbox" :value="option.value" />{{
              option.label
            }}
          </label>
        </fieldset>
      </div>
      <footer>
        <span class="settings-hint">Tokens are generated separately and displayed only once.</span>
        <div class="settings-actions">
          <button
            v-if="editing !== null"
            type="button"
            class="button button-secondary"
            :disabled="busy"
            @click="cancel"
          >
            Cancel editing</button
          ><button class="button button-primary" type="submit" :disabled="busy || loading">
            {{ busy ? 'Saving…' : editing === null ? 'Create application' : 'Save application' }}
          </button>
        </div>
      </footer>
    </form>
    <section class="settings-inventory" aria-labelledby="application-inventory-title">
      <div class="settings-inventory-heading">
        <h4 id="application-inventory-title">Application inventory</h4>
        <span class="settings-hint">{{ applications.length }} configured</span>
      </div>
      <div v-if="inventoryError">
        <p role="alert" class="settings-error">{{ inventoryError }}</p>
        <button
          class="button button-secondary"
          type="button"
          :disabled="busy"
          @click="refreshInventory"
        >
          Retry inventory refresh
        </button>
      </div>
      <p v-if="loading" role="status">Loading external applications…</p>
      <button
        v-else-if="error && !applications.length"
        class="button button-secondary"
        type="button"
        @click="load"
      >
        Retry loading applications
      </button>
      <div v-else-if="!applications.length" class="settings-empty">
        <AppWindow aria-hidden="true" />
        <p>No external applications yet. Register an application to generate its first token.</p>
      </div>
      <article
        v-for="application in applications"
        :key="application.id"
        class="settings-agent"
        :aria-label="application.name"
      >
        <header class="application-heading">
          <h5>{{ application.name }}</h5>
          <span class="settings-status">{{
            application.domain_id
              ? application.enabled
                ? 'Enabled'
                : 'Disabled'
              : 'Domain required'
          }}</span>
        </header>
        <p>{{ application.description }}</p>
        <p class="settings-hint">
          {{ domainLabel(application.domain_id) }} · Data Product publication API
        </p>
        <p class="settings-hint">
          Optional API permissions:
          {{
            application.scan_permissions?.length
              ? application.scan_permissions
                  .map(
                    (permission) =>
                      [...scanningOptions, ...qualityOptions].find(
                        (option) => option.value === permission,
                      )?.label,
                  )
                  .join(', ')
              : 'Not granted'
          }}
        </p>
        <div class="settings-actions">
          <button
            class="button button-secondary"
            type="button"
            :disabled="busy"
            @click="edit(application)"
          >
            Edit application</button
          ><button
            class="button button-secondary"
            type="button"
            :disabled="busy || !!secret || !application.enabled || !application.domain_id"
            @click="startToken(application.id)"
          >
            Generate token</button
          ><button
            class="button button-danger"
            type="button"
            :disabled="busy"
            @click="requestAction(application.id, 'delete')"
          >
            Delete application
          </button>
        </div>
        <p v-if="!application.tokens.length" class="settings-hint">
          No tokens have been generated.
        </p>
        <section
          v-for="token in application.tokens"
          :key="token.id"
          class="application-token"
          :aria-label="`Token ${token.token_prefix}`"
        >
          <div class="application-heading">
            <code>{{ token.token_prefix }}…</code
            ><span class="settings-status">{{ status(application, token) }}</span>
          </div>
          <p class="settings-hint">
            {{ token.expires_at ? `Expires ${date(token.expires_at)}` : 'Permanent token'
            }}<span v-if="token.revoked_at"> · Revoked {{ date(token.revoked_at) }}</span>
          </p>
          <div class="settings-actions">
            <button
              class="button button-secondary"
              type="button"
              :disabled="busy || status(application, token) !== 'Active'"
              @click="startToken(application.id, token)"
            >
              Change expiry</button
            ><button
              class="button button-secondary"
              type="button"
              :disabled="busy || status(application, token) !== 'Active'"
              @click="requestAction(application.id, 'rotate', token.id)"
            >
              Rotate token</button
            ><button
              class="button button-secondary"
              type="button"
              :disabled="busy || status(application, token) !== 'Active'"
              @click="requestAction(application.id, 'expire', token.id)"
            >
              Expire now</button
            ><button
              class="button button-danger"
              type="button"
              :disabled="busy || !!token.revoked_at"
              @click="requestAction(application.id, 'revoke', token.id)"
            >
              Revoke token</button
            ><button
              class="text-link"
              type="button"
              :disabled="busy"
              @click="requestAction(application.id, 'delete-token', token.id)"
            >
              Delete token entry
            </button>
          </div>
        </section>
        <form
          v-if="tokenTarget?.application === application.id"
          class="settings-expiry-editor"
          @submit.prevent="saveToken"
        >
          <h5>{{ tokenTarget.token ? 'Change token expiry' : 'Generate application token' }}</h5>
          <div class="settings-row">
            <label for="application-token-lifetime"
              >Token lifetime<select
                id="application-token-lifetime"
                v-model="lifetime"
                :disabled="busy"
              >
                <option value="temporary">Temporary</option>
                <option value="permanent">Permanent</option>
              </select></label
            ><label v-if="lifetime === 'temporary'" for="application-token-expiry"
              >Expires at (local time)<input
                id="application-token-expiry"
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
          <div class="settings-actions">
            <button type="button" class="button button-secondary" :disabled="busy" @click="cancel">
              Cancel token changes</button
            ><button
              type="submit"
              class="button button-primary"
              :disabled="busy || (!tokenTarget.token && !!secret)"
            >
              {{ busy ? 'Saving…' : tokenTarget.token ? 'Save expiry' : 'Generate token' }}
            </button>
          </div>
        </form>
        <div
          v-if="pending?.application === application.id"
          class="settings-confirmation"
          role="group"
          aria-label="Confirm application action"
        >
          <p>
            {{
              pending.action === 'delete'
                ? 'Delete this application and revoke all its tokens? Published declarations and attribution will remain.'
                : pending.action === 'rotate'
                  ? 'Rotate this token? The previous credential will stop working immediately.'
                  : pending.action === 'delete-token'
                    ? 'Delete this token entry? Its credential will no longer work.'
                    : 'Stop this token from accessing the publication API?'
            }}
          </p>
          <div class="settings-actions">
            <button
              type="button"
              class="button button-secondary"
              :disabled="busy"
              @click="pending = null"
            >
              Cancel action</button
            ><button
              type="button"
              class="button button-danger"
              :disabled="busy"
              @click="confirmAction"
            >
              Confirm {{ pending.action === 'delete-token' ? 'delete token' : pending.action }}
            </button>
          </div>
        </div>
      </article>
    </section>
  </section>
</template>

<style scoped src="./settings-credentials.css"></style>
<style scoped>
.application-enabled {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.application-scan-permissions {
  display: grid;
  gap: var(--space-3);
  margin: 0;
  padding: var(--space-4);
  border: var(--border-width) solid var(--border-default);
  border-radius: var(--radius-md);
}
.application-enabled input {
  width: var(--icon-size-control);
  accent-color: var(--action-bg);
}
.application-heading {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: var(--space-3);
}
.application-token {
  display: grid;
  gap: var(--space-2);
  padding-block: var(--space-3);
  border-top: var(--border-width) solid var(--border-default);
}
</style>
