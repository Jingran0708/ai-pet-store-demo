import { useState, type FormEvent } from 'react'
import { api, day, shortStore, t, useLoad, useSettled, when } from './lib'
import { Contact, Dialog, Filters, ListState, Note } from './ui'

type Status = 'booked' | 'completed' | 'no_show' | 'cancelled'
interface Appointment {
  id: number; code: string; store: string; date: string; time: string; name: string; phone: string; email: string
  reason: string; source: 'web' | 'phone' | 'staff'; status: Status; note: string; created_at: string
}
type View = 'today' | 'upcoming' | 'past' | 'cancelled' | 'all'

// Every half hour the stores are open; the server has the final say
const TIMES = Array.from({ length: 18 }, (_, i) => {
  const m = 660 + i * 30, h = Math.floor(m / 60)
  return `${h % 12 || 12}:${m % 60 ? '30' : '00'} ${h < 12 ? 'AM' : 'PM'}`
})

export function Appointments({ stores, today, onChange }: { stores: string[]; today: string; onChange: () => void }) {
  const [view, setView] = useState<View>('upcoming')
  const [store, setStore] = useState('')
  const [q, setQ] = useState('')
  const [error, setError] = useState('')
  const [message, setMessage] = useState('')
  const [adding, setAdding] = useState(false)
  const [moving, setMoving] = useState<Appointment | null>(null)
  const [cancelling, setCancelling] = useState<Appointment | null>(null)
  const list = useLoad<{ total: number; rows: Appointment[] }>('/appointments?' + new URLSearchParams({ view, store, q: useSettled(q) }))
  const refresh = () => { list.reload(); onChange() }

  /** Say what was saved, and honestly whether the customer was told. */
  const saved = (done: string, email: string) => {
    setError('')
    setMessage(done + ({
      sent: t('已发邮件通知顾客。', ' The customer was emailed.'),
      no_email: t('顾客没有留邮箱，请打电话通知。', ' The customer left no email, so please call them.'),
      failed: t('但邮件没有发出去，请打电话通知顾客。', ' But the email could not be sent, so please call them.'),
    }[email] ?? ''))
    refresh()
  }
  const set = async (a: Appointment, status: Status, notify = false) => {
    setMessage(''); setError('')
    try {
      const res = await api<{ email_status: string }>('/appointments/' + a.id, 'PATCH', { status, notify })
      if (status === 'cancelled') saved(t('预约已取消。', 'Appointment cancelled.'), res.email_status)
    } catch (e) { setError((e as Error).message) }
    refresh()
  }
  const label: Record<Status, string> = {
    booked: t('已预约', 'Booked'), completed: t('已到店', 'Visited'), no_show: t('没有来', 'No-show'), cancelled: t('已取消', 'Cancelled'),
  }
  const source = { web: t('网站预约', 'Booked online'), phone: t('电话预约', 'Booked by phone'), staff: t('店员添加', 'Added by staff') }

  return (
    <section>
      <div className="row between">
        <h1>{t('预约', 'Bookings')}</h1>
        <button className="primary" onClick={() => setAdding(true)}>{t('添加预约', 'Add appointment')}</button>
      </div>
      <Filters view={view} onView={setView} stores={stores} store={store} onStore={setStore} q={q} onSearch={setQ}
        views={[['today', t('今天', 'Today')], ['upcoming', t('接下来', 'Upcoming')], ['past', t('过去', 'Past')], ['cancelled', t('已取消', 'Cancelled')], ['all', t('全部', 'All')]]} />
      {message && <p className="success" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <ListState loading={!list.data} error={list.error} onRetry={list.reload} total={list.data?.total ?? 0} shown={list.data?.rows.length ?? 0}
        empty={t('没有符合条件的预约。', 'No appointments here.')} />
      <ul className="records">
        {list.data?.rows.map(a => (
          <li key={a.id}>
            <div className="lead">
              <strong>{a.time}</strong>
              <span>{a.date === today ? t('今天', 'Today') : day(a.date)}</span>
              <span>{shortStore(a.store)}</span>
            </div>
            <div className="body">
              <div className="row"><strong>{a.name}</strong><span className={'status ' + a.status}>{label[a.status]}</span></div>
              {a.reason && <p className="message">{a.reason}</p>}
              <Contact phone={a.phone} email={a.email} />
              <p className="muted">{a.code} · {source[a.source]} · {when(a.created_at)}</p>
              <Note path={'/appointments/' + a.id} value={a.note} onSaved={list.reload} />
            </div>
            <div className="actions">
              {a.status === 'booked' && a.date <= today && <>
                <button className="primary" onClick={() => set(a, 'completed')}>{t('已到店', 'Visited')}</button>
                <button onClick={() => set(a, 'no_show')}>{t('没有来', 'No-show')}</button>
              </>}
              {a.status === 'booked' && <>
                <button onClick={() => setMoving(a)}>{t('改时间', 'Reschedule')}</button>
                <button className="danger" onClick={() => setCancelling(a)}>{t('取消预约', 'Cancel')}</button>
              </>}
              {(a.status === 'completed' || a.status === 'no_show') && <button onClick={() => set(a, 'booked')}>{t('撤销', 'Undo')}</button>}
            </div>
          </li>
        ))}
      </ul>
      {adding && <SlotForm title={t('添加预约', 'Add appointment')} stores={stores} today={today} onClose={() => setAdding(false)}
        onSaved={() => saved(t('预约已添加。', 'Appointment added.'), '')} />}
      {moving && <SlotForm title={t(`给 ${moving.name} 改时间`, `Reschedule ${moving.name}`)} stores={stores} today={today} moving={moving}
        onClose={() => setMoving(null)} onSaved={email => saved(t('时间已修改。', 'Appointment moved.'), email)} />}
      {cancelling && <CancelDialog a={cancelling} onClose={() => setCancelling(null)} onConfirm={notify => { set(cancelling, 'cancelled', notify); setCancelling(null) }} />}
    </section>
  )
}

function CancelDialog({ a, onClose, onConfirm }: { a: Appointment; onClose: () => void; onConfirm: (notify: boolean) => void }) {
  const [notify, setNotify] = useState(!!a.email)
  return (
    <Dialog title={t(`取消 ${a.name} 的预约？`, `Cancel ${a.name}'s appointment?`)} onClose={onClose}>
      <p>{day(a.date)} {a.time}, {shortStore(a.store)}。{t('取消后这个时段会重新开放，不能恢复。', ' The time opens up for others. This can’t be undone.')}</p>
      {a.email
        ? <label className="check"><input type="checkbox" checked={notify} onChange={e => setNotify(e.target.checked)} />{t('发邮件通知顾客', 'Email the customer')}</label>
        : <p>{t('顾客没有留邮箱，请打电话通知。', 'The customer left no email, so please call them.')}</p>}
      <div className="row end">
        <button autoFocus onClick={onClose}>{t('保留预约', 'Keep it')}</button>
        <button className="danger solid" onClick={() => onConfirm(notify)}>{t('取消预约', 'Cancel appointment')}</button>
      </div>
    </Dialog>
  )
}

function SlotForm({ title, stores, today, moving, onClose, onSaved }: {
  title: string; stores: string[]; today: string; moving?: Appointment; onClose: () => void; onSaved: (email: string) => void
}) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = Object.fromEntries(new FormData(e.currentTarget))
    setBusy(true); setError('')
    try {
      const res = await api<{ email_status?: string }>(moving ? '/appointments/' + moving.id : '/appointments', moving ? 'PATCH' : 'POST',
        { ...f, notify: f.notify === 'on' })
      onSaved(moving ? (f.notify === 'on' || !moving.email ? res.email_status || 'no_email' : '') : '')
      onClose()
    } catch (err) { setError((err as Error).message); setBusy(false) }
  }
  return (
    <Dialog title={title} onClose={onClose}>
      <form onSubmit={submit}>
        {!moving && <>
          <label>{t('姓名', 'Name')}<input name="name" required maxLength={200} autoFocus /></label>
          <div className="pair">
            <label>{t('电话', 'Phone')}<input name="phone" type="tel" maxLength={50} /></label>
            <label>{t('邮箱（可不填）', 'Email (optional)')}<input name="email" type="email" maxLength={200} /></label>
          </div>
        </>}
        <label>{t('门店', 'Store')}<select name="store" required defaultValue={moving?.store ?? ''}>
          <option value="" disabled>{t('请选择', 'Choose')}</option>
          {stores.map(s => <option key={s} value={s}>{shortStore(s)}</option>)}
        </select></label>
        <div className="pair">
          <label>{t('日期', 'Date')}<input name="date" type="date" required min={today} defaultValue={moving?.date ?? today} /></label>
          <label>{t('时间', 'Time')}<select name="time" required defaultValue={moving?.time ?? ''}>
            <option value="" disabled>{t('请选择', 'Choose')}</option>
            {TIMES.map(x => <option key={x}>{x}</option>)}
          </select></label>
        </div>
        {!moving && <label>{t('到店原因', 'Reason')}<input name="reason" maxLength={500} /></label>}
        {moving?.email && <label className="check"><input name="notify" type="checkbox" defaultChecked />{t('发邮件通知顾客', 'Email the customer')}</label>}
        {error && <p className="error" role="alert">{error}</p>}
        <div className="row end">
          <button type="button" onClick={onClose}>{t('取消', 'Cancel')}</button>
          <button className="primary" disabled={busy}>{busy ? t('保存中...', 'Saving...') : moving ? t('保存新时间', 'Save new time') : t('添加预约', 'Add appointment')}</button>
        </div>
      </form>
    </Dialog>
  )
}
