'use client'

import { Activity, AlertTriangle, Bot, FileText, RefreshCw, Send, Sparkles, UploadCloud } from 'lucide-react'
import { FormEvent, useEffect, useMemo, useState } from 'react'

type Totals = {
  articles_fetched: number
  articles_sent_to_llm: number
  articles_dropped: number
  articles_published: number
  failures: number
}

type AdminLogEntry = {
  timestamp: string
  level: string
  message: string
}

type DatabaseMetrics = {
  articles_total: number
  articles_rejected: number
  articles_published: number
  articles_publish_failed: number
  summaries_total: number
  telegram_posts_total: number
  latest_article_created_at: string | null
  articles_by_status: Record<string, number>
}

type AdminStatus = {
  service: {
    status: string
    ready: boolean
    detail: string
  }
  pipeline: {
    running: boolean
    totals: Totals
    last_run: Record<string, unknown> | null
    database?: DatabaseMetrics | null
    logs: AdminLogEntry[]
  }
}

type ManualArticleForm = {
  title: string
  source: string
  url: string
  content: string
}

const emptyTotals: Totals = {
  articles_fetched: 0,
  articles_sent_to_llm: 0,
  articles_dropped: 0,
  articles_published: 0,
  failures: 0,
}

export default function AdminPage() {
  const [status, setStatus] = useState<AdminStatus | null>(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState<'refresh' | 'run' | 'publish' | null>(null)
  const [publishResult, setPublishResult] = useState('')
  const [form, setForm] = useState<ManualArticleForm>({
    title: '',
    source: 'manual',
    url: '',
    content: '',
  })

  async function refresh() {
    setBusy((current) => current ?? 'refresh')
    setError('')
    try {
      const nextStatus = await requestJson<AdminStatus>('/api/status')
      setStatus(nextStatus)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed')
    } finally {
      setBusy((current) => (current === 'refresh' ? null : current))
    }
  }

  useEffect(() => {
    void refresh()
    const intervalId = window.setInterval(() => {
      void refresh()
    }, 15000)
    return () => window.clearInterval(intervalId)
  }, [])

  const totals = status?.pipeline.totals ?? emptyTotals
  const database = status?.pipeline.database
  const logs = useMemo(() => [...(status?.pipeline.logs ?? [])].reverse(), [status])

  async function triggerPipeline() {
    setBusy('run')
    setError('')
    try {
      await requestJson('/api/pipeline/run', { method: 'POST' })
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed')
    } finally {
      setBusy(null)
    }
  }

  async function publishArticle(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy('publish')
    setError('')
    setPublishResult('')
    try {
      const result = await requestJson<{ summary: string; message_id: number }>('/api/articles/publish', {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(form),
      })
      setPublishResult(`message_id=${result.message_id}\n\n${result.summary}`)
      setForm({ title: '', source: 'manual', url: '', content: '' })
      await refresh()
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Request failed')
    } finally {
      setBusy(null)
    }
  }

  return (
    <main className="shell">
      <header className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <div className="brand-mark">
              <Bot size={18} aria-hidden="true" />
            </div>
            <h1>Telegram Agent Admin</h1>
          </div>
          <div className="actions">
            <button className="button" type="button" onClick={refresh} disabled={busy !== null}>
              <RefreshCw size={16} aria-hidden="true" />
              Refresh
            </button>
            <button className="button primary" type="button" onClick={triggerPipeline} disabled={busy !== null}>
              <UploadCloud size={16} aria-hidden="true" />
              Run Pipeline
            </button>
          </div>
        </div>
      </header>

      <section className="content">
        {error ? <div className="error">{error}</div> : null}

        <div className="status-row">
          <span className={`pill ${status?.service.ready ? 'ok' : 'warn'}`}>
            <Activity size={14} aria-hidden="true" />
            {status?.service.ready ? 'Backend ready' : 'Backend not ready'}
          </span>
          <span className={`pill ${status?.pipeline.running ? 'warn' : 'ok'}`}>
            <Sparkles size={14} aria-hidden="true" />
            {status?.pipeline.running ? 'Pipeline running' : 'Pipeline idle'}
          </span>
          <span className={`pill ${status?.service.ready ? 'ok' : 'warn'}`}>
            <FileText size={14} aria-hidden="true" />
            {status?.service.detail ?? 'Loading'}
          </span>
        </div>

        <section className="metrics">
          <Metric label="DB Articles" value={database?.articles_total ?? 0} tone="cyan" />
          <Metric label="Rejected" value={database?.articles_rejected ?? 0} tone="yellow" />
          <Metric label="Published" value={database?.articles_published ?? 0} tone="green" />
          <Metric label="Summaries" value={database?.summaries_total ?? 0} tone="violet" />
          <Metric label="Telegram Posts" value={database?.telegram_posts_total ?? 0} tone="green" />
        </section>

        <section className="metrics runtime-metrics">
          <Metric label="Run Fetched" value={totals.articles_fetched} tone="cyan" />
          <Metric label="Run LLM" value={totals.articles_sent_to_llm} tone="violet" />
          <Metric label="Run Dropped" value={totals.articles_dropped} tone="yellow" />
          <Metric label="Run Published" value={totals.articles_published} tone="green" />
          <Metric label="Run Failures" value={totals.failures} tone="red" />
        </section>

        <section className="grid">
          <div className="panel">
            <div className="panel-header">
              <h2>Manual Article</h2>
              <Send size={16} aria-hidden="true" />
            </div>
            <div className="panel-body">
              <form onSubmit={publishArticle}>
                <div className="field-grid">
                  <label className="field">
                    <span>Title</span>
                    <input
                      value={form.title}
                      onChange={(event) => setForm((current) => ({ ...current, title: event.target.value }))}
                      required
                    />
                  </label>
                  <label className="field">
                    <span>Source</span>
                    <input
                      value={form.source}
                      onChange={(event) => setForm((current) => ({ ...current, source: event.target.value }))}
                      required
                    />
                  </label>
                </div>
                <label className="field">
                  <span>URL</span>
                  <input
                    value={form.url}
                    onChange={(event) => setForm((current) => ({ ...current, url: event.target.value }))}
                    type="url"
                  />
                </label>
                <label className="field">
                  <span>Content</span>
                  <textarea
                    value={form.content}
                    onChange={(event) => setForm((current) => ({ ...current, content: event.target.value }))}
                    required
                  />
                </label>
                <button className="button primary" type="submit" disabled={busy !== null}>
                  <Send size={16} aria-hidden="true" />
                  Publish Summary
                </button>
              </form>
              {publishResult ? <pre className="result">{publishResult}</pre> : null}
            </div>
          </div>

          <div className="panel">
            <div className="panel-header">
              <h2>Logs</h2>
              <AlertTriangle size={16} aria-hidden="true" />
            </div>
            <div className="panel-body">
              <div className="logs">
                {logs.length === 0 ? <div className="empty">No logs yet.</div> : null}
                {logs.map((entry, index) => (
                  <div className="log-row" key={`${entry.timestamp}-${index}`}>
                    <span>{formatTime(entry.timestamp)}</span>
                    <span className={`log-level ${entry.level}`}>{entry.level}</span>
                    <span>{entry.message}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </section>
      </section>
    </main>
  )
}

function Metric({ label, value, tone }: { label: string; value: number; tone: string }) {
  return (
    <div className="metric">
      <div className="metric-label">
        <span style={{ color: `var(--${tone})` }}>
          <Activity size={15} aria-hidden="true" />
        </span>
        {label}
      </div>
      <div className="metric-value">{value.toLocaleString()}</div>
    </div>
  )
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init)
  const text = await response.text()
  if (!response.ok) {
    throw new Error(text || `${response.status} ${response.statusText}`)
  }
  return JSON.parse(text) as T
}

function formatTime(value: string) {
  const timestamp = Date.parse(value)
  if (Number.isNaN(timestamp)) {
    return value
  }
  return new Intl.DateTimeFormat(undefined, {
    month: 'short',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
  }).format(timestamp)
}
