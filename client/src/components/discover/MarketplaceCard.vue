<script setup lang="ts">
import EntityIcon from '../shared/EntityIcon.vue';
import type { SampleDomain, SampleProduct } from '../../data/marketplace';
import MarketplaceIcon from '../shared/MarketplaceIcon.vue';
import EntityIconBadge from '../shared/EntityIconBadge.vue';
import { computed } from 'vue';

const props = defineProps<{ item: SampleDomain | SampleProduct; domainIcon?: string | null }>();
defineEmits<{ navigate: [route: string] }>();
const destination = computed(() =>
  props.item.kind === 'domain' && props.domainIcon !== undefined
    ? `domains/${props.item.id}`
    : props.item.kind === 'product' && /^\d+$/.test(props.item.id)
      ? `products/${props.item.id}`
      : `${props.item.kind}/${props.item.id}`,
);
</script>

<template>
  <article
    class="card"
    :class="[`card--${item.kind === 'domain' ? 'spacious' : 'compact'}`, `${item.kind}-card`]"
  >
    <div class="card-top">
      <EntityIconBadge v-if="item.kind === 'product'" entity-type="data_product" size="small" />
      <EntityIcon
        v-else
        entity-type="data_domain"
        size="lg"
        variant="soft"
        class="icon-container"
      />
      <span
        v-if="item.kind === 'product'"
        class="badge"
        :class="item.status === 'Certified' ? 'badge-success' : 'badge-warning'"
      >
        <MarketplaceIcon :name="item.status === 'Certified' ? 'check' : 'clock'" />{{ item.status }}
      </span>
    </div>
    <h3>
      <a
        class="card__primary-link"
        :href="`#${destination}`"
        @click.prevent="$emit('navigate', destination)"
        >{{ item.name }}</a
      >
    </h3>
    <p class="card-description">{{ item.description }}</p>
    <div class="card-footer">
      <span v-if="item.kind === 'domain'" class="metadata">{{ item.count }} data products</span>
      <span v-else class="metadata">{{ item.domain }} &middot; Updated {{ item.date }}</span>
      <MarketplaceIcon name="arrow" class="card-arrow icon-small" />
    </div>
  </article>
</template>
