import type { CDEResponse } from './cderesponse'

export interface CDEPage {
  items: CDEResponse[]
  total: number
  offset: number
  limit: number
}
