import domain from '../../assets/hero-data-domain-calm.svg?no-inline'
import application from '../../assets/hero-application-domain-calm.svg?no-inline'
import product from '../../assets/hero-data-product-calm.svg?no-inline'
import useCase from '../../assets/hero-use-case-calm.svg?no-inline'
import source from '../../assets/hero-source-system-calm.svg?no-inline'
import critical from '../../assets/hero-critical-data-element-calm.svg?no-inline'
import asset from '../../assets/hero-data-asset-calm.svg?no-inline'
import glossary from '../../assets/hero-glossary-calm.svg?no-inline'
import businessTerm from '../../assets/hero-business-term-calm.svg?no-inline'
import businessLayer from '../../assets/hero-business-layer-calm.svg?no-inline'
import dataIssue from '../../assets/hero-data-issue-calm.svg?no-inline'
import tag from '../../assets/hero-tag-calm.svg?no-inline'
import classification from '../../assets/hero-classification-calm.svg?no-inline'
import dataQuality from '../../assets/hero-data-quality-calm.svg?no-inline'
import dataUseContract from '../../assets/hero-data-use-contract-calm.svg?no-inline'
import users from '../../assets/hero-users-calm.svg?no-inline'
import maturity from '../../assets/hero-data-management-maturity-calm.svg?no-inline'
import logicalDataModels from '../../assets/hero-logical-data-models.svg?no-inline'
import businessRules from '../../assets/hero-business-rule-calm.svg?no-inline'

export type HeroVariant = 'photographic' | 'graphical' | 'neutral'
export type HeroSize = 'compact' | 'standard' | 'expanded'
export type HeroFamily =
  | 'domain'
  | 'application-domain'
  | 'product'
  | 'use-case'
  | 'source-system'
  | 'critical-data-element'
  | 'asset'
  | 'glossary'
  | 'business-layer'
  | 'business-term'
  | 'user'
  | 'tag'
  | 'classification'
  | 'data-quality'
  | 'data-issue'
  | 'data-use-contract'
  | 'data-management-maturity'
  | 'logical-data-model'
  | 'business-rule'

// Family imagery is presentation-only; pages retain entity data, permissions and navigation.
export const heroFamilies: Record<
  HeroFamily,
  { variant: HeroVariant; image?: string; artwork?: 'calm' }
> = {
  domain: { variant: 'graphical', image: domain, artwork: 'calm' },
  'application-domain': { variant: 'graphical', image: application, artwork: 'calm' },
  product: { variant: 'graphical', image: product, artwork: 'calm' },
  'use-case': { variant: 'graphical', image: useCase, artwork: 'calm' },
  'source-system': { variant: 'graphical', image: source, artwork: 'calm' },
  'critical-data-element': { variant: 'graphical', image: critical, artwork: 'calm' },
  asset: { variant: 'graphical', image: asset, artwork: 'calm' },
  glossary: { variant: 'graphical', image: glossary, artwork: 'calm' },
  'business-term': { variant: 'graphical', image: businessTerm, artwork: 'calm' },
  'business-layer': { variant: 'graphical', image: businessLayer, artwork: 'calm' },
  user: { variant: 'graphical', image: users, artwork: 'calm' },
  tag: { variant: 'graphical', image: tag, artwork: 'calm' },
  classification: { variant: 'graphical', image: classification, artwork: 'calm' },
  'data-quality': { variant: 'graphical', image: dataQuality, artwork: 'calm' },
  'data-issue': { variant: 'graphical', image: dataIssue, artwork: 'calm' },
  'data-use-contract': { variant: 'graphical', image: dataUseContract, artwork: 'calm' },
  'data-management-maturity': { variant: 'graphical', image: maturity, artwork: 'calm' },
  'logical-data-model': { variant: 'graphical', image: logicalDataModels },
  'business-rule': { variant: 'graphical', image: businessRules, artwork: 'calm' },
}
