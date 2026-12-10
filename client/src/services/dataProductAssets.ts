import { request } from './auth'
import { listAssetTypes } from './assets'
import type { DataProductAssetLinkRequest } from './generated/data_product_asset_link_request'
import type { DataProductAssetResponse } from './generated/data_product_asset_response'
import type { DataProductAssetPage } from './generated/data_product_asset_page'
import type { AvailableDataProductAssetResponse } from './generated/available_data_product_asset_response'
import type { AvailableDataProductAssetPage } from './generated/available_data_product_asset_page'

export type DataProductAsset = DataProductAssetResponse
export type AvailableDataProductAsset = AvailableDataProductAssetResponse

// Resolve the stable type code so renamed catalogue labels cannot affect output eligibility.
export async function getProductTableTypeId(): Promise<number | undefined> {
  const page = await listAssetTypes()
  return page.items.find((type) => type.code === 'table')?.id
}

export type DataFormat = 'structured' | 'unstructured'

export interface DataProductAssetListOptions {
  dataFormat?: DataFormat
  domainId?: number
  search?: string
  assetTypeId?: number
  sourceSystemId?: number
  includeSources?: boolean
  availableOnly?: boolean
  status?: AvailableDataProductAsset['status']
  offset?: number
  limit?: number
}

function paramsFor(options: DataProductAssetListOptions): URLSearchParams {
  const params = new URLSearchParams({
    offset: String(options.offset ?? 0),
    limit: String(options.limit ?? 25),
  })
  // Domain ownership is resolved by the server before pagination.
  if (options.domainId !== undefined) params.set('domain_id', String(options.domainId))
  if (options.dataFormat === 'unstructured') params.set('data_format', options.dataFormat)
  if (options.search) params.set('search', options.search)
  if (options.assetTypeId !== undefined) params.set('asset_type_id', String(options.assetTypeId))
  if (options.sourceSystemId !== undefined)
    params.set('source_system_id', String(options.sourceSystemId))
  if (options.includeSources) params.set('include_sources', 'true')
  if (options.availableOnly) params.set('available_only', 'true')
  if (options.status) params.set('status', options.status)
  return params
}

export function listDataProductAssets(
  productId: number,
  options: DataProductAssetListOptions = {},
): Promise<DataProductAssetPage> {
  return request<DataProductAssetPage>(
    `/data-products/${productId}/assets?${paramsFor(options)}`,
    'GET',
  )
}

export function listAvailableDataProductAssets(
  productId: number | undefined,
  options: DataProductAssetListOptions = {},
  signal?: AbortSignal,
): Promise<AvailableDataProductAssetPage> {
  // Unsaved independent Products use the same eligibility response without a fictional Product ID.
  const path =
    productId === undefined
      ? '/data-products/available-assets'
      : `/data-products/${productId}/available-assets`
  return request<AvailableDataProductAssetPage>(
    `${path}?${paramsFor(options)}`,
    'GET',
    undefined,
    undefined,
    signal,
  )
}

export function linkDataProductAsset(
  productId: number,
  assetId: number,
): Promise<DataProductAsset> {
  const data: DataProductAssetLinkRequest = { asset_id: assetId }
  return request<DataProductAsset>(`/data-products/${productId}/assets`, 'POST', data)
}

export function unlinkDataProductAsset(productId: number, assetId: number): Promise<void> {
  return request<void>(`/data-products/${productId}/assets/${assetId}`, 'DELETE')
}

// Keep the complete physical path visible without exposing technical locator syntax.
export function okfBundlePath(locator: string | null | undefined): string {
  const match = /^unity_catalog:\/\/[^/]+\/(.+)$/.exec(locator ?? '')
  if (!match?.[1]) return ''
  try {
    return (
      '/Volumes/' +
      match[1]
        .split('/')
        .map((part) => decodeURIComponent(part.replace(/^:volume:/, '')))
        .join('/')
    )
  } catch {
    return locator ?? ''
  }
}
