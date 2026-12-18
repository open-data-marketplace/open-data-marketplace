import { sourceList } from '../technical_metadata/destinations'
import type { EntityIdentity } from '../shared/entityVisuals'

// Catalogue destinations share the existing hash dispatcher contract.
export interface NavigationItem {
  section: string
  label: string
  route?: string
  description?: string
  entityType?: EntityIdentity
  icon?: string
  dropdownOnly?: boolean
}
export const primaryNavigation: readonly NavigationItem[] = [
  {
    section: 'discover',
    route: 'discover',
    label: 'Home',
    icon: 'globe',
  },
  {
    section: 'products',
    route: 'products',
    label: 'Data products',
    entityType: 'data_product',
    description: 'Find and reuse governed data products',
  },
  {
    section: 'use-cases',
    route: 'use-cases',
    label: 'Use cases',
    entityType: 'use_case',
    description: 'Explore how data creates business value',
  },
  {
    section: 'assets',
    route: 'assets',
    label: 'Data assets',
    entityType: 'data_asset',
    description: 'Browse the data asset catalogue',
  },
  {
    section: 'glossary',
    route: 'glossary',
    label: 'Glossaries',
    entityType: 'glossary',
    description: 'Explore shared business vocabulary',
  },
]
export const dropdownNavigation: readonly { label: string; items: readonly NavigationItem[] }[] = [
  {
    label: 'Governance',
    items: [
      {
        section: 'business-rules',
        route: 'business-rules',
        label: 'Business rules',
        description: 'Discover governed requirements and their implementation',
        entityType: 'business_rule',
        dropdownOnly: true,
      },
      {
        section: 'data-issues',
        route: 'data-issues',
        label: 'Data issues',
        description: 'Track ownership and resolve data gaps',
        entityType: 'data_issue',
      },
      {
        section: 'data-quality',
        route: 'data-quality',
        label: 'Data quality',
        description: 'Monitor the health and reliability of data assets',
        entityType: 'data_quality',
      },
      {
        section: 'business-layer',
        route: 'business-layer',
        label: 'Business layer',
        description: 'Explore business objects, attributes and Collections',
        entityType: 'business_layer',
      },
      {
        section: 'business-terms',
        route: 'business-terms',
        label: 'Business terms',
        description: 'Browse public business terminology',
        entityType: 'business_term',
      },
      {
        section: 'critical-data-elements',
        route: 'critical-data-elements',
        label: 'Critical data elements',
        description: 'Key data for risk, regulatory and reporting',
        entityType: 'critical_data_element',
      },
      {
        section: 'classifications',
        route: 'classifications',
        label: 'Classifications',
        description: 'Data classification framework',
        entityType: 'classification',
      },
      {
        section: 'tags',
        route: 'tags',
        label: 'Tags',
        description: 'Organise and discover data assets',
        entityType: 'tag',
      },
    ],
  },
  {
    label: 'Architecture',
    items: [
      {
        section: 'domains',
        route: 'domains',
        label: 'Data domains',
        description: 'Business-aligned data domains',
        entityType: 'data_domain',
      },
      {
        section: 'application-domains',
        route: 'application-domains',
        label: 'Application domains',
        description: 'Source systems and application areas',
        entityType: 'application_domain',
      },
      {
        section: 'source-systems',
        route: sourceList,
        label: 'Source Systems',
        description: 'Browse source systems and their technical metadata',
        entityType: 'source_system',
        dropdownOnly: true,
      },
      {
        section: 'logical-data-models',
        route: 'logical-data-models',
        label: 'Logical data models',
        description: 'Browse published logical structures and their entities',
        entityType: 'logical_data_model',
      },
    ],
  },
  {
    label: 'Integration',
    items: [
      {
        section: 'developer-portal',
        route: 'developer-portal',
        label: 'Developer portal',
        description: 'Build integrations with Marketplace APIs',
        icon: 'document',
        dropdownOnly: true,
      },
    ],
  },
]
