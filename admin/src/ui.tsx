// Small building blocks used by several screens.
import { useEffect, useRef, useState, type ReactNode } from 'react'
import { api, shortStore, t } from './lib'

export function Filters<V extends string>({ views, view, onView, stores, store, onStore, q, onSearch, children }: {
  views: [V, string][]; view: V; onView: (v: V) => void
  stores?: string[]; store?: string; onStore?: (s: string) => void
  q: string; onSearch: (q: string) => void; children?: ReactNode
}) {
  return (
    <div className="filters">
      <div className="views" role="group">
        {views.map(([id, label]) => <button key={id} aria-pressed={view === id} onClick={() => onView(id)}>{label}</button>)}
      </div>
      {stores && onStore && (
        <select value={store} onChange={e => onStore(e.target.value)} aria-label={t('门店', 'Store')}>
          <option value="">{t('全部门店', 'All stores')}</option>
          {stores.map(s => <option key={s} value={s}>{shortStore(s)}</option>)}
        </select>
      )}
      <input type="search" value={q} onChange={e => onSearch(e.target.value)}
        placeholder={t('搜索姓名、电话、编号', 'Search name, phone, ID')} aria-label={t('搜索', 'Search')} />
      {children}
    </div>
  )
}

export function ListState({ loading, error, empty, total, shown, onRetry }: {
  loading: boolean; error: string; empty: string; total: number; shown: number; onRetry: () => void
}) {
  if (error) return <p className="error" role="alert">{error} <button onClick={onRetry}>{t('重试', 'Try again')}</button></p>
  if (loading) return <p className="empty">{t('加载中...', 'Loading...')}</p>
  if (!shown) return <p className="empty">{empty}</p>
  if (total > shown) return <p className="muted">{t(`共 ${total} 条，只显示前 ${shown} 条。请用搜索或筛选查找其他记录。`, `Showing ${shown} of ${total}. Search or filter to find the rest.`)}</p>
  return null
}

export function Contact({ phone, email }: { phone: string; email: string }) {
  return (
    <div className="contact">
      {phone && <a href={'tel:' + phone.replace(/[^\d+]/g, '')}>{phone}</a>}
      {email && <a href={'mailto:' + encodeURIComponent(email).replace('%40', '@')}>{email}</a>}
    </div>
  )
}

/** A private staff note, saved with its own button. */
export function Note({ path, value, onSaved }: { path: string; value: string; onSaved: () => void }) {
  const [editing, setEditing] = useState(false)
  const [text, setText] = useState(value)
  const [error, setError] = useState('')
  if (!editing) return (
    <div className="note">
      {value && <span>{t('备注：', 'Note: ')}{value}</span>}
      <button className="link" onClick={() => { setText(value); setEditing(true) }}>{value ? t('修改备注', 'Edit note') : t('加备注', 'Add note')}</button>
    </div>
  )
  const save = async () => {
    try { await api(path, 'PATCH', { note: text }); setEditing(false); setError(''); onSaved() }
    catch (e) { setError((e as Error).message) }
  }
  return (
    <div className="note editing">
      <textarea value={text} maxLength={2000} rows={2} autoFocus onChange={e => setText(e.target.value)} aria-label={t('备注（顾客看不到）', 'Note (customers never see it)')} />
      <div className="row">
        <button className="primary" onClick={save}>{t('保存备注', 'Save note')}</button>
        <button onClick={() => setEditing(false)}>{t('取消', 'Cancel')}</button>
      </div>
      {error && <p className="error" role="alert">{error}</p>}
    </div>
  )
}

export function Dialog({ title, onClose, children }: { title: string; onClose: () => void; children: ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => { ref.current?.showModal() }, [])
  return (
    <dialog ref={ref} onClose={onClose} aria-label={title}>
      <h2>{title}</h2>
      {children}
    </dialog>
  )
}
