export interface StoredModelSettings {
  key?: string
  model?: string
}

export function modelSettingsStorageName(scope: string): string {
  return `geo-studio.model-api-key.${scope}`
}

export function readModelSettings(scope: string): StoredModelSettings {
  try {
    const value = localStorage.getItem(modelSettingsStorageName(scope))
    if (!value) return {}
    // 新设置在 JSON 前加换行，旧版保存的 Key 不含换行。
    return value.startsWith('\n') ? JSON.parse(value) as StoredModelSettings : { key: value }
  } catch {
    return {}
  }
}

export function saveModelSettings(scope: string, settings: StoredModelSettings): void {
  localStorage.setItem(modelSettingsStorageName(scope), `\n${JSON.stringify(settings)}`)
}
