import { Check, Download, Image as ImageIcon, LoaderCircle } from 'lucide-react'
import { imageAssetUrl } from './types'
import type { ImageVersion } from './types'

export function ImageVersionCard({ runId, version, label, approved, onReview, onRetry, retryEnabled, locked }: {
  runId: string; version: ImageVersion; label: string; approved: boolean; onReview?: () => void;
  onRetry: () => void; retryEnabled: boolean; locked: boolean
}) {
  const done = version.status === 'completed'
  return (
    <article className="image-version">
      <div className={`image-preview ${version.kind}`}>
        {done ? <img src={imageAssetUrl(runId, version.id)} alt={version.alt} loading="lazy"/>
          : <div>{version.status === 'failed' ? <ImageIcon size={23}/> : <LoaderCircle size={23} className="spin"/>}{version.progress}</div>}
        {done && <span className="image-ai-tag">{label}</span>}
      </div>
      <div className="image-version-body">
        <div className="image-version-heading"><strong>V{version.number}{version.color ? ` · ${version.color}` : ''}</strong>
          {approved && <span className="claim-badge"><Check size={13}/> 已定稿</span>}
        </div>
        <p className="mode-note">{version.width} × {version.height}{version.scene ? ` · ${version.scene}` : ''}</p>
        {version.error && <p className="notice error">{version.error}</p>}
        {done && <p className="image-caption" lang="en">{version.caption}</p>}
        <div className="actions">
          {done && onReview && <button className="button secondary small" type="button" onClick={onReview} disabled={locked}>
            {approved ? '编辑图注' : '审核与定稿'}
          </button>}
          {version.status === 'failed' && <button className="button secondary small" type="button" disabled={!retryEnabled} onClick={onRetry}>重试</button>}
          {done && <a className="button secondary small" href={imageAssetUrl(runId, version.id)} download><Download size={13}/> PNG</a>}
        </div>
        <details className="image-parameters">
          <summary>Prompt 与参数</summary>
          <p lang="en">{version.prompt}</p>
          <pre>{JSON.stringify(version.parameters, null, 2)}</pre>
          {done && <p lang="en">Alt text — {version.alt}</p>}
        </details>
      </div>
    </article>
  )
}
