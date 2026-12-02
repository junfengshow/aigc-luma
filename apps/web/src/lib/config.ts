export type WorkflowMode = 'demo' | 'live'

export interface ModelConfig {
  model: string
  ready: boolean
  credential_scope: string
  model_options?: Record<string, string>
}

export interface Config extends ModelConfig {
  mode: WorkflowMode
  image: ModelConfig
}
