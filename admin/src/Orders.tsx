import { useState } from 'react'
import { api, getLang, money, shortStore, t, useLoad, useSettled, when } from './lib'
import { Contact, Dialog, Filters, ListState, Note } from './ui'

type Status = 'paying' | 'new' | 'ready' | 'completed' | 'cancelled'
interface Order {
  id: number; code: string; lines: { name: string; name_zh?: string; qty: number; price: number }[]
  name: string; phone: string; email: string; method: 'delivery' | 'pickup'; store: string; address: string
  scheduled: string; total_cents: number; payment_id: string; status: Status; note: string; created_at: string
}
type View = 'open' | 'completed' | 'cancelled' | 'all'

export function Orders({ stores, onChange }: { stores: string[]; onChange: () => void }) {
  const [view, setView] = useState<View>('open')
  const [store, setStore] = useState('')
  const [q, setQ] = useState('')
  const [error, setError] = useState('')
  const [cancelling, setCancelling] = useState<Order | null>(null)
  const list = useLoad<{ total: number; rows: Order[] }>('/orders?' + new URLSearchParams({ view, store, q: useSettled(q) }))
  const refresh = () => { list.reload(); onChange() }

  const set = async (order: Order, status: Status) => {
    setError('')
    try { await api('/orders/' + order.id, 'PATCH', { status }) } catch (e) { setError((e as Error).message) }
    refresh()
  }
  const label = (o: Order) => ({
    paying: t('付款未完成', 'Payment not finished'),
    new: t('新订单', 'New'),
    ready: o.method === 'pickup' ? t('可以取货', 'Ready for pickup') : t('已发货', 'Shipped'),
    completed: t('已完成', 'Completed'),
    cancelled: t('已取消', 'Cancelled'),
  })[o.status]

  return (
    <section>
      <h1>{t('订单', 'Orders')}</h1>
      <Filters view={view} onView={setView} stores={stores} store={store} onStore={setStore} q={q} onSearch={setQ}
        views={[['open', t('待处理', 'Open')], ['completed', t('已完成', 'Completed')], ['cancelled', t('已取消', 'Cancelled')], ['all', t('全部', 'All')]]} />
      {error && <p className="error" role="alert">{error}</p>}
      <ListState loading={!list.data} error={list.error} onRetry={list.reload} total={list.data?.total ?? 0} shown={list.data?.rows.length ?? 0}
        empty={t('没有符合条件的订单。', 'No orders here.')} />
      <ul className="records">
        {list.data?.rows.map(o => (
          <li key={o.id}>
            <div className="lead"><strong>{money(o.total_cents)}</strong><span>{shortStore(o.store)}</span></div>
            <div className="body">
              <div className="row"><strong>{o.name}</strong><span className={'status ' + o.status}>{label(o)}</span></div>
              <ul className="lines">{o.lines.map((l, i) => <li key={i}>{(getLang() === 'zh' && l.name_zh) || l.name} × {l.qty}</li>)}</ul>
              <p>{o.method === 'pickup' ? t('到店自取', 'Store pickup') : t('送货到 ', 'Deliver to ') + o.address}{o.scheduled && ` · ${o.scheduled.replace(' at ', ' ')}`}</p>
              <Contact phone={o.phone} email={o.email} />
              <p className="muted">{o.code} · {t('下单于', 'Ordered')} {when(o.created_at)}{o.status !== 'paying' && !o.payment_id && ' · ' + t('模拟付款，没有收钱', 'Simulated payment, no money taken')}</p>
              {o.status === 'paying' && <p className="warning">{t('付款过程中断了。请先到 Square 查看有没有收到钱，再决定是否取消。', 'Payment was interrupted. Check in Square whether it went through before cancelling.')}</p>}
              <Note path={'/orders/' + o.id} value={o.note} onSaved={list.reload} />
            </div>
            <div className="actions">
              {o.status === 'new' && <button className="primary" onClick={() => set(o, 'ready')}>{o.method === 'pickup' ? t('备好了', 'Mark ready') : t('已发货', 'Mark shipped')}</button>}
              {o.status === 'ready' && <button className="primary" onClick={() => set(o, 'completed')}>{t('完成', 'Complete')}</button>}
              {o.status === 'ready' && <button onClick={() => set(o, 'new')}>{t('退回新订单', 'Back to new')}</button>}
              {o.status === 'completed' && <button onClick={() => set(o, 'ready')}>{t('撤销完成', 'Undo')}</button>}
              {['paying', 'new', 'ready'].includes(o.status) && <button className="danger" onClick={() => setCancelling(o)}>{t('取消订单', 'Cancel order')}</button>}
            </div>
          </li>
        ))}
      </ul>
      {cancelling && (
        <Dialog title={t(`取消订单 ${cancelling.code}？`, `Cancel order ${cancelling.code}?`)} onClose={() => setCancelling(null)}>
          <p>{t('商品会退回库存，取消后不能恢复。', 'The items go back into stock. This can’t be undone.')}</p>
          <p>{cancelling.payment_id
            ? t('钱不会自动退回，请到 Square 后台退款。顾客也不会收到邮件，请联系对方。', 'The payment is not refunded automatically: do that in Square. The customer isn’t emailed, so please contact them.')
            : t('顾客不会收到邮件，请联系对方。', 'The customer isn’t emailed, so please contact them.')}</p>
          <div className="row end">
            <button autoFocus onClick={() => setCancelling(null)}>{t('保留订单', 'Keep order')}</button>
            <button className="danger solid" onClick={() => { set(cancelling, 'cancelled'); setCancelling(null) }}>{t('取消订单', 'Cancel order')}</button>
          </div>
        </Dialog>
      )}
    </section>
  )
}
