<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue';
import { ApiError } from '../../services/auth';
import {
  changeCheckBusinessRule,
  getCheckBusinessRuleChoices,
  listRuleManagementDomains,
  type CheckBusinessRuleItem,
  type CheckBusinessRulePage,
  type UserDomainReference,
} from '../../services/businessRules';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import MarketplaceSearchField from '../shared/MarketplaceSearchField.vue';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import AppSelect from '../shared/AppSelect.vue';
import './checkBusinessRules.css';
const props = defineProps<{ checkId: number; source: CheckBusinessRuleItem | null }>();
const emit = defineEmits<{ close: []; saved: [page: CheckBusinessRulePage]; refresh: [] }>();
const title = computed(() => (props.source ? 'Change linked business rule' : 'Link business rule'));
const search = ref('');
const domain = ref<number | null>(null);
const domains = ref<UserDomainReference[]>([]);
const choices = ref<CheckBusinessRulePage | null>(null);
const selected = ref<CheckBusinessRuleItem | null>(null);
const offset = ref(0);
const loading = ref(true);
const saving = ref(false);
const error = ref('');
const saveError = ref('');
const conflict = ref(false);
let sequence = 0;
let timer: ReturnType<typeof setTimeout> | undefined;
let controller: AbortController | undefined;
async function load() {
  // Superseded search responses never replace the current choices or show stale errors.
  const current = ++sequence;
  controller?.abort();
  controller = new AbortController();
  loading.value = true;
  error.value = '';
  try {
    const result = await getCheckBusinessRuleChoices(
      props.checkId,
      search.value.trim(),
      domain.value,
      offset.value,
      controller.signal,
    );
    if (current === sequence) choices.value = result;
  } catch {
    if (current === sequence) error.value = 'Business rule choices could not be loaded.';
  } finally {
    if (current === sequence) loading.value = false;
  }
}
async function initialize() {
  // Domain choices use the same exact governance responsibilities as the save operation.
  try {
    domains.value = await listRuleManagementDomains();
    await load();
  } catch {
    error.value = 'Business rule choices could not be loaded.';
    loading.value = false;
  }
}
async function save() {
  // Both sides of a replacement are saved together; Cancel never changes a relationship.
  if (!selected.value || saving.value || conflict.value) return;
  saving.value = true;
  saveError.value = '';
  try {
    const result = await changeCheckBusinessRule(props.checkId, {
      target_rule_id: selected.value.id,
      source_rule_id: props.source?.id ?? null,
    });
    emit('saved', result);
  } catch (caught) {
    conflict.value = caught instanceof ApiError && caught.status === 409;
    saveError.value = conflict.value
      ? 'A business rule changed while you were choosing. Reload linked rules and choose again.'
      : caught instanceof ApiError
        ? caught.message
        : 'The link could not be saved. Try again.';
  } finally {
    saving.value = false;
  }
}
function refresh() {
  // Reopen from current version identities instead of silently overwriting another person's work.
  emit('refresh');
  emit('close');
}
watch([search, domain], () => {
  // Invalidate immediately during debounce so a previous request cannot update these filters.
  sequence++;
  controller?.abort();
  offset.value = 0;
  selected.value = null;
  loading.value = true;
  clearTimeout(timer);
  timer = setTimeout(() => void load(), 250);
});
onBeforeUnmount(() => {
  // Closing the picker cancels pending catalogue searches.
  sequence++;
  controller?.abort();
  clearTimeout(timer);
});
void initialize();
</script>
<template>
  <MarketplaceDialog
    class="rule-evidence-picker"
    :title="title"
    description="Choose the requirement this check provides evidence for."
    :busy="saving"
    wide
    @close="emit('close')"
  >
    <!-- The reviewed source remains visible throughout selection and replacement. -->
    <div v-if="source" class="rule-evidence-picker__context">
      <span>Current rule</span>
      <strong>{{ source.code }} · {{ source.name }}</strong>
    </div>
    <div class="rule-evidence-picker__filters">
      <MarketplaceSearchField
        id="check-rule-search"
        v-model="search"
        label="Search business rules"
        placeholder="Search by rule name or code"
        :max-length="255"
        :disabled="saving"
        compact
      />
      <AppSelect
        id="check-rule-domain"
        v-model="domain"
        label="Data Domain"
        label-hidden
        :disabled="saving"
        :options="[
          { value: null, label: 'All domains' },
          ...domains.map((item) => ({ value: item.id, label: item.name })),
        ]"
      />
    </div>
    <p class="rule-evidence-picker__help">
      Showing rules in Domains you can manage. Already linked rules are excluded.
    </p>
    <MarketplaceLoadingRows v-if="loading" label="Loading business rule choices…" :rows="2" />
    <div v-else-if="error" role="alert">
      {{ error }} <button class="text-link" type="button" @click="initialize">Retry choices</button>
    </div>
    <p v-else-if="!choices?.total" class="rule-evidence__message">
      No matching business rules. Try another search or Domain.
    </p>
    <fieldset v-else class="rule-evidence-picker__choices" :disabled="saving">
      <legend class="sr-only">Choose a business rule</legend>
      <label
        v-for="rule in choices.items"
        :key="rule.id"
        class="rule-evidence-picker__choice"
        :class="{ 'is-selected': selected?.id === rule.id }"
      >
        <input
          type="radio"
          name="check-business-rule"
          :value="rule.id"
          :checked="selected?.id === rule.id"
          @change="selected = rule"
        />
        <span class="rule-evidence__identity">
          <strong>{{ rule.name }}</strong>
          <span class="rule-evidence__meta"
            ><span>{{ rule.code }}</span
            ><span>·</span><span>{{ rule.data_domain.name }}</span
            ><span>·</span><span>v{{ rule.version }}</span
            ><MarketplaceStatusBadge
              :label="rule.status.charAt(0).toUpperCase() + rule.status.slice(1)"
              :tone="rule.status === 'published' ? 'success' : 'neutral'"
              with-indicator
          /></span>
          <span v-if="rule.description" class="rule-evidence-picker__description">{{
            rule.description
          }}</span>
        </span>
      </label>
    </fieldset>
    <nav
      v-if="choices && choices.total > choices.limit"
      class="rule-evidence__pagination"
      aria-label="Business rule choice pages"
    >
      <button
        class="button button-secondary"
        type="button"
        :disabled="loading || saving || !offset"
        @click="
          offset -= choices.limit;
          load();
        "
      >
        Previous
      </button>
      <span
        >{{ offset + 1 }}–{{ Math.min(offset + choices.limit, choices.total) }} of
        {{ choices.total }}</span
      >
      <button
        class="button button-secondary"
        type="button"
        :disabled="loading || saving || offset + choices.limit >= choices.total"
        @click="
          offset += choices.limit;
          load();
        "
      >
        Next
      </button>
    </nav>
    <div class="rule-evidence-picker__context" aria-live="polite">
      <strong v-if="selected">{{
        source
          ? `Replace ${source.code} with ${selected.code}`
          : `Link ${selected.code} to this check`
      }}</strong>
      <strong v-else
        >Select a business rule to
        {{ source ? 'replace this link' : 'link to this check' }}.</strong
      >
      <p>Other linked rules stay linked. Rule version history is preserved.</p>
    </div>
    <div v-if="saveError" role="alert" class="rule-evidence-picker__error">
      {{ saveError }}
      <button v-if="conflict" type="button" class="text-link" @click="refresh">
        Reload linked rules
      </button>
    </div>
    <template #footer>
      <button
        type="button"
        class="button button-secondary"
        :disabled="saving"
        @click="emit('close')"
      >
        Cancel
      </button>
      <button
        type="button"
        class="button button-primary rule-evidence-picker__save"
        :disabled="!selected || saving || loading || !!error || conflict"
        @click="save"
      >
        {{ saving ? 'Saving…' : source ? 'Save change' : 'Link business rule' }}
      </button>
    </template>
  </MarketplaceDialog>
</template>
