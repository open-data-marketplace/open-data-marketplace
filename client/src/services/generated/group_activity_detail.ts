import type { GroupActivityFilter } from './group_activity_filter'

export interface GroupActivityDetail {
  kind: 'added' | 'removed' | 'edited' | 'recorded' | 'field'
  label: string
  before_filter?: GroupActivityFilter | null
  after_filter?: GroupActivityFilter | null
  before_text?: string | null
  after_text?: string | null
}
