import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { Appointments } from './Appointments'
import { Inquiries } from './Inquiries'
import { Orders } from './Orders'
import { Sales } from './Sales'
import { Stock } from './Stock'
import { api, ApiError, getLang, saveLang, t, useLoad, type Lang } from './lib'

export interface Overview {
  today: number; upcoming: number; new_orders: number; open_inquiries: number; low_stock: number; week_orders: number
  date: string; permanent: boolean; stores: string[]
}

type Tab = 'appointments' | 'orders' | 'sales' | 'inquiries' | 'stock'
const TABS: Tab[] = ['appointments', 'orders', 'sales', 'inquiries', 'stock']
const tabFromUrl = (): Tab => TABS.find(x => x === location.hash.slice(1)) ?? 'appointments'

export function App() {
  const [lang, setLang] = useState<Lang>(getLang())
  const [signedIn, setSignedIn] = useState<boolean | null>(null)
  const [problem, setProblem] = useState('')

  const check = () => {
    setProblem('')
    api('/overview').then(() => setSignedIn(true)).catch((e: ApiError) => {
      if (e.status === 401) setSignedIn(false); else setProblem(e.message)
    })
  }
  useEffect(() => {
    saveLang(lang)
    check()
    const out = () => setSignedIn(false)
    window.addEventListener('signed-out', out)
    return () => window.removeEventListener('signed-out', out)
  }, [])

  const switchLang = () => { const next = lang === 'zh' ? 'en' : 'zh'; saveLang(next); setLang(next) }
  const langButton = <button type="button" className="quiet" onClick={switchLang}>{lang === 'zh' ? 'English' : '中文'}</button>
  document.title = t('Happy Paws 店主后台', 'Happy Paws dashboard')

  if (problem) return <main className="center"><p className="error">{problem}</p><button onClick={check}>{t('重试', 'Try again')}</button></main>
  if (signedIn === null) return <main className="center muted">{t('加载中...', 'Loading...')}</main>
  if (!signedIn) return <SignIn langButton={langButton} onDone={() => setSignedIn(true)} />
  return <Dashboard key={lang} langButton={langButton} onSignOut={() => setSignedIn(false)} />
}

function SignIn({ langButton, onDone }: { langButton: ReactNode; onDone: () => void }) {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const form = new FormData(e.currentTarget)
    setBusy(true); setError('')
    try {
      await api('/login', 'POST', { email: form.get('email'), password: form.get('password') })
      onDone()
    } catch (err) { setError((err as Error).message); setBusy(false) }
  }
  return (
    <main className="center">
      <form className="signin" onSubmit={submit}>
        <div className="row between"><span className="logo">Happy Paws</span>{langButton}</div>
        <h1>{t('登录店主后台', 'Sign in to the dashboard')}</h1>
        <label>{t('邮箱', 'Email')}<input name="email" type="email" autoComplete="username" required autoFocus /></label>
        <label>{t('密码', 'Password')}<input name="password" type="password" autoComplete="current-password" required /></label>
        {error && <p className="error" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{busy ? t('登录中...', 'Signing in...') : t('登录', 'Sign in')}</button>
      </form>
    </main>
  )
}

function Dashboard({ langButton, onSignOut }: { langButton: ReactNode; onSignOut: () => void }) {
  const [tab, setTab] = useState<Tab>(tabFromUrl)
  const { data, reload } = useLoad<Overview>('/overview')
  useEffect(() => {
    const change = () => setTab(tabFromUrl())
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
  }, [])
  const signOut = async () => { try { await api('/logout', 'POST') } catch { /* signed out anyway */ } onSignOut() }

  const stores = data?.stores ?? []
  const tabs: Record<Tab, [string, number | undefined, string]> = {
    appointments: [t('预约', 'Bookings'), data?.today, t('今天到店', 'visiting today')],
    orders: [t('订单', 'Orders'), data?.new_orders, t('新订单', 'new')],
    sales: [t('销售', 'Sales'), data?.week_orders, t('近 7 天订单', 'orders in 7 days')],
    inquiries: [t('咨询', 'Inquiries'), data?.open_inquiries, t('待回复', 'waiting for a reply')],
    stock: [t('库存', 'Stock'), data?.low_stock, t('快缺货', 'running low')],
  }
  return (
    <>
      <header>
        <div className="wrap row between">
          <span className="logo">Happy Paws</span>
          <div className="row">
            {langButton}
            <button className="quiet" onClick={signOut}>{t('退出', 'Sign out')}</button>
          </div>
        </div>
        <nav className="wrap" aria-label={t('后台栏目', 'Sections')}>
          {TABS.map(id => (
            <a key={id} href={'#' + id} aria-current={tab === id ? 'page' : undefined}>
              <span className="tab-name">{tabs[id][0]}</span>
              <span className="tab-count"><b>{tabs[id][1] ?? '–'}</b> {tabs[id][2]}</span>
            </a>
          ))}
        </nav>
      </header>
      <main className="wrap">
        {data && !data.permanent && (
          <p className="warning">{t(
            '还没有连接正式数据库：网站每次重启或更新，这里的预约、订单和咨询都会清空。',
            'No permanent database is connected: appointments, orders and inquiries are erased whenever the site restarts or updates.')}</p>
        )}
        {tab === 'appointments' && <Appointments stores={stores} today={data?.date ?? ''} onChange={reload} />}
        {tab === 'orders' && <Orders stores={stores} today={data?.date ?? ''} onChange={reload} />}
        {tab === 'sales' && <Sales stores={stores} />}
        {tab === 'inquiries' && <Inquiries onChange={reload} />}
        {tab === 'stock' && <Stock onChange={reload} />}
      </main>
    </>
  )
}
