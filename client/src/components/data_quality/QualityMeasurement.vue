<script setup lang="ts">
import type { DataQualityResultRead } from '../../services/dataQuality';
import { qualityMeasurement } from './qualityPresentation';
defineProps<{ result?: DataQualityResultRead | null }>();
</script>
<template>
  <span>{{ qualityMeasurement(result) }}</span>
  <details v-if="result?.measured_value_json != null">
    <summary>Measurement details</summary>
    <pre>{{ JSON.stringify(result.measured_value_json, null, 2) }}</pre>
  </details>
</template>
