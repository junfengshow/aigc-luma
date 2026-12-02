import { useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { X } from 'lucide-react'
import { request } from '../../lib/api'
import type { ImageProjectData, ImageVersion } from './types'

export function ImageApprovalDialog({ version, path, onClose, onSave }: {
  version: ImageVersion; path: string; onClose: () => void; onSave: (data: ImageProjectData) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)
  useEffect(() => {
    const panel = dialog.current
    panel?.showModal()
    return () => panel?.close()
  }, [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (submitting) return
    const data = new FormData(event.currentTarget)
    setSubmitting(true)
    setError('')
    try {
      onSave(await request<ImageProjectData>(`${path}/versions/${version.id}/approve`, {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({
          caption: String(data.get('caption') ?? ''),
          alt: String(data.get('alt') ?? ''),
          reviewed: data.has('reviewed'),
        }),
      }))
    } catch (error) {
      setError((error as Error).message)
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <dialog ref={dialog} className="settings-dialog" aria-labelledby="image-approval-title"
      onCancel={(event) => { event.preventDefault(); if (!submitting) onClose() }}>
      <form className="settings-panel image-approval" onSubmit={(event) => void submit(event)}>
        <header className="settings-header">
          <h2 id="image-approval-title">审核 V{version.number}</h2>
          <button type="button" className="settings-close" aria-label="关闭审核" onClick={onClose} disabled={submitting}><X size={18}/></button>
        </header>
        <label className="image-field">英文图注<textarea name="caption" rows={2} defaultValue={version.caption} maxLength={360} required/></label>
        <label className="image-field">英文 Alt Text<textarea name="alt" rows={2} defaultValue={version.alt} maxLength={360} required/></label>
        <label className="image-confirmation"><input type="checkbox" name="reviewed" required/>
          已核对商品颜色、款式、材质和图注
        </label>
        {error && <p className="notice error" role="alert">{error}</p>}
        <footer className="settings-actions">
          <button className="button secondary" type="button" onClick={onClose} disabled={submitting}>取消</button>
          <button className="button primary" type="submit" disabled={submitting}>确认定稿</button>
        </footer>
      </form>
    </dialog>
  )
}
