import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { X } from 'lucide-react'
import { readModelSettings, saveModelSettings } from './storage'
import type { StoredModelSettings } from './storage'
import type { Config } from '../../lib/config'

export type SettingsTarget = 'text' | 'image'

interface Props {
  config: Config
  target: SettingsTarget
  model: string
  onClose: () => void
  onSave: (target: SettingsTarget, settings: StoredModelSettings) => void
}

export function ModelSettings({ config, target, model, onClose, onSave }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [active, setActive] = useState(target)
  const [error, setError] = useState('')
  const image = active === 'image'
  const current = image ? config.image : config
  const options = Object.entries(current?.model_options ?? {})

  useEffect(() => {
    const panel = dialog.current
    panel?.showModal()
    panel?.querySelector<HTMLElement>('select, input')?.focus()
    return () => panel?.close()
  }, [])

  function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (!current) return
    const data = new FormData(event.currentTarget)
    const key = String(data.get('key') ?? '').trim()
    if (key && !/^[!-~]{1,512}$/.test(key)) {
      setError('请输入有效格式的 API Key。')
      return
    }
    const scope = current.credential_scope
    const selectedModel = String(data.get('model') ?? '').trim() || current.model
    if (image && !/^[A-Za-z0-9._-]{1,120}$/.test(selectedModel)) {
      setError('请输入有效的模型 ID 或推理接入点 ID。')
      return
    }
    const settings = {
      key: key || readModelSettings(scope).key,
      model: selectedModel === current.model ? undefined : selectedModel,
    }
    try {
      saveModelSettings(scope, settings)
    } catch {
      setError('当前浏览器无法访问站点存储，请允许站点存储后再保存。')
      return
    }
    onSave(active, settings)
  }

  return (
    <dialog ref={dialog} className="settings-dialog" aria-labelledby="model-settings-title"
      onCancel={(event) => { event.preventDefault(); onClose() }}
      onClick={(event) => { if (event.target === event.currentTarget) onClose() }}>
      <div className="settings-panel">
        <header className="settings-header">
          <h2 id="model-settings-title">模型设置</h2>
          <button type="button" className="settings-close" aria-label="关闭设置" onClick={onClose}><X size={18}/></button>
        </header>
        {config.mode === 'live' && config.image && <div className="settings-tabs" aria-label="模型类型">
          <button type="button" aria-pressed={!image} onClick={() => { setActive('text'); setError('') }}>语言模型</button>
          <button type="button" aria-pressed={image} onClick={() => { setActive('image'); setError('') }}>图像模型</button>
        </div>}
        {current && <form key={active} onSubmit={save}>
          {image ? (
            <div className="settings-model-field">
              <label htmlFor="model-id">模型或推理接入点 ID</label>
              <input id="model-id" name="model" list="image-models" maxLength={120}
                defaultValue={readModelSettings(current.credential_scope).model ?? current.model}
                aria-describedby="image-model-note"/>
              <datalist id="image-models">
                {options.map(([id, label]) => <option key={id} value={id} label={label}/>)}
              </datalist>
              <p id="image-model-note" className="mode-note">选择已开通的型号，或填写 ep- 开头的接入点 ID。</p>
            </div>
          ) : options.length > 0 ? (
            <div className="settings-model-field">
              <label htmlFor="model-id">模型</label>
              <select id="model-id" name="model" defaultValue={model}>
                {options.map(([id, label]) => (
                  <option key={id} value={id}>{label}{id === config.model ? '（默认）' : ''}</option>
                ))}
              </select>
            </div>
          ) : <dl className="settings-model"><dt>当前模型</dt><dd><code>{image ? current.model : model}</code></dd></dl>}
          <label htmlFor="model-key">{image ? '火山方舟 API Key' : 'API Key'}</label>
          <input id="model-key" name="key" type="password" maxLength={512}
            autoComplete="off" aria-describedby="model-key-note" />
          <p id="model-key-note" className="mode-note">Key 保存在当前浏览器中。留空时沿用已有 Key。</p>
          {error && <p className="notice error" role="alert">{error}</p>}
          <footer className="settings-actions">
            <button className="button secondary" type="button" onClick={onClose}>取消</button>
            <button className="button primary" type="submit">保存</button>
          </footer>
        </form>}
      </div>
    </dialog>
  )
}
