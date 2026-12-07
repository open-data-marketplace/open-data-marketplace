<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref } from 'vue';
import MarketplaceConfirmationDialog from '../shared/MarketplaceConfirmationDialog.vue';
import { listDomains, type Domain } from '../../services/domains';
import type { AssetImpactPage } from '../../services/generated/asset_impact_page';

type Category = 'domain_changes' | 'ownership_exceptions';
type LoadImpacts = (category: Category, offset: number) => Promise<AssetImpactPage>;
const open = ref(false);
const loading = ref(false);
const error = ref('');
const domains = ref<Domain[]>([]);
const changes = ref<AssetImpactPage>();
const exceptions = ref<AssetImpactPage>();
const category = ref<Category>('domain_changes');
const offset = ref(0);
const pageSizes = ref({ domain_changes: 1, ownership_exceptions: 1 });
const label = ref('Publish policy');
let loader: LoadImpacts;
let resolve: ((accepted: boolean) => void) | undefined;
let trigger: Element | null = null;
let sequence = 0;

function domain(kind: string | null | undefined, id: number | null | undefined) {
  // Shared and Unassigned are governance outcomes, distinct from named Data Domains.
  return kind === 'domain'
    ? (domains.value.find((item) => item.id === id)?.name ?? `Data Domain ${id}`)
    : kind === 'enterprise_shared'
      ? 'Enterprise shared'
      : (kind ?? 'unassigned').replace(/_/g, ' ');
}
async function decide(accepted: boolean) {
  // Resolve exactly once and restore the publication control after its busy state is released.
  if (accepted && (loading.value || error.value)) return;
  sequence++;
  open.value = false;
  const finish = resolve;
  resolve = undefined;
  finish?.(accepted);
  await nextTick();
  if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
}
async function load() {
  // Both lists must succeed before publication; an unavailable exception list is never an empty one.
  const current = ++sequence;
  loading.value = true;
  error.value = '';
  try {
    const [directory, affected, preserved] = await Promise.all([
      listDomains(),
      loader('domain_changes', 0),
      loader('ownership_exceptions', 0),
    ]);
    if (current !== sequence) return;
    domains.value = directory;
    changes.value = affected;
    exceptions.value = preserved;
    pageSizes.value = {
      domain_changes: affected.items.length || 1,
      ownership_exceptions: preserved.items.length || 1,
    };
    offset.value = 0;
    category.value = affected.total ? 'domain_changes' : 'ownership_exceptions';
    loading.value = false;
    if (!affected.total && !preserved.total) await decide(true);
  } catch (caught) {
    if (current === sequence)
      error.value =
        caught instanceof Error
          ? caught.message
          : 'Unable to review domain changes. Retry before publishing.';
  } finally {
    if (current === sequence) loading.value = false;
  }
}
function confirm(loadImpacts: LoadImpacts, confirmLabel: string): Promise<boolean> {
  // Each publication attempt receives fresh server impacts, including bulk, deletion and legacy edits.
  if (resolve) return Promise.resolve(false);
  loader = loadImpacts;
  label.value = confirmLabel;
  trigger = document.activeElement;
  changes.value = undefined;
  exceptions.value = undefined;
  open.value = true;
  const decision = new Promise<boolean>((finish) => {
    resolve = finish;
  });
  void load();
  return decision;
}
async function page(nextCategory: Category, nextOffset: number) {
  // Review all affected Assets through server pagination without guessing the page size or total.
  const current = ++sequence;
  loading.value = true;
  error.value = '';
  try {
    const result = await loader(nextCategory, nextOffset);
    if (current !== sequence) return;
    if (nextCategory === 'domain_changes') changes.value = result;
    else exceptions.value = result;
    category.value = nextCategory;
    offset.value = nextOffset;
  } catch (caught) {
    if (current === sequence)
      error.value = caught instanceof Error ? caught.message : 'Unable to load affected assets.';
  } finally {
    if (current === sequence) loading.value = false;
  }
}
onBeforeUnmount(() => {
  void decide(false);
});
defineExpose({ confirm });
</script>
<template>
  <MarketplaceConfirmationDialog
    :open="open"
    title="Confirm Data Domain changes"
    message="Publishing changes the governing Data Domain of the assets below. Review inherited assignments and ownership exceptions before continuing."
    :confirm-label="label"
    :confirm-disabled="loading || !!error"
    wide
    @decide="decide"
  >
    <div class="domain-change-review" :aria-busy="loading">
      <p v-if="loading" role="status">Loading ownership impact…</p>
      <div v-if="error" role="alert">
        <p>{{ error }}</p>
        <button type="button" class="button button-secondary" :disabled="loading" @click="load">
          Retry impact review
        </button>
      </div>
      <template v-if="changes && exceptions">
        <p>
          <strong>{{ changes.total }} affected assets</strong> · {{ exceptions.total }} ownership
          exceptions
        </p>
        <p>
          Inherited assignments change when the policy is published. Explicit Data Domain overrides
          and named Data asset owners are preserved; review any required ownership handover
          separately.
        </p>
        <div class="domain-change-tabs">
          <button
            type="button"
            class="button button-secondary"
            :aria-pressed="category === 'domain_changes'"
            :disabled="loading"
            @click="page('domain_changes', 0)"
          >
            Affected assets ({{ changes.total }})
          </button>
          <button
            type="button"
            class="button button-secondary"
            :aria-pressed="category === 'ownership_exceptions'"
            :disabled="loading"
            @click="page('ownership_exceptions', 0)"
          >
            Ownership exceptions ({{ exceptions.total }})
          </button>
        </div>
        <div
          class="domain-change-table"
          tabindex="0"
          role="region"
          aria-label="Domain ownership impact"
        >
          <table>
            <thead>
              <tr>
                <th>Asset</th>
                <th>Old domain</th>
                <th>New domain</th>
                <th>Ownership review</th>
              </tr>
            </thead>
            <tbody>
              <tr
                v-for="item in (category === 'domain_changes' ? changes : exceptions).items"
                :key="item.id"
              >
                <td>
                  <strong>{{ item.name }}</strong
                  ><small>{{ item.qualified_name }}</small>
                </td>
                <td>{{ domain(item.current_domain_kind, item.current_domain_id) }}</td>
                <td>
                  {{ domain(item.new_domain_kind, item.new_domain_id)
                  }}<small
                    v-if="
                      item.ownership_exception &&
                      (item.proposed_domain_kind !== item.new_domain_kind ||
                        item.proposed_domain_id !== item.new_domain_id)
                    "
                    >Rule proposes {{ domain(item.proposed_domain_kind, item.proposed_domain_id) }};
                    override retained</small
                  >
                </td>
                <td>
                  {{ item.ownership_exception || 'Inherits the new Data Domain'
                  }}<small v-if="item.data_owner_id"
                    >Owner: {{ item.data_owner_name || `User ${item.data_owner_id}` }}</small
                  >
                </td>
              </tr>
              <tr v-if="!(category === 'domain_changes' ? changes : exceptions).total">
                <td colspan="4">No assets in this category.</td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="domain-change-pagination">
          <span
            >{{
              offset +
              ((category === 'domain_changes' ? changes : exceptions).items.length ? 1 : 0)
            }}–{{ offset + (category === 'domain_changes' ? changes : exceptions).items.length }} of
            {{ (category === 'domain_changes' ? changes : exceptions).total }}</span
          >
          <button
            type="button"
            class="button button-secondary"
            :disabled="loading || !offset"
            @click="page(category, Math.max(0, offset - pageSizes[category]))"
          >
            Previous assets
          </button>
          <button
            type="button"
            class="button button-secondary"
            :disabled="
              loading ||
              offset + (category === 'domain_changes' ? changes : exceptions).items.length >=
                (category === 'domain_changes' ? changes : exceptions).total
            "
            @click="
              page(
                category,
                offset + (category === 'domain_changes' ? changes : exceptions).items.length,
              )
            "
          >
            Next assets
          </button>
        </div>
      </template>
    </div>
  </MarketplaceConfirmationDialog>
</template>
<style scoped>
.domain-change-review {
  max-height: 50dvh;
  overflow-y: auto;
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-auto-rows: max-content;
  gap: var(--space-3);
}
.domain-change-table {
  overflow-x: auto;
}
.domain-change-tabs,
.domain-change-pagination {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--space-2);
}
th,
td:nth-child(2),
td:nth-child(3) {
  white-space: nowrap;
}
table {
  min-width: var(--tag-dialog-width);
  width: 100%;
  border-collapse: collapse;
}
td:first-child {
  min-width: 18ch;
}
th,
td {
  padding: var(--space-3);
  border-bottom: var(--border-width) solid var(--border-default);
  text-align: left;
  vertical-align: top;
}
small {
  display: block;
  overflow-wrap: anywhere;
  color: var(--fg-secondary);
}
</style>
