export type ImageAction = 'product' | 'revise' | 'banner'
export type ImageKind = 'product' | 'banner'
export type ImageStatus = 'queued' | 'running' | 'completed' | 'failed'

export interface ImageRequest {
  action: ImageAction
  model?: string
  color?: string
  scene?: string
  reference_id?: string
  issue?: string
  instruction?: string
}

export interface ImageVersion {
  id: string
  action: ImageAction
  kind: ImageKind
  number: number
  status: ImageStatus
  progress: string
  error: string | null
  color: string | null
  scene: string | null
  width: number
  height: number
  reference_id: string | null
  issue: string | null
  instruction: string | null
  prompt: string
  parameters: Record<string, string | boolean>
  caption: string
  alt: string
}

export interface ImageProjectData {
  run_id: string
  product: {
    name: string
    brand: string
    category: string
    colors: string[]
    scenes: string[]
    visual_facts: Record<string, unknown>
  }
  titles: { blog: string; product: string }
  versions: ImageVersion[]
  approved_product_id: string | null
  approved_banner_id: string | null
  ai_label: string
  can_export: boolean
}

export const imageAssetUrl = (run: string, image: string) => `/api/images/${run}/versions/${image}/asset`
