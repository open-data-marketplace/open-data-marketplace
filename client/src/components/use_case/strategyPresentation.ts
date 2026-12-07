import type { Component } from 'vue'
import {
  Landmark,
  ShieldCheck,
  ChartNoAxesColumnIncreasing,
  Users,
  RefreshCw,
  HeartPulse,
  Trophy,
} from '@lucide/vue'
import type { StrategicDriverCode } from '../../services/generated/strategic_driver_code'
import type { StrategicImportance } from '../../services/generated/strategic_importance'

// Strategic criticality is a manual assessment, independent of Business Value benefits.
export const importanceLevels: Record<
  StrategicImportance,
  { label: string; description: string; tone: 'danger' | 'warning' | 'info' | 'neutral' }
> = {
  critical: {
    label: 'Critical',
    description:
      'Essential to critical operations, regulatory obligations or major enterprise objectives. Failure could have severe consequences.',
    tone: 'danger',
  },
  high: {
    label: 'High',
    description:
      'Makes a major contribution to important objectives, transformation or competitive differentiation.',
    tone: 'warning',
  },
  medium: {
    label: 'Medium',
    description:
      'Delivers meaningful improvements without being essential to enterprise strategic execution.',
    tone: 'info',
  },
  low: {
    label: 'Low',
    description: 'Supports localized improvements or operational convenience.',
    tone: 'neutral',
  },
}

// Driver icons identify the registered business motivation; they do not assign priority or calculate importance.
export const strategicDriverIcons: Record<StrategicDriverCode, Component> = {
  regulatory_compliance: Landmark,
  operational_resilience: HeartPulse,
  financial_performance: ChartNoAxesColumnIncreasing,
  customer_experience: Users,
  risk_management: ShieldCheck,
  strategic_transformation: RefreshCw,
  competitive_advantage: Trophy,
}
