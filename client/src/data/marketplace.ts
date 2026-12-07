export interface SampleDomain {
  kind: 'domain'
  id: string
  name: string
  description: string
  count: number
  icon: string
}

export interface SampleProduct {
  kind: 'product'
  id: string
  name: string
  description: string
  status: string
  domain: string
  date: string
  icon: string
}

export const sampleDomains: SampleDomain[] = [
  {
    kind: 'domain',
    id: 'finance',
    name: 'Finance',
    description: 'Financial performance, planning and regulatory reporting.',
    count: 24,
    icon: 'chart',
  },
  {
    kind: 'domain',
    id: 'risk',
    name: 'Risk',
    description: 'Risk data, models and monitoring.',
    count: 18,
    icon: 'shield',
  },
  {
    kind: 'domain',
    id: 'hr',
    name: 'HR',
    description: 'People, organisation and talent data.',
    count: 12,
    icon: 'users',
  },
  {
    kind: 'domain',
    id: 'international',
    name: 'International',
    description: 'Data for our international markets.',
    count: 32,
    icon: 'globe',
  },
  {
    kind: 'domain',
    id: 'non-life',
    name: 'Non-life',
    description: 'Insurance, claims and portfolio data.',
    count: 16,
    icon: 'umbrella',
  },
]

export const sampleProducts: SampleProduct[] = [
  {
    kind: 'product',
    id: 'customer-360',
    name: 'Customer 360',
    status: 'Certified',
    description: 'Trusted customer data for a 360\u00b0 view across products and touchpoints.',
    domain: 'Customer',
    date: '2 Oct 2024',
    icon: 'database',
  },
  {
    kind: 'product',
    id: 'finance-reporting',
    name: 'Finance Reporting',
    status: 'Certified',
    description: 'Standardised financial data for management and regulatory reporting.',
    domain: 'Finance',
    date: '30 Sep 2024',
    icon: 'chart',
  },
  {
    kind: 'product',
    id: 'non-life-policy',
    name: 'Non-life Policy Data',
    status: 'In review',
    description: 'Policy, premium and coverage data for non-life business.',
    domain: 'Non-life',
    date: '18 Sep 2024',
    icon: 'files',
  },
]
