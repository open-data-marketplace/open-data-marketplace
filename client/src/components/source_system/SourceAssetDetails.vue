<script setup lang="ts">
import SourceViewDefinition from '../asset/SourceViewDefinition.vue';
import { ref, shallowRef, watch } from 'vue';
import { X } from '@lucide/vue';
import { getAsset, type AssetDetail, type JsonValue } from '../../services/assets';
import UserLink from '../shared/UserLink.vue';
import { getDomain } from '../../services/domains';
const props = defineProps<{ assetId: number }>();
const emit = defineEmits<{ close: [] }>();
const asset = shallowRef<AssetDetail | null>(null);
const error = ref('');
const domainName = ref('');
let revision = 0;
async function load() {
  const current = ++revision;
  asset.value = null;
  error.value = '';
  domainName.value = '';
  try {
    const result = await getAsset(props.assetId);
    if (current !== revision) return;
    asset.value = result;
    // Display the persisted effective assignment, independent of the platform default or explicit override.
    if (result.resolved_domain_kind === 'domain' && result.effective_data_domain_id) {
      try {
        const domain = await getDomain(result.effective_data_domain_id);
        if (current === revision) domainName.value = domain.name;
      } catch {
        if (current === revision)
          domainName.value = `Data domain ${result.effective_data_domain_id} (name unavailable)`;
      }
    }
  } catch {
    if (current === revision) error.value = 'Unable to load Asset details. Please retry.';
  }
}
watch(() => props.assetId, load, { immediate: true });
function assignmentLabel(origin: string | undefined) {
  // Provenance explains whether the assignment came from an Asset override or a container policy.
  return origin === 'group_rule'
    ? 'Filter Group rule'
    : origin === 'group_default'
      ? 'Filter Group default'
      : origin === 'rule'
        ? 'Container mapping'
        : origin === 'explicit'
          ? 'Explicit Asset override'
          : origin === 'source_default'
            ? 'Source default'
            : 'Policy default';
}
function valueText(value: JsonValue) {
  return value == null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value);
}
</script>

<template>
  <section class="source-card source-asset-details" aria-label="Asset details">
    <header class="source-card-heading">
      <h3>{{ asset?.name || 'Asset details' }}</h3>
      <button
        type="button"
        class="source-icon-button"
        aria-label="Close Asset details"
        @click="emit('close')"
      >
        <X :size="17" />
      </button>
    </header>
    <p v-if="error" role="alert" class="source-error">
      {{ error }} <button type="button" class="source-text-button" @click="load">Retry</button>
    </p>
    <template v-else-if="asset">
      <p class="source-asset-full-description">
        {{ asset.description || 'No description provided.' }}
      </p>
      <dl class="source-properties">
        <dt>Type</dt>
        <dd>{{ asset.asset_type.name }}</dd>
        <dt>Status</dt>
        <dd>{{ asset.status }}</dd>
        <dt>Effective data domain</dt>
        <dd>
          {{
            asset.resolved_domain_kind === 'enterprise_shared'
              ? 'Enterprise shared'
              : asset.resolved_domain_kind === 'unassigned'
                ? 'Unassigned'
                : domainName || `Data domain ${asset.effective_data_domain_id}`
          }}
        </dd>
        <dt>Assignment source</dt>
        <dd>
          {{ assignmentLabel(asset.assignment_origin)
          }}<template v-if="asset.filter_group_id"> · group #{{ asset.filter_group_id }}</template
          ><template v-if="asset.filter_group_policy_id">
            · group policy #{{ asset.filter_group_policy_id }}</template
          ><template v-if="asset.filter_group_rule_index != null">
            · group rule {{ asset.filter_group_rule_index + 1 }}</template
          ><template v-if="asset.assignment_policy_id">
            · source policy #{{ asset.assignment_policy_id }}</template
          ><template v-if="asset.assignment_rule_id">
            · rule #{{ asset.assignment_rule_id }}</template
          >
        </dd>
        <dt>Scan eligibility</dt>
        <dd>{{ asset.scan_eligible ? 'Included' : 'Excluded' }}</dd>
        <dt>Source identity</dt>
        <dd>{{ asset.external_qualified_name || '—' }}</dd>
        <template v-if="asset.ownership?.effective">
          <dt>Data Owner</dt>
          <dd>
            <UserLink
              :user-id="asset.ownership.effective.owner.id"
              :display-name="
                [
                  asset.ownership.effective.owner.firstname,
                  asset.ownership.effective.owner.lastname,
                ]
                  .filter(Boolean)
                  .join(' ') || asset.ownership.effective.owner.username
              "
            />
            <span v-if="asset.ownership.effective.asset_id !== asset.id">
              (inherited from {{ asset.ownership.effective.asset_name || 'another asset' }})
            </span>
          </dd>
        </template>
        <template v-for="attribute in asset.attributes.items" :key="attribute.attribute_type.id">
          <dt>{{ attribute.attribute_type.name }}</dt>
          <dd>{{ valueText(attribute.value) }}</dd>
        </template>
      </dl>
      <p v-if="asset.ownership?.conflicts?.length" role="alert" class="source-error">
        Ownership conflict: equally near ancestors have different Data Owners.
      </p>
      <SourceViewDefinition
        v-if="asset.asset_type.code === 'view'"
        :metadata="asset.metadata_json"
      />
      <a :href="`#assets/${asset.id}`">View asset and ownership details</a>
    </template>
    <p v-else class="source-skeleton" role="status">Loading Asset details...</p>
  </section>
</template>

<style scoped>
.source-asset-full-description {
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}
</style>
