import { useState } from 'react'
import { api, t, useLoad, useSettled, when } from './lib'
import { Contact, Filters, ListState, Note } from './ui'

interface Inquiry {
  id: number; name: string; phone: string; email: string; message: string
  source: 'web' | 'phone'; status: 'open' | 'done'; note: string; created_at: string
}

export function Inquiries({ onChange }: { onChange: () => void }) {
  const [view, setView] = useState<'open' | 'done' | 'all'>('open')
  const [q, setQ] = useState('')
  const [error, setError] = useState('')
  const list = useLoad<{ total: number; rows: Inquiry[] }>('/inquiries?' + new URLSearchParams({ view, q: useSettled(q) }))

  const set = async (id: number, status: Inquiry['status']) => {
    setError('')
    try { await api('/inquiries/' + id, 'PATCH', { status }) } catch (e) { setError((e as Error).message) }
    list.reload(); onChange()
  }
  return (
    <section>
      <h1>{t('咨询', 'Inquiries')}</h1>
      <Filters view={view} onView={setView} q={q} onSearch={setQ}
        views={[['open', t('待回复', 'Waiting')], ['done', t('已处理', 'Done')], ['all', t('全部', 'All')]]} />
      {error && <p className="error" role="alert">{error}</p>}
      <ListState loading={!list.data} error={list.error} onRetry={list.reload} total={list.data?.total ?? 0} shown={list.data?.rows.length ?? 0}
        empty={view === 'open' ? t('没有待回复的咨询。', 'Nothing is waiting for a reply.') : t('没有符合条件的咨询。', 'No inquiries here.')} />
      <ul className="records">
        {list.data?.rows.map(r => (
          <li key={r.id}>
            <div className="lead"><strong>{when(r.created_at)}</strong><span>{r.source === 'phone' ? t('电话', 'Phone call') : t('网站聊天', 'Website chat')}</span></div>
            <div className="body">
              <div className="row"><strong>{r.name}</strong>{r.status === 'done' && <span className="status completed">{t('已处理', 'Done')}</span>}</div>
              <p className="message">{r.message}</p>
              <Contact phone={r.phone} email={r.email} />
              <Note path={'/inquiries/' + r.id} value={r.note} onSaved={list.reload} />
            </div>
            <div className="actions">
              {r.status === 'open'
                ? <button className="primary" onClick={() => set(r.id, 'done')}>{t('标为已处理', 'Mark done')}</button>
                : <button onClick={() => set(r.id, 'open')}>{t('重新打开', 'Reopen')}</button>}
            </div>
          </li>
        ))}
      </ul>
    </section>
  )
}
