import { useRef } from 'react'
import type { ChangeEvent } from 'react'
import { Database, LoaderCircle, Play, Upload } from 'lucide-react'
import { scenarioLabels } from './types'
import type { Dataset, ProductJson, Scenario } from './types'

const scenarios = Object.keys(scenarioLabels) as Scenario[]

export interface UploadedProduct {
  name: string
  data: ProductJson
}

interface Props {
  datasets: Dataset[]
  selected: string
  upload: UploadedProduct | null
  product: ProductJson | undefined
  scenario: Scenario
  formError: string
  busy: boolean
  modelReady: boolean
  localMode: boolean
  onSelect: (id: string) => void
  onUpload: (upload: UploadedProduct) => void
  onScenario: (scenario: Scenario) => void
  onError: (message: string) => void
  onStart: () => void
}

function factDisplay(fact: unknown): string {
  if (Array.isArray(fact)) return fact.map(factDisplay).join(' · ')
  if (fact && typeof fact === 'object') {
    const record = fact as Record<string, unknown>
    return 'currency' in record && 'value' in record ? `${record.currency} ${record.value}` : JSON.stringify(fact)
  }
  return fact == null ? '—' : String(fact)
}

function uploadedProduct(text: string): ProductJson {
  const value = JSON.parse(text) as ProductJson
  if (typeof value?.brand?.name !== 'string' || typeof value?.product?.name !== 'string'
    || typeof value.product.category !== 'string' || !value.product.facts || typeof value.product.facts !== 'object'
    || Array.isArray(value.product.facts)) {
    throw new Error('请上传包含 brand.name、product.name、product.category 和 product.facts 的商品 JSON。')
  }
  return value
}

export function ProductInput({
  datasets, selected, upload, product, scenario, formError, busy, modelReady, localMode,
  onSelect, onUpload, onScenario, onError, onStart,
}: Props) {
  const fileInput = useRef<HTMLInputElement>(null)

  async function handleUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    onError('')
    try {
      if (file.size > 1024 * 1024) throw new Error('商品 JSON 需小于 1 MB。')
      onUpload({ name: file.name, data: uploadedProduct(await file.text()) })
    } catch (error) {
      onError(error instanceof SyntaxError ? '文件不是有效的 JSON。' : (error as Error).message)
    }
  }

  return (
    <section className="card input-card" aria-label="商品输入">
      <div className="card-heading">
        <h2><Database size={19}/> 商品输入</h2>
      </div>
      <div className="source-options" aria-label="选择商品">
        {datasets.map(({ id, input }) => (
          <button key={id} type="button" aria-pressed={selected === id}
            className={`source ${selected === id ? 'selected' : ''}`}
            onClick={() => onSelect(id)}>
            <span>{input.brand.name}</span><small>{input.product.name}</small>
          </button>
        ))}
        {upload && <button type="button" aria-pressed={selected === 'upload'}
          className={`source ${selected === 'upload' ? 'selected' : ''}`}
          onClick={() => onSelect('upload')}>
          <span>上传数据</span><small>{upload.name}</small>
        </button>}
      </div>
      {product && (
        <div className="source-preview">
          <div><strong>{product.product.name}</strong><code>{product.product.category}</code></div>
          <div className="facts-preview">
            {Object.entries(product.product.facts)
              .filter(([name]) => scenario !== 'missing' || !['price', 'care'].includes(name))
              .map(([name, value]) => <span key={name} title={name}>{factDisplay(value)}</span>)}
          </div>
        </div>
      )}
      <div className="form-line">
        <label htmlFor="scenario">运行场景</label>
        <select id="scenario" value={scenario} onChange={(event) => onScenario(event.target.value as Scenario)}>
          {scenarios.map((item) => <option key={item} value={item}>{scenarioLabels[item]}</option>)}
        </select>
      </div>
      {formError && <p className="notice error" role="alert">{formError}</p>}
      <div className="actions">
        <button type="button" className="button primary" disabled={busy || !product || !modelReady} onClick={onStart}>
          {busy ? <LoaderCircle size={17} className="spin"/> : <Play size={16} fill="currentColor"/>}
          {busy ? '工作流运行中' : '运行工作流'}
        </button>
        <input type="file" hidden ref={fileInput} accept=".json,application/json" onChange={(event) => void handleUpload(event)}/>
        <button type="button" className="button secondary" onClick={() => fileInput.current?.click()}>
          <Upload size={17}/> 上传 JSON
        </button>
      </div>
      {localMode && <p className="mode-note">本地模式支持 LUMA 和 ORBIT。上传其他商品前，请配置模型服务。</p>}
    </section>
  )
}
