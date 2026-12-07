import type { Component } from 'vue'

export interface EntityIconOption {
  key: string
  label: string
  keywords: string[]
  icon: Component | string
}
