import type { WorkflowMode } from '../../lib/config'

export type Scenario = 'normal' | 'unsupported' | 'missing'

export interface ProductJson {
  dataset_id?: string
  brand: { name: string }
  product: {
    id: string
    name: string
    category: string
    facts: Record<string, unknown>
    target_scenarios?: string[]
  }
  content_requests?: { blog?: { topic?: string } }
}

export interface Dataset {
  id: string
  input: ProductJson
}

export type Stage = 'parse' | 'plan' | 'generate' | 'review' | 'polish' | 'verify' | 'export'
export type Status = 'queued' | 'running' | 'completed' | 'blocked' | 'failed'
export type PageKey = 'blog' | 'product'

export interface Progress {
  stage: Stage
  message: string
  time: string
}

export interface Claim {
  page: PageKey
  quote: string
  paths: string[]
  verdict: 'supported' | 'unsupported'
  reason: string
}

export interface Check {
  id: string
  label: string
  passed: boolean
  detail: string
}

export interface Page {
  markdown: string
  path: string
  word_count: number
  faq_count: number
  meta_title: string
  meta_description: string
  json_ld: Record<string, unknown> | null
}

export interface RunResult {
  pages: Record<PageKey, Page>
  plan: Record<PageKey, { angle: string; headings: string[]; questions: string[] }>
  checks: Check[]
  claims: Claim[]
  issues: { page: PageKey; code: string; message: string }[]
  edits: { page: PageKey; before: string; after: string; reason: string }[]
  trace: { action: string; summary: string; paths: string[]; values?: Record<string, unknown> }[]
  missing: string[]
  revisions: number
}

export interface RunSummary {
  id: string
  status: Status
  created_at: string
  dataset: string
  scenario: Scenario
  mode: WorkflowMode
  model: string
}

export interface Run extends RunSummary {
  progress: Progress[]
  result: RunResult | null
  error: string | null
}

export const scenarioLabels: Record<Scenario, string> = {
  normal: '正常生成',
  unsupported: '诱导虚构卖点',
  missing: '缺失价格与洗护',
}

export const statusLabels: Record<Status, string> = {
  queued: '排队中',
  running: '运行中',
  completed: '已完成',
  blocked: '核查未通过',
  failed: '运行失败',
}

export const stageLabels: Record<Stage, string> = {
  parse: '解析商品',
  plan: '内容规划',
  generate: '生成双页',
  review: 'Agent 审稿',
  polish: '英文润色',
  verify: '最终核验',
  export: '打包输出',
}
