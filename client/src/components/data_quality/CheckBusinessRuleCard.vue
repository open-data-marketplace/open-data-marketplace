<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue';
import { ApiError } from '../../services/auth';
import { Plus, ExternalLink } from '@lucide/vue';
import { anonymousVisitor, requestSignIn } from '../../services/accessState';
import {
  getCheckBusinessRules,
  changeCheckBusinessRule,
  type CheckBusinessRulePage,
  type CheckBusinessRuleItem,
} from '../../services/businessRules';
import EntityIcon from '../shared/EntityIcon.vue';
import MarketplaceLoadingRows from '../shared/MarketplaceLoadingRows.vue';
import MarketplaceStatusBadge from '../shared/MarketplaceStatusBadge.vue';
import CheckBusinessRuleDialog from './CheckBusinessRuleDialog.vue';
import MarketplaceDialog from '../shared/MarketplaceDialog.vue';
import './checkBusinessRules.css';
const props = defineProps<{ checkId: number }>();
const emit = defineEmits<{ navigate: [] }>();
const page = ref<CheckBusinessRulePage | null>(null);
const offset = ref(0);
const loading = ref(false);
const error = ref('');
const notice = ref('');
const editing = ref(false);
const source = ref<CheckBusinessRuleItem | null>(null);
const pendingUnlink = ref<CheckBusinessRuleItem | null>(null);
const unlinking = ref(false);
const unlinkError = ref('');
const unlinkConflict = ref(false);
const linkButton = ref<HTMLButtonElement | null>(null);
let sequence = 0;
async function load() {
  // Anonymous quality browsing must not issue protected Rule catalogue requests.
  const current = ++sequence;
  page.value = null;
  error.value = '';
  if (anonymousVisitor.value) return;
  loading.value = true;
  try {
    const result = await getCheckBusinessRules(props.checkId, offset.value);
    if (current === sequence) page.value = result;
  } catch {
    if (current === sequence) error.value = 'Business rules could not be loaded.';
  } finally {
    if (current === sequence) loading.value = false;
  }
}
function open(rule: CheckBusinessRuleItem | null = null) {
  // Replacement targets one reviewed link; adding leaves every current requirement intact.
  source.value = rule;
  notice.value = '';
  editing.value = true;
}
function saved(result: CheckBusinessRulePage) {
  // The committed response refreshes link identities and permissions without stale version rows.
  page.value = result;
  offset.value = 0;
  editing.value = false;
  notice.value = source.value ? 'Linked business rule changed.' : 'Business rule linked.';
}
function reviewUnlink(rule: CheckBusinessRuleItem) {
  // Removing evidence needs a separate reviewed decision, independent of changing its requirement.
  if (!rule.can_manage || unlinking.value) return;
  pendingUnlink.value = rule;
  unlinkError.value = '';
  unlinkConflict.value = false;
  notice.value = '';
}
function cancelUnlink() {
  // A committed request must finish before the confirmation can be dismissed.
  if (!unlinking.value) pendingUnlink.value = null;
}
async function unlink() {
  // The server checks this exact reviewed version and preserves its historical relationships.
  if (!pendingUnlink.value || unlinking.value || unlinkConflict.value) return;
  const current = sequence;
  const checkId = props.checkId;
  unlinking.value = true;
  unlinkError.value = '';
  try {
    const result = await changeCheckBusinessRule(checkId, {
      source_rule_id: pendingUnlink.value.id,
      target_rule_id: null,
    });
    if (current !== sequence) return;
    page.value = result;
    offset.value = 0;
    pendingUnlink.value = null;
    notice.value = 'Business rule unlinked.';
    void nextTick(() => linkButton.value?.focus());
  } catch (caught) {
    if (current !== sequence) return;
    unlinkConflict.value = caught instanceof ApiError && caught.status === 409;
    unlinkError.value = unlinkConflict.value
      ? 'This linked rule changed. Reload linked rules before unlinking.'
      : caught instanceof ApiError
        ? caught.message
        : 'The business rule could not be unlinked. Try again.';
  } finally {
    if (current === sequence) unlinking.value = false;
  }
}
async function reloadUnlink() {
  // Conflicts require a new review of current rule versions instead of silently unlinking a successor.
  pendingUnlink.value = null;
  await load();
  void nextTick(() => linkButton.value?.focus());
}
watch(
  [() => props.checkId, anonymousVisitor],
  () => {
    // A different check or account starts a fresh relationship view.
    offset.value = 0;
    editing.value = false;
    notice.value = '';
    pendingUnlink.value = null;
    unlinking.value = false;
    unlinkError.value = '';
    void load();
  },
  { immediate: true },
);
onBeforeUnmount(() => {
  sequence++;
});
</script>
<template>
  <article class="quality-check-dialog__card rule-evidence" data-section="business-rules">
    <!-- Governed intent sits beside measurement evidence, before the result history. -->
    <header class="rule-evidence__heading">
      <div>
        <h3>
          Business rules <span v-if="page" class="rule-evidence__count">{{ page.total }}</span>
        </h3>
        <p>Governed requirements evidenced by this check.</p>
      </div>
      <button
        v-if="page?.can_link"
        ref="linkButton"
        type="button"
        class="button button-secondary rule-evidence__link-action"
        @click="open()"
      >
        <Plus :size="16" aria-hidden="true" /> Link business rule
      </button>
    </header>
    <p v-if="anonymousVisitor" class="rule-evidence__message">
      <button class="text-link" type="button" @click="requestSignIn()">Sign in</button> to view
      linked business rules.
    </p>
    <MarketplaceLoadingRows v-else-if="loading" label="Loading business rules…" :rows="1" compact />
    <div v-else-if="error" class="rule-evidence__message" role="alert">
      {{ error }}
      <button type="button" class="text-link" @click="load">Retry business rules</button>
    </div>
    <template v-else-if="page">
      <p v-if="!page.total" class="rule-evidence__message">No business rules linked.</p>
      <ul v-else class="rule-evidence__list">
        <li v-for="rule in page.items" :key="rule.id" class="rule-evidence__row">
          <EntityIcon entity-type="business_rule" size="lg" variant="soft" />
          <div class="rule-evidence__identity">
            <a :href="`#business-rules/${rule.id}`" @click="emit('navigate')">{{ rule.name }}</a>
            <div class="rule-evidence__meta">
              <span>{{ rule.code }}</span
              ><span>·</span><span>{{ rule.data_domain.name }}</span
              ><span>·</span><span>v{{ rule.version }}</span>
              <MarketplaceStatusBadge
                :label="rule.status.charAt(0).toUpperCase() + rule.status.slice(1)"
                :tone="rule.status === 'published' ? 'success' : 'neutral'"
                with-indicator
              />
            </div>
            <p v-if="rule.description">{{ rule.description }}</p>
            <a
              class="rule-evidence__view"
              :href="`#business-rules/${rule.id}`"
              @click="emit('navigate')"
              >View rule <ExternalLink :size="13" aria-hidden="true"
            /></a>
          </div>
          <div v-if="rule.can_manage" class="rule-evidence__actions">
            <button
              type="button"
              class="button button-secondary"
              :disabled="unlinking"
              :aria-label="`Change linked rule ${rule.code}`"
              @click="open(rule)"
            >
              Change
            </button>
            <button
              type="button"
              class="button button-secondary"
              :disabled="unlinking"
              :aria-label="`Unlink business rule ${rule.code}`"
              @click="reviewUnlink(rule)"
            >
              Unlink
            </button>
          </div>
        </li>
      </ul>
      <nav
        v-if="page.total > page.limit"
        class="rule-evidence__pagination"
        aria-label="Linked business rule pages"
      >
        <button
          type="button"
          class="button button-secondary"
          :disabled="!offset"
          @click="
            offset -= page.limit;
            load();
          "
        >
          Previous
        </button>
        <span
          >{{ offset + 1 }}–{{ Math.min(offset + page.limit, page.total) }} of
          {{ page.total }}</span
        >
        <button
          type="button"
          class="button button-secondary"
          :disabled="offset + page.limit >= page.total"
          @click="
            offset += page.limit;
            load();
          "
        >
          Next
        </button>
      </nav>
    </template>
    <p v-if="notice" class="rule-evidence__notice" role="status">{{ notice }}</p>
    <CheckBusinessRuleDialog
      v-if="editing"
      :check-id="checkId"
      :source="source"
      @close="editing = false"
      @saved="saved"
      @refresh="load"
    />
    <MarketplaceDialog
      v-if="pendingUnlink"
      class="rule-evidence-unlink"
      title="Unlink business rule?"
      :busy="unlinking"
      @close="cancelUnlink"
    >
      <p>
        Unlink
        <strong
          >{{ pendingUnlink.code }} · v{{ pendingUnlink.version }} ·
          {{ pendingUnlink.name }}</strong
        >
        from this data quality check?
      </p>
      <p>
        The business rule and check will remain available. Previous rule versions retain their
        evidence links.
      </p>
      <p v-if="unlinkError" class="rule-evidence-unlink__error" role="alert">{{ unlinkError }}</p>
      <template #footer>
        <button
          type="button"
          class="button button-secondary"
          autofocus
          :disabled="unlinking"
          @click="cancelUnlink"
        >
          Cancel
        </button>
        <button
          v-if="unlinkConflict"
          type="button"
          class="button button-secondary"
          @click="reloadUnlink"
        >
          Reload linked rules
        </button>
        <button
          type="button"
          class="button button-danger"
          :disabled="unlinking || unlinkConflict"
          @click="unlink"
        >
          {{ unlinking ? 'Unlinking…' : 'Unlink business rule' }}
        </button>
      </template>
    </MarketplaceDialog>
  </article>
</template>
