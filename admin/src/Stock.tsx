import { useEffect, useState } from 'react'
import { api, getLang, shortStore, t, useLoad } from './lib'
import { ListState } from './ui'

interface Data {
  stores: string[]; low: number
  products: { sku: string; name: string; name_zh: string; price: number; stock: Record<string, number | null> }[]
}

export function Stock({ onChange }: { onChange: () => void }) {
  const [q, setQ] = useState('')
  const [lowOnly, setLowOnly] = useState(false)
  const { data, error, reload } = useLoad<Data>('/inventory')
  const isLow = (n: number | null) => n !== null && n <= (data?.low ?? 0)
  const rows = (data?.products ?? []).filter(p =>
    (p.name + p.name_zh + p.sku).toLowerCase().includes(q.trim().toLowerCase()) && (!lowOnly || Object.values(p.stock).some(isLow)))
  return (
    <section>
      <h1>{t('库存', 'Stock')}</h1>
      <div className="filters">
        <div className="views" role="group">
          <button aria-pressed={!lowOnly} onClick={() => setLowOnly(false)}>{t('全部商品', 'All products')}</button>
          <button aria-pressed={lowOnly} onClick={() => setLowOnly(true)}>{t('快缺货', 'Running low')}</button>
        </div>
        <input type="search" value={q} onChange={e => setQ(e.target.value)} placeholder={t('搜索商品或编号', 'Search product or SKU')} aria-label={t('搜索', 'Search')} />
      </div>
      <ListState loading={!data} error={error} onRetry={reload} total={rows.length} shown={rows.length} empty={t('没有符合条件的商品。', 'No products here.')} />
      {data && rows.length > 0 && (
        <div className="table"><table>
          <thead><tr><th>{t('商品', 'Product')}</th>{data.stores.map(s => <th key={s}>{shortStore(s)}</th>)}</tr></thead>
          <tbody>{rows.map(p => (
            <tr key={p.sku}>
              <th scope="row">{(getLang() === 'zh' && p.name_zh) || p.name}<span className="muted">{p.sku} · ${p.price.toFixed(2)}</span></th>
              {data.stores.map(s => (
                <td key={s}>{p.stock[s] == null ? <span className="muted">{t('不卖', 'Not sold')}</span>
                  : <Quantity value={p.stock[s]} low={isLow(p.stock[s])} label={`${p.name}, ${shortStore(s)}`}
                      save={async qty => { try { await api('/inventory', 'PUT', { store: s, sku: p.sku, qty, was: p.stock[s] }) } finally { await reload(); onChange() } }} />}</td>
              ))}
            </tr>
          ))}</tbody>
        </table></div>
      )}
    </section>
  )
}

function Quantity({ value, low, label, save }: { value: number; low: boolean; label: string; save: (n: number) => Promise<void> }) {
  const [text, setText] = useState(String(value))
  const [state, setState] = useState('')
  useEffect(() => setText(String(value)), [value])
  const changed = text !== String(value)
  const submit = async () => {
    if (!/^\d{1,4}$/.test(text)) { setState(t('请输入 0 到 9999 的整数。', 'Enter a whole number from 0 to 9999.')); return }
    try { setState(''); await save(Number(text)) } catch (e) { setState((e as Error).message); setText(String(value)) }
  }
  return (
    <form className="quantity" onSubmit={e => { e.preventDefault(); submit() }}>
      <input className={low ? 'low' : ''} inputMode="numeric" value={text} aria-label={label} onChange={e => setText(e.target.value.trim())} />
      {changed && <button className="primary">{t('保存', 'Save')}</button>}
      {!changed && low && <span className="low-note">{value === 0 ? t('缺货', 'Out') : t('偏低', 'Low')}</span>}
      {state && <span className="error" role="alert">{state}</span>}
    </form>
  )
}
