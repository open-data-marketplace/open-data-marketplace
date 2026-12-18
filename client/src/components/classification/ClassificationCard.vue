<script setup lang="ts">
import { useContributionAccess } from '../../composables/useContributionAccess';
import { ref, useId } from 'vue';
import { Shield, Info } from '@lucide/vue';
import { lazyComponent } from '../shared/lazyComponent';
import {
  classificationEntityLabels,
  type EffectiveClassification,
  type TargetReference,
} from '../../services/classifications';
import ClassificationBadge from './ClassificationBadge.vue';
import ClassificationInheritanceSources from './ClassificationInheritanceSources.vue';
// The shared button treatment must be available before the lazily loaded management dialog opens.
import '../shared/dialog-controls.css';
import './classification.css';
const ManageClassificationDialog = lazyComponent(() => import('./ManageClassificationDialog.vue'));
const props = defineProps<{
  target: TargetReference;
  entityName: string;
  assetType?: string;
  result?: EffectiveClassification;
  loading: boolean;
  error: string;
  canManage?: boolean;
  compact?: boolean;
  sidebar?: boolean;
}>();
const emit = defineEmits<{ retry: []; saved: [] }>();
const editing = ref(false);
// Sidebar readers can expand the full inheritance evidence without opening management.
const detailsOpen = ref(false);
const detailsId = useId();
const notice = ref('');
function openManagement() {
  // A surrounding impact banner can open the same checked management dialog.
  if (!props.canManage || (props.target.target_type !== 'TAG' && !contributions.allowed.value))
    return;
  editing.value = true;
  notice.value = '';
}
defineExpose({ openManagement });
function saved() {
  // One parent-owned batch refresh updates the title, card and all visible column badges together.
  editing.value = false;
  notice.value = 'Classification updated.';
  emit('saved');
}
// Shared Tag definitions remain global; record assignments follow Catalog foundation in their accountable domain.
const contributions = useContributionAccess(
  () =>
    props.target.target_type === 'CRITICAL_DATA_ELEMENT'
      ? 'critical_data_element'
      : props.target.target_type === 'DATA_PRODUCT'
        ? 'data_product'
        : 'data_asset',
  () => ({ resourceId: props.target.target_id }),
  'manage_classification',
  () => !!props.canManage && props.target.target_type !== 'TAG',
);
</script>
<template>
  <section
    class="classification-card"
    :class="{ 'classification-card--compact': compact, 'classification-card--sidebar': sidebar }"
    aria-label="Data classification"
    :aria-busy="loading"
  >
    <div class="classification-heading">
      <h2><Shield v-if="sidebar" aria-hidden="true" />Data classification</h2>
      <button
        v-if="sidebar"
        class="classification-link"
        type="button"
        aria-label="View classification details"
        :aria-expanded="detailsOpen"
        :aria-controls="detailsId"
        @click="detailsOpen = !detailsOpen"
      >
        {{ detailsOpen ? 'Less' : 'Details' }} <span aria-hidden="true">→</span>
      </button>
      <button
        v-if="
          canManage &&
          (target.target_type === 'TAG' || contributions.allowed.value) &&
          result &&
          !loading
        "
        class="tag-button"
        type="button"
        @click="
          editing = true;
          notice = '';
        "
      >
        Manage classification
      </button>
    </div>
    <p v-if="loading" class="classification-caption" role="status">Loading classification…</p>
    <p v-else-if="error" class="tag-error" role="alert">
      {{ error }}
      <button class="classification-link" type="button" @click="emit('retry')">
        Retry classification
      </button>
    </p>
    <template v-else-if="result">
      <div v-if="compact" class="classification-direct-summary">
        <ClassificationBadge
          linked
          direct
          :result="result"
          :code="result.direct_classification?.code ?? 'UNCLASSIFIED'"
        />
        <p class="classification-caption">Direct classification</p>
      </div>
      <dl v-else class="classification-levels">
        <div>
          <dt>{{ sidebar ? 'Effective' : 'Effective classification' }}</dt>
          <dd>
            <ClassificationBadge
              linked
              :result="result"
              :code="result.effective_classification.code"
              :prominent="!sidebar"
            >
              <template v-if="target.target_type === 'DATA_PRODUCT'" #explanation>
                <p>Highest applicable classification takes precedence.</p>
                <p>
                  Applicable confidentiality propagates to linked Data Assets, including labels
                  inherited from Tags. Asset labels do not propagate back to this Product.
                </p>
              </template>
            </ClassificationBadge>
          </dd>
        </div>
        <div>
          <dt>{{ sidebar ? 'Direct' : 'Direct classification' }}</dt>
          <dd>
            <ClassificationBadge
              linked
              direct
              :result="result"
              v-if="result.direct_classification"
              :code="result.direct_classification.code"
            /><span v-else class="classification-caption">Not assigned</span>
          </dd>
        </div>
      </dl>
      <p v-if="sidebar" class="classification-sidebar-note">
        <Info aria-hidden="true" />{{
          assetType === 'table'
            ? 'Applies to contained columns'
            : assetType === 'database'
              ? 'Applies to descendant tables and columns'
              : 'Highest applicable classification applies'
        }}
      </p>
      <div v-if="!sidebar || detailsOpen" :id="sidebar ? detailsId : undefined">
        <ClassificationInheritanceSources v-if="!compact" :result="result" />
        <p v-if="!compact && target.target_type !== 'DATA_PRODUCT'" class="classification-caption">
          Highest applicable classification takes precedence.
        </p>
        <p v-if="target.target_type === 'CRITICAL_DATA_ELEMENT'" class="classification-caption">
          Confidentiality propagates through this CDE’s Business Term mappings to linked Data
          Assets. Criticality is separate.
        </p>
        <p v-else-if="target.target_type === 'TAG' && !compact" class="classification-caption">
          Tag confidentiality may propagate to directly tagged Data Assets, CDEs and Data Products,
          then to their supported descendants.
        </p>
        <p v-if="assetType === 'database'" class="classification-caption">
          Database classifications propagate to descendant tables and columns.
        </p>
        <p v-else-if="assetType === 'table'" class="classification-caption">
          Table classifications propagate to contained columns.
        </p>
      </div>
    </template>
    <p v-else class="classification-caption">Classification is unavailable.</p>
    <p v-if="notice" class="classification-caption" role="status">{{ notice }}</p>
    <!-- Editors can include guidance about when classification changes are saved. -->
    <slot />
    <ManageClassificationDialog
      v-if="editing"
      :key="`${target.target_type}:${target.target_id}`"
      :target="target"
      :entity-name="entityName"
      :entity-label="classificationEntityLabels[target.target_type]"
      @close="editing = false"
      @saved="saved"
    />
  </section>
</template>
