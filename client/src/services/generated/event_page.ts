import type { EventRead } from './event_read'

export interface EventPage {
  items: EventRead[]
  next_cursor: number | null
}
