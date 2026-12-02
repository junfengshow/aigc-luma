import { Check, Download, FileText, ListChecks, ScanText, Terminal, X } from 'lucide-react'
import Markdown from 'react-markdown'
import { useState } from 'react'
import type { Run, RunResult } from './types'

type Tab = 'blog' | 'product' | 'geo' | 'quality'
const tabs = [
  { id: 'blog', title: '英文 Blog', icon: FileText },
  { id: 'product', title: '产品详情页', icon: ScanText },
  { id: 'geo', title: 'Meta / JSON-LD', icon: Terminal },
  { id: 'quality', title: '质量检查', icon: ListChecks },
] as const
const traceLabels: Record<string, string> = {
  lookup_facts: '查询商品事实',
  facts_result: '工具返回',
  request_revision: '请求修订',
  revision_result: '修订结果',
  revision_rollback: '保留上一版',
  complete_review: '完成审稿',
}

export function Results({ run }: { run: Run | null }) {
  const [tab, setTab] = useState<Tab>('blog')
  const result = run?.result

  return (
    <section className="card results" aria-label="生成结果">
      <div className="card-heading results-heading">
        <div>
          <h2>生成结果</h2>
          {run && <p>{run.dataset}{run.mode === 'demo' ? ' · 本地模式' : ''}</p>}
        </div>
        {run?.status === 'completed' && (
          <a className="button secondary small" href={`/api/runs/${run.id}/download`}>
            <Download size={16} /> 下载结果
          </a>
        )}
      </div>
      <div className="tabbar" aria-label="结果视图">
        {tabs.map(({ id, title, icon: Icon }) => (
          <button key={id} type="button" aria-pressed={tab === id} className={tab === id ? 'active' : ''}
            onClick={() => setTab(id)}>
            <Icon size={16} /> {title}
          </button>
        ))}
      </div>
      {!result ? (
        <div className="result-empty">
          <span className="empty-icon"><FileText size={27} strokeWidth={1.6} /></span>
          <strong>{run?.status === 'failed' ? '运行未完成' : '等待生成'}</strong>
          <p>{run?.status === 'running' || run?.status === 'queued'
            ? '工作流正在处理，结果会显示在这里。'
            : '运行后可在此查看成稿、结构化数据和质检报告。'}</p>
        </div>
      ) : tab === 'geo' ? <Geo result={result} /> : tab === 'quality' ? <Quality result={result} /> : (
        <div className="result-body">
          {run?.status === 'blocked' && (
            <div className="notice error review-notice">
              <span>本次运行已结束，草稿有 {result.issues.length} 项问题未通过核查。</span>
              <button className="button secondary small" type="button" onClick={() => setTab('quality')}>查看质量检查</button>
            </div>
          )}
          <div className="document-meta">
            <span>{result.pages[tab].word_count} 词</span>
            <span>{result.pages[tab].faq_count} 组 FAQ</span>
            <code>{result.pages[tab].path}</code>
          </div>
          <details className="page-plan">
            <summary>内容大纲</summary>
            <div lang="en"><strong>{result.plan[tab].angle}</strong>
              <ul>{result.plan[tab].headings.map((heading, index) => <li key={index}>{heading}</li>)}</ul>
            </div>
          </details>
          <article className="document" lang="en">
            <Markdown components={{
              a: ({ href, children }) => (
                <a href={href}
                  onClick={href === result.pages.product.path ? (event) => {
                    event.preventDefault()
                    setTab('product')
                  } : undefined}>
                  {children}
                </a>
              ),
            }}>{result.pages[tab].markdown}</Markdown>
          </article>
        </div>
      )}
    </section>
  )
}

function Geo({ result }: { result: RunResult }) {
  return (
    <div className="result-body geo-grid">
      {(['blog', 'product'] as const).map((name) => {
        const page = result.pages[name]
        return (
          <section className="geo-panel" key={name}>
            <h3>{name === 'blog' ? '英文 Blog' : '产品详情页'}</h3>
            <dl>
              <dt>Meta Title</dt><dd>{page.meta_title}</dd>
              <dt>Meta Description</dt><dd>{page.meta_description}</dd>
              <dt>JSON-LD</dt>
              <dd>{page.json_ld ? <pre>{JSON.stringify(page.json_ld, null, 2)}</pre> : '通过核验后生成'}</dd>
            </dl>
          </section>
        )
      })}
    </div>
  )
}

function Quality({ result }: { result: RunResult }) {
  return (
    <div className="result-body quality">
      <section>
        <h3>自动检查 <span className="counter">{result.checks.filter(({ passed }) => passed).length}/{result.checks.length}</span></h3>
        <ul className="check-grid">
          {result.checks.map((check) => (
            <li key={check.id}>
              <span className={`check-icon ${check.passed ? 'passed' : 'failed'}`}>
                {check.passed ? <Check size={15} /> : <X size={15} />}
              </span>
              <div><strong>{check.label}</strong><p>{check.detail}</p></div>
            </li>
          ))}
        </ul>
        {result.missing.length > 0 && <p className="notice">缺失字段：{result.missing.join('、')}</p>}
        {result.issues.map((issue, index) => <p className="notice error" key={index}>{issue.message}</p>)}
      </section>
      <section>
        <h3>商品主张与事实来源</h3>
        <div className="table-wrap">
          <table>
            <thead><tr><th>商品主张</th><th>JSON 路径</th><th>核验结果</th></tr></thead>
            <tbody>{result.claims.map((claim, index) => (
              <tr key={index}>
                <td><strong>{claim.quote}</strong><small>{claim.page === 'blog' ? 'Blog' : '详情页'}</small></td>
                <td>{claim.paths.length ? claim.paths.map((path) => <code key={path}>{path}</code>) : '无来源'}</td>
                <td><span className={`claim-badge ${claim.verdict}`}>{claim.verdict === 'supported' ? '有依据' : '无依据'}</span>
                  <small lang="en">{claim.reason}</small></td>
              </tr>
            ))}</tbody>
          </table>
        </div>
        {result.claims.length === 0 && <p className="notice">这次运行未识别到可追溯的商品主张。</p>}
      </section>
      <section>
        <h3>Agent 执行记录 <span className="counter">{result.revisions} 次修订</span></h3>
        <ol className="trace">
          {result.trace.map((event, index) => (
            <li key={index}>
              <strong>{traceLabels[event.action] || event.action}</strong>
              <p>{event.summary}</p>
              {event.values ? <pre>{JSON.stringify(event.values, null, 2)}</pre> : event.paths.map((path) => <code key={path}>{path}</code>)}
            </li>
          ))}
        </ol>
      </section>
      {result.edits.length > 0 && (
        <section>
          <h3>英文润色对比</h3>
          {result.edits.map((edit, index) => (
            <div className="edit" key={index} lang="en">
              <p><strong>Before</strong>{edit.before}</p>
              <p><strong>After</strong>{edit.after}</p>
              <small>{edit.reason}</small>
            </div>
          ))}
        </section>
      )}
    </div>
  )
}
