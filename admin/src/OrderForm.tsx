import { useState, type FormEvent } from 'react'
import { api, getLang, money, shortStore, SOURCES, sourceName, t, useLoad } from './lib'
import { Dialog } from './ui'

interface Line { sku: string; name: string; price: string; qty: string }
const OTHER = 'other'
const blank: Line = { sku: '', name: '', price: '', qty: '1' }

/** Staff enter an order themselves, usually a sale in the store. */
export function OrderForm({ stores, today, onClose, onSaved }: { stores: string[]; today: string; onClose: () => void; onSaved: () => void }) {
  const { data, error: loadError } = useLoad<{ tax_rate: number; products: { sku: string; name: string; name_zh: string; price: number }[] }>('/inventory')
  const [lines, setLines] = useState<Line[]>([blank])
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const change = (i: number, part: Partial<Line>) => setLines(lines.map((l, n) => n === i ? { ...l, ...part } : l))
  const priceOf = (l: Line) => l.sku === OTHER ? Number(l.price) || 0 : data?.products.find(p => p.sku === l.sku)?.price ?? 0
  const subtotal = lines.reduce((n, l) => n + Math.round(priceOf(l) * (Number(l.qty) || 0) * 100), 0)

  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const f = Object.fromEntries(new FormData(e.currentTarget))
    setBusy(true); setError('')
    try {
      await api('/orders', 'POST', {
        store: f.store, source: f.source, date: f.date, status: f.status, name: f.name, phone: f.phone, email: f.email,
        deduct: f.deduct === 'on',
        items: lines.map(l => l.sku === OTHER ? { name: l.name, price: Number(l.price), qty: Number(l.qty) } : { sku: l.sku, qty: Number(l.qty) }),
      })
      onSaved(); onClose()
    } catch (err) { setError((err as Error).message); setBusy(false) }
  }
  return (
    <Dialog title={t('添加订单', 'Add order')} onClose={onClose}>
      <form onSubmit={submit}>
        <div className="pair">
          <label>{t('下单方式', 'Order type')}<select name="source" defaultValue="store">
            {SOURCES.map(s => <option key={s} value={s}>{sourceName(s)}</option>)}
          </select></label>
          <label>{t('门店', 'Store')}<select name="store" required defaultValue="">
            <option value="" disabled>{t('请选择', 'Choose')}</option>
            {stores.map(s => <option key={s} value={s}>{shortStore(s)}</option>)}
          </select></label>
          <label>{t('日期', 'Date')}<input name="date" type="date" required max={today} defaultValue={today} /></label>
          <label>{t('状态', 'Status')}<select name="status" defaultValue="completed">
            <option value="completed">{t('已完成', 'Completed')}</option>
            <option value="new">{t('新订单，还没交货', 'New, not handed over yet')}</option>
          </select></label>
        </div>
        <fieldset>
          <legend>{t('商品', 'Items')}</legend>
          {lines.map((l, i) => (
            <div className="item" key={i}>
              <select value={l.sku} required aria-label={t('商品', 'Item')} onChange={e => change(i, { sku: e.target.value })}>
                <option value="" disabled>{t('请选择商品', 'Choose an item')}</option>
                {data?.products.map(p => <option key={p.sku} value={p.sku}>{(getLang() === 'zh' && p.name_zh) || p.name} ${p.price.toFixed(2)}</option>)}
                <option value={OTHER}>{t('其他（宠物、服务等）', 'Other (pet, service...)')}</option>
              </select>
              <input type="number" min={1} max={99} required value={l.qty} aria-label={t('数量', 'Quantity')} onChange={e => change(i, { qty: e.target.value })} />
              {lines.length > 1 && <button type="button" onClick={() => setLines(lines.filter((_, n) => n !== i))}>{t('删除', 'Remove')}</button>}
              {l.sku === OTHER && <div className="pair">
                <input required maxLength={200} value={l.name} placeholder={t('名称', 'Name')} aria-label={t('名称', 'Name')} onChange={e => change(i, { name: e.target.value })} />
                <input required type="number" min={0.01} max={20000} step={0.01} value={l.price} placeholder={t('单价（不含税）', 'Price each, before tax')}
                  aria-label={t('单价（不含税）', 'Price each, before tax')} onChange={e => change(i, { price: e.target.value })} />
              </div>}
            </div>
          ))}
          {lines.length < 20 && <button type="button" className="link" onClick={() => setLines([...lines, blank])}>{t('再加一件商品', 'Add another item')}</button>}
        </fieldset>
        <label>{t('顾客姓名（可不填）', 'Customer name (optional)')}<input name="name" maxLength={200} /></label>
        <div className="pair">
          <label>{t('电话（可不填）', 'Phone (optional)')}<input name="phone" type="tel" maxLength={50} /></label>
          <label>{t('邮箱（可不填）', 'Email (optional)')}<input name="email" type="email" maxLength={200} /></label>
        </div>
        <label className="check"><input name="deduct" type="checkbox" defaultChecked />{t('从门店库存里扣除（补录旧订单请取消勾选）', 'Take the items out of stock (untick for past orders)')}</label>
        {data && <p>{t('含税合计：', 'Total with tax: ')}<strong>{money(subtotal + Math.round(subtotal * data.tax_rate))}</strong></p>}
        {(error || loadError) && <p className="error" role="alert">{error || loadError}</p>}
        <div className="row end">
          <button type="button" onClick={onClose}>{t('取消', 'Cancel')}</button>
          <button className="primary" disabled={busy || !data}>{busy ? t('保存中...', 'Saving...') : t('添加订单', 'Add order')}</button>
        </div>
      </form>
    </Dialog>
  )
}
