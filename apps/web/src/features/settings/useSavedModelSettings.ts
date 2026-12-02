import { useEffect, useState } from 'react'
import { modelSettingsStorageName, readModelSettings } from './storage'
import type { StoredModelSettings } from './storage'

export function useSavedModelSettings(scope: string | undefined) {
  const [settings, setSettings] = useState<StoredModelSettings>({})

  useEffect(() => {
    if (!scope) return
    const sync = () => setSettings(readModelSettings(scope))
    const syncOtherTab = (event: StorageEvent) => {
      if (event.key === null || event.key === modelSettingsStorageName(scope)) sync()
    }

    sync()
    window.addEventListener('storage', syncOtherTab)
    return () => window.removeEventListener('storage', syncOtherTab)
  }, [scope])

  return [settings, setSettings] as const
}
