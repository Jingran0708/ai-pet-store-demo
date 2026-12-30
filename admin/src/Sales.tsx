import { useState } from 'react'
import { day, money, shortStore, SOURCES, sourceName, t, useLoad, type Source } from './lib'
import { ListState } from './ui'

type Cell = { orders: number; cents: number }
type Bucket = { date: string } & Record<Source, Cell>
interface Data { buckets: Bucket[]; previous: Cell; demo: boolean; step: number }
type Measure = keyof Cell

const sum = (buckets: Bucket[], m: Measure, only?: Source) =>
  buckets.reduce((n, b) => n + SOURCES.reduce((k, s) => k + (!only || s === only ? b[s][m] : 0), 0), 0)

export function Sales({ stores }: { stores: string[] }) {
  const [days, setDays] = useState(30)
  const [store, setStore] = useState('')
  const [table, setTable] = useState(false)
  const { data, error, reload } = useLoad<Data>('/sales?' + new URLSearchParams({ days: String(days), store }))
  const buckets = data?.buckets ?? []
  const orders = sum(buckets, 'orders'), cents = sum(buckets, 'cents')
  const before = data?.previous
  const span = (b: Bucket) => data?.step === 7 ? t(`${day(b.date)} 起一周`, `Week from ${day(b.date)}`) : day(b.date)

  return (
    <section>
      <h1>{t('销售', 'Sales')}</h1>
      <div className="filters">
        <div className="views" role="group">
          {([[7, t('近 7 天', '7 days')], [30, t('近 30 天', '30 days')], [91, t('近 13 周', '13 weeks')]] as const).map(([n, label]) =>
            <button key={n} aria-pressed={days === n} onClick={() => setDays(n)}>{label}</button>)}
        </div>
        <select value={store} onChange={e => setStore(e.target.value)} aria-label={t('门店', 'Store')}>
          <option value="">{t('全部门店', 'All stores')}</option>
          {stores.map(s => <option key={s} value={s}>{shortStore(s)}</option>)}
        </select>
        <button onClick={() => setTable(!table)} aria-pressed={table}>{table ? t('看图表', 'Show charts') : t('看表格', 'Show table')}</button>
      </div>
      {(error || !data) && <ListState loading={!data} error={error} onRetry={reload} total={0} shown={0} empty="" />}
      {data && <>
        {data.demo && <p className="warning">{t('这些数字包含演示订单。', 'These figures include sample orders.')}</p>}
        <div className="tiles">
          <Tile label={t('交易额', 'Sales')} value={money(cents)} now={cents} before={before!.cents} />
          <Tile label={t('订单量', 'Orders')} value={String(orders)} now={orders} before={before!.orders} />
          <Tile label={t('平均每单', 'Average order')} value={orders ? money(Math.round(cents / orders)) : '–'}
            now={orders ? cents / orders : 0} before={before!.orders ? before!.cents / before!.orders : 0} />
        </div>
        <div className="table"><table className="types">
          <thead><tr><th>{t('下单方式', 'Order type')}</th><th>{t('订单量', 'Orders')}</th><th>{t('交易额', 'Sales')}</th></tr></thead>
          <tbody>{SOURCES.map(s => {
            const n = sum(buckets, 'orders', s)
            return <tr key={s}>
              <th scope="row"><i className={'key ' + s} />{sourceName(s)}</th>
              <td>{n}{orders > 0 && <span className="muted"> {Math.round(n / orders * 100)}%</span>}</td>
              <td>{money(sum(buckets, 'cents', s))}</td>
            </tr>
          })}</tbody>
        </table></div>
        {table ? (
          <div className="table"><table className="numbers">
            <thead><tr><th>{t('日期', 'Date')}</th>{SOURCES.map(s => <th key={s}>{sourceName(s)}</th>)}<th>{t('合计', 'Total')}</th></tr></thead>
            <tbody>{[...buckets].reverse().map(b => <tr key={b.date}>
              <th scope="row">{span(b)}</th>
              {SOURCES.map(s => <td key={s}>{b[s].orders}<span className="muted">{money(b[s].cents)}</span></td>)}
              <td>{sum([b], 'orders')}<span className="muted">{money(sum([b], 'cents'))}</span></td>
            </tr>)}</tbody>
          </table></div>
        ) : <div className="charts">
          <Columns title={t('订单量', 'Orders')} measure="orders" buckets={buckets} span={span} format={String} />
          <Columns title={t('交易额', 'Sales')} measure="cents" buckets={buckets} span={span} format={money} />
        </div>}
        <p className="muted">{t('交易额含税和运费。已取消和付款未完成的订单不计入。', 'Sales include tax and delivery. Cancelled and unpaid orders are left out.')}</p>
      </>}
    </section>
  )
}

function Tile({ label, value, now, before }: { label: string; value: string; now: number; before: number }) {
  const change = before ? Math.round((now / before - 1) * 100) : null
  return (
    <div>
      <span>{label}</span>
      <strong>{value}</strong>
      <span className="muted">{change === null ? t('上一期没有订单', 'No orders in the period before')
        : change === 0 ? t('和上一期持平', 'Same as the period before')
        : t(`比上一期${change > 0 ? '多' : '少'} ${Math.abs(change)}%`, `${Math.abs(change)}% ${change > 0 ? 'more' : 'less'} than the period before`)}</span>
    </div>
  )
}

/** A round step so that at most four grid lines cover the largest column. */
function gridStep(max: number, smallest: number) {
  const rough = Math.max(max / 4, smallest)
  const power = 10 ** Math.floor(Math.log10(rough))
  return [1, 2, 5, 10].map(n => n * power).find(n => n >= rough - 1e-9)!
}

function Columns({ title, measure, buckets, span, format }: {
  title: string; measure: Measure; buckets: Bucket[]; span: (b: Bucket) => string; format: (n: number) => string
}) {
  const [active, setActive] = useState<number | null>(null)
  const totals = buckets.map(b => sum([b], measure))
  const step = gridStep(Math.max(...totals), measure === 'cents' ? 100 : 1)
  const lines = Math.max(1, Math.ceil(Math.max(...totals) / step))
  const top = step * lines
  const every = Math.ceil(buckets.length / 6)
  const tick = (n: number) => measure === 'cents' ? '$' + (n / 100).toLocaleString('en-CA') : String(n)
  const b = active === null ? null : buckets[active]
  return (
    <figure>
      <figcaption>{title}</figcaption>
      <div className="plot" onMouseLeave={() => setActive(null)}>
        <div className="grid" aria-hidden="true">
          {Array.from({ length: lines + 1 }, (_, i) => <span key={i} style={{ bottom: `${i / lines * 100}%` }}>{tick(i * step)}</span>)}
        </div>
        <div className="columns">
          {buckets.map((x, i) => (
            <div key={x.date} className={'column' + (active === i ? ' active' : '')} tabIndex={0} role="img"
              aria-label={`${span(x)}: ${SOURCES.map(s => `${sourceName(s)} ${format(x[s][measure])}`).join(', ')}`}
              onMouseEnter={() => setActive(i)} onClick={() => setActive(i)} onFocus={() => setActive(i)} onBlur={() => setActive(null)}>
              <div className="stack">
                {[...SOURCES].reverse().filter(s => x[s][measure] > 0).map(s =>
                  <i key={s} className={'key ' + s} style={{ height: `${x[s][measure] / top * 100}%` }} />)}
              </div>
              {(buckets.length - 1 - i) % every === 0 && <span className="date">{day(x.date).replace(/ ?周.|^\w+\.?, /, '')}</span>}
            </div>
          ))}
        </div>
        {b && active !== null && (
          <div className="tip" style={active < buckets.length / 2 ? { left: `calc(56px + (100% - 56px) * ${(active + 1) / buckets.length})` } : { right: `calc((100% - 56px) * ${1 - active / buckets.length})` }}>
            <strong>{span(b)}</strong>
            {SOURCES.map(s => <div key={s}><span><i className={'key ' + s} />{sourceName(s)}</span><b>{format(b[s][measure])}</b></div>)}
            <div><span>{t('合计', 'Total')}</span><b>{format(totals[active])}</b></div>
          </div>
        )}
      </div>
    </figure>
  )
}
