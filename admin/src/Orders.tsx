import { useState } from 'react'
import { api, getLang, money, shortStore, SOURCES, sourceName, t, useLoad, useSettled, when, type Source } from './lib'
import { OrderForm } from './OrderForm'
import { Contact, Dialog, Filters, ListState, Note } from './ui'

type Status = 'paying' | 'new' | 'ready' | 'completed' | 'cancelled'
interface Order {
  id: number; code: string; lines: { name: string; name_zh?: string; qty: number; price: number }[]
  name: string; phone: string; email: string; method: 'delivery' | 'pickup'; store: string; address: string
  scheduled: string; total_cents: number; payment_id: string; status: Status; note: string; created_at: string
  source: Source; demo: number
}
type View = 'open' | 'completed' | 'cancelled' | 'all'

export function Orders({ stores, today, onChange }: { stores: string[]; today: string; onChange: () => void }) {
  const [view, setView] = useState<View>('open')
  const [store, setStore] = useState('')
  const [source, setSource] = useState('')
  const [q, setQ] = useState('')
  const [message, setMessage] = useState('')
  const [adding, setAdding] = useState(false)
  const [demo, setDemo] = useState(false)
  const [error, setError] = useState('')
  const [cancelling, setCancelling] = useState<Order | null>(null)
  const list = useLoad<{ total: number; rows: Order[] }>('/orders?' + new URLSearchParams({ view, store, source, q: useSettled(q) }))
  const refresh = () => { list.reload(); onChange() }

  const set = async (order: Order, change: { status?: Status; source?: Source }) => {
    setError(''); setMessage('')
    try { await api('/orders/' + order.id, 'PATCH', change) } catch (e) { setError((e as Error).message) }
    refresh()
  }
  const runDemo = async (what: 'add' | 'remove') => {
    setDemo(false); setError(''); setMessage('')
    try {
      const { count } = await api<{ count: number }>('/orders/demo', what === 'add' ? 'POST' : 'DELETE')
      setMessage(what === 'add' ? t(`已添加 ${count} 个演示订单。`, `${count} sample orders added.`) : t(`已删除 ${count} 个演示订单。`, `${count} sample orders removed.`))
    } catch (e) { setError((e as Error).message) }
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
      <div className="row between">
        <h1>{t('订单', 'Orders')}</h1>
        <div className="row">
          <button onClick={() => setDemo(true)}>{t('演示订单', 'Sample orders')}</button>
          <button className="primary" onClick={() => setAdding(true)}>{t('添加订单', 'Add order')}</button>
        </div>
      </div>
      <Filters view={view} onView={setView} stores={stores} store={store} onStore={setStore} q={q} onSearch={setQ}
        views={[['open', t('待处理', 'Open')], ['completed', t('已完成', 'Completed')], ['cancelled', t('已取消', 'Cancelled')], ['all', t('全部', 'All')]]}>
        <select value={source} onChange={e => setSource(e.target.value)} aria-label={t('下单方式', 'Order type')}>
          <option value="">{t('全部下单方式', 'All order types')}</option>
          {SOURCES.map(s => <option key={s} value={s}>{sourceName(s)}</option>)}
        </select>
      </Filters>
      {message && <p className="success" role="status">{message}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      <ListState loading={!list.data} error={list.error} onRetry={list.reload} total={list.data?.total ?? 0} shown={list.data?.rows.length ?? 0}
        empty={t('没有符合条件的订单。', 'No orders here.')} />
      <ul className="records">
        {list.data?.rows.map(o => (
          <li key={o.id}>
            <div className="lead"><strong>{money(o.total_cents)}</strong><span>{shortStore(o.store)}</span></div>
            <div className="body">
              <div className="row"><strong>{o.name}</strong><span className={'status ' + o.status}>{label(o)}</span>{!!o.demo && <span className="status demo">{t('演示', 'Sample')}</span>}</div>
              <label className="type">{t('下单方式', 'Order type')}
                <select value={o.source} onChange={e => set(o, { source: e.target.value as Source })}>
                  {SOURCES.map(s => <option key={s} value={s}>{sourceName(s)}</option>)}
                </select>
              </label>
              <ul className="lines">{o.lines.map((l, i) => <li key={i}>{(getLang() === 'zh' && l.name_zh) || l.name} × {l.qty}</li>)}</ul>
              <p>{o.source === 'store' ? t('门店购买', 'Bought in store') : o.method === 'pickup' ? t('到店自取', 'Store pickup') : t('送货到 ', 'Deliver to ') + o.address}{o.scheduled && ` · ${o.scheduled.replace(' at ', ' ')}`}</p>
              <Contact phone={o.phone} email={o.email} />
              <p className="muted">{o.code} · {t('下单于', 'Ordered')} {when(o.created_at)}{o.payment_id === 'staff' && ' · ' + t('店员添加', 'Added by staff')}{o.status !== 'paying' && !o.payment_id && !o.demo && ' · ' + t('模拟付款，没有收钱', 'Simulated payment, no money taken')}</p>
              {o.status === 'paying' && <p className="warning">{t('付款过程中断了。请先到 Square 查看有没有收到钱，再决定是否取消。', 'Payment was interrupted. Check in Square whether it went through before cancelling.')}</p>}
              <Note path={'/orders/' + o.id} value={o.note} onSaved={list.reload} />
            </div>
            <div className="actions">
              {o.status === 'new' && <button className="primary" onClick={() => set(o, { status: 'ready' })}>{o.method === 'pickup' ? t('备好了', 'Mark ready') : t('已发货', 'Mark shipped')}</button>}
              {o.status === 'ready' && <button className="primary" onClick={() => set(o, { status: 'completed' })}>{t('完成', 'Complete')}</button>}
              {o.status === 'ready' && <button onClick={() => set(o, { status: 'new' })}>{t('退回新订单', 'Back to new')}</button>}
              {o.status === 'completed' && <button onClick={() => set(o, { status: 'ready' })}>{t('撤销完成', 'Undo')}</button>}
              {['paying', 'new', 'ready'].includes(o.status) && <button className="danger" onClick={() => setCancelling(o)}>{t('取消订单', 'Cancel order')}</button>}
            </div>
          </li>
        ))}
      </ul>
      {adding && <OrderForm stores={stores} today={today} onClose={() => setAdding(false)}
        onSaved={() => { setError(''); setMessage(t('订单已添加。', 'Order added.')); refresh() }} />}
      {demo && (
        <Dialog title={t('演示订单', 'Sample orders')} onClose={() => setDemo(false)}>
          <p>{t('添加近半年的虚构订单，用来演示。每单都标着“演示”，不影响库存，也不会发邮件。再次添加会换成新的一批。',
            'Adds made-up orders from the last six months for presentations. Each is marked Sample. Stock isn’t changed and no emails are sent. Adding again replaces them.')}</p>
          <p>{t('删除只会删掉演示订单，真实订单会保留。', 'Removing deletes only sample orders. Real orders stay.')}</p>
          <div className="row end">
            <button className="danger" onClick={() => runDemo('remove')}>{t('删除演示订单', 'Remove them')}</button>
            <button className="primary" onClick={() => runDemo('add')}>{t('添加演示订单', 'Add sample orders')}</button>
          </div>
        </Dialog>
      )}
      {cancelling && (
        <Dialog title={t(`取消订单 ${cancelling.code}？`, `Cancel order ${cancelling.code}?`)} onClose={() => setCancelling(null)}>
          <p>{t('从库存扣除的商品会退回，取消后不能恢复。', 'Items taken out of stock go back in. This can’t be undone.')}</p>
          <p>{cancelling.payment_id && cancelling.payment_id !== 'staff'
            ? t('钱不会自动退回，请到 Square 后台退款。顾客也不会收到邮件，请联系对方。', 'The payment is not refunded automatically: do that in Square. The customer isn’t emailed, so please contact them.')
            : t('顾客不会收到邮件，请联系对方。', 'The customer isn’t emailed, so please contact them.')}</p>
          <div className="row end">
            <button autoFocus onClick={() => setCancelling(null)}>{t('保留订单', 'Keep order')}</button>
            <button className="danger solid" onClick={() => { set(cancelling, { status: 'cancelled' }); setCancelling(null) }}>{t('取消订单', 'Cancel order')}</button>
          </div>
        </Dialog>
      )}
    </section>
  )
}
