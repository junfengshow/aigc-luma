import { useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { Download, Image as ImageIcon, LoaderCircle } from 'lucide-react'
import { request } from '../../lib/api'
import type { ModelConfig } from '../../lib/config'
import { readModelSettings } from '../settings/storage'
import { ImageApprovalDialog } from './ImageApprovalDialog'
import { ImageVersionCard } from './ImageVersionCard'
import { imageAssetUrl } from './types'
import type { ImageProjectData, ImageRequest, ImageVersion } from './types'

export function ImageProject({ runId, config, ready }: { runId: string; config: ModelConfig; ready: boolean }) {
  const [project, setProject] = useState<ImageProjectData | null>(null)
  const [error, setError] = useState('')
  const [requesting, setRequesting] = useState(false)
  const [productColor, setProductColor] = useState('')
  const [bannerColor, setBannerColor] = useState('')
  const [scene, setScene] = useState('')
  const [referenceId, setReferenceId] = useState('')
  const [review, setReview] = useState<ImageVersion | null>(null)
  const path = `/images/${runId}`
  const working = project?.versions.find((version) => version.status === 'queued' || version.status === 'running')
  const locked = requesting || Boolean(working)

  async function load() {
    try {
      setProject(await request<ImageProjectData>(path))
      setError('')
    } catch (error) {
      setError((error as Error).message)
    }
  }

  useEffect(() => { void load() }, [path])

  useEffect(() => {
    if (!working) return
    let stopped = false
    let timer: number
    async function poll() {
      try {
        const updated = await request<ImageProjectData>(path)
        if (stopped) return
        setProject(updated)
        setError('')
        if (!updated.versions.some((version) => version.status === 'queued' || version.status === 'running')) return
      } catch (error) {
        if (!stopped) setError((error as Error).message)
      }
      if (!stopped) timer = window.setTimeout(poll, 1500)
    }
    timer = window.setTimeout(poll, 850)
    return () => { stopped = true; window.clearTimeout(timer) }
  }, [working?.id, path])

  async function generate(data: ImageRequest) {
    if (locked || !ready) return
    setRequesting(true)
    setError('')
    const headers = new Headers({ 'Content-Type': 'application/json' })
    const settings = readModelSettings(config.credential_scope)
    if (settings.key) {
      headers.set('X-Image-API-Key', settings.key)
      headers.set('X-Image-Credential-Scope', config.credential_scope)
    }
    try {
      setProject(await request<ImageProjectData>(`${path}/versions`, {
        method: 'POST', headers, body: JSON.stringify({ ...data, model: settings.model }),
      }))
    } catch (error) {
      setError((error as Error).message)
    } finally {
      setRequesting(false)
    }
  }

  if (!project) return (
    <section className="card image-source">
      {error ? <div className="notice error" role="alert">{error} <button type="button" className="button secondary small" onClick={() => void load()}>重试</button></div>
        : <p className="mode-note">正在读取配图记录</p>}
    </section>
  )

  const { product, versions, approved_product_id: approvedProduct, approved_banner_id: approvedBanner, ai_label: label } = project
  const detailVersions = versions.filter((version) => version.kind === 'product')
  const bannerVersions = versions.filter((version) => version.kind === 'banner')
  const completed = detailVersions.filter((version) => version.status === 'completed')
  const reference = completed.find((version) => version.id === referenceId) ?? completed.at(-1)
  const recent = [...completed].reverse()
  const optimized = completed.find((version) => version.id === approvedProduct && version.reference_id)
    ?? recent.find((version) => version.reference_id === approvedProduct && version.reference_id)
    ?? recent.find((version) => version.reference_id)
  const base = completed.find((version) => version.id === optimized?.reference_id)
  const detailColor = productColor || product.colors[1] || product.colors[0]
  const heroColor = bannerColor || product.colors[0]
  const heroScene = scene || product.scenes[0]
  const canGenerate = ready && !locked

  function submitRevision(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const data = new FormData(event.currentTarget)
    if (reference) void generate({
      action: 'revise', reference_id: reference.id,
      issue: String(data.get('issue') ?? '').trim(),
      instruction: String(data.get('instruction') ?? '').trim(),
    })
  }

  function retry(version: ImageVersion) {
    if (version.kind === 'banner' && version.reference_id !== approvedProduct) return
    void generate({
      action: version.action, color: version.color ?? undefined, scene: version.scene ?? undefined,
      reference_id: version.reference_id ?? undefined, issue: version.issue ?? undefined,
      instruction: version.instruction ?? undefined,
    })
  }

  return (
    <>
      <section className="card image-source image-brief">
        <div className="card-heading">
          <div>
            <h2>{product.brand} · {product.name}</h2>
            <p>{product.category}</p>
          </div>
          {project.can_export && <a className="button primary" href={`/api${path}/download`}><Download size={16}/> 下载配图 ZIP</a>}
        </div>
        <div className="facts-preview">
          {Object.values(product.visual_facts).map((value, index) => <span key={index}>{String(value)}</span>)}
          {product.colors.map((value) => <span key={value}>{value}</span>)}
        </div>
        <dl className="image-source-titles">
          <dt>Blog</dt><dd>{project.titles.blog}</dd>
          <dt>详情页</dt><dd>{project.titles.product}</dd>
        </dl>
      </section>
      {error && <p className="notice error" role="alert">{error}</p>}
      {working && <div className="image-progress" aria-live="polite">
        <LoaderCircle size={16} className="spin"/> {working.kind === 'product' ? '详情图' : '横幅'} V{working.number} · {working.progress}
      </div>}

      <section className="card image-stage">
        <div className="card-heading"><h2>产品详情图 <span className="image-ratio">1:1</span></h2></div>
        <div className="image-controls">
          <ColorSelect label="详情图颜色" choices={product.colors} value={detailColor} onChange={setProductColor}/>
          <button className="button primary" type="button" disabled={!canGenerate}
            onClick={() => void generate({ action: 'product', color: detailColor })}>
            <ImageIcon size={16}/> {detailVersions.length ? '生成新首版' : '生成详情图'}
          </button>
        </div>
        {detailVersions.length > 0 && <div className="image-version-grid">
          {detailVersions.map((version) => <ImageVersionCard key={version.id} runId={runId} version={version}
            label={label} approved={version.id === approvedProduct}
            onReview={version.reference_id || completed.some((item) => item.reference_id === version.id)
              ? () => setReview(version) : undefined}
            onRetry={() => retry(version)} retryEnabled={canGenerate} locked={locked}/>)}
        </div>}
        {reference && (
          <form className="image-revision" onSubmit={submitRevision}>
            <h3>参考图优化</h3>
            <label className="image-field">参考版本
              <select value={reference.id} onChange={(event) => setReferenceId(event.target.value)}>
                {completed.map((version) => <option key={version.id} value={version.id}>V{version.number} · {version.color ?? '商品颜色'}</option>)}
              </select>
            </label>
            <label className="image-field">发现的问题
              <input name="issue" maxLength={360} required placeholder="例如袖口靠近画面边缘"/>
            </label>
            <label className="image-field">修改要求
              <textarea name="instruction" maxLength={360} required rows={2} placeholder="例如略微拉远，完整展示两侧袖口"/>
            </label>
            <div><button type="submit" className="button primary" disabled={!canGenerate}>生成优化版</button></div>
          </form>
        )}
        {base && optimized && <section className="image-comparison">
          <h3>优化前后</h3>
          <div className="image-compare-grid">
            {[base, optimized].map((version, index) => (
              <figure key={version.id}>
                <img src={imageAssetUrl(runId, version.id)} alt={version.alt} loading="lazy"/>
                <figcaption>{index === 0 ? '优化前' : '优化后'} · V{version.number}</figcaption>
              </figure>
            ))}
          </div>
          <dl><dt>问题</dt><dd>{optimized.issue}</dd><dt>改法</dt><dd>{optimized.instruction}</dd></dl>
        </section>}
      </section>

      <section className="card image-stage">
        <div className="card-heading"><h2>Blog 横幅 <span className="image-ratio">16:9</span></h2></div>
        {approvedProduct ? <div className="image-controls">
          <ColorSelect label="横幅颜色" choices={product.colors} value={heroColor} onChange={setBannerColor}/>
          <label className="image-field">场景
            <select value={heroScene} onChange={(event) => setScene(event.target.value)}>
              {product.scenes.map((value) => <option key={value}>{value}</option>)}
            </select>
          </label>
          <button type="button" className="button primary" disabled={!canGenerate}
            onClick={() => void generate({ action: 'banner', color: heroColor, scene: heroScene })}>
            <ImageIcon size={16}/> 生成横幅
          </button>
        </div> : <p className="mode-note">先完成详情图优化并定稿，横幅会使用定稿作参考。</p>}
        {bannerVersions.length > 0 && <div className="image-version-grid banner-versions">
          {bannerVersions.map((version) => <ImageVersionCard key={version.id} runId={runId} version={version}
            label={label} approved={version.id === approvedBanner}
            onReview={version.reference_id === approvedProduct ? () => setReview(version) : undefined}
            onRetry={() => retry(version)} retryEnabled={canGenerate && version.reference_id === approvedProduct} locked={locked}/>)}
        </div>}
      </section>

      {review && <ImageApprovalDialog version={review} path={path} onClose={() => setReview(null)}
        onSave={(updated) => { setProject(updated); setReview(null) }}/>}
    </>
  )
}

function ColorSelect({ label, choices, value, onChange }: {
  label: string; choices: string[]; value?: string; onChange: (value: string) => void
}) {
  if (!choices.length) return null
  return <label className="image-field">{label}
    <select value={value} onChange={(event) => onChange(event.target.value)}>
      {choices.map((choice) => <option key={choice}>{choice}</option>)}
    </select>
  </label>
}
