// Language, server calls and formatting shared by every screen.
import { useCallback, useEffect, useRef, useState } from 'react'

export type Lang = 'zh' | 'en'
let lang: Lang = 'zh'
try {
  const saved = localStorage.getItem('hp_admin_lang')
  if (saved === 'en' || saved === 'zh') lang = saved
} catch { /* storage blocked: keep the default */ }
export const getLang = () => lang
export function saveLang(next: Lang) {
  lang = next
  document.documentElement.lang = next === 'zh' ? 'zh-CN' : 'en'
  try { localStorage.setItem('hp_admin_lang', next) } catch { /* not remembered */ }
}
export const t = (zh: string, en: string) => (lang === 'zh' ? zh : en)

/** Where an order was placed */
export type Source = 'agent' | 'web' | 'store'
export const SOURCES: Source[] = ['agent', 'web', 'store']
export const sourceName = (s: Source) =>
  ({ agent: t('WagReply 聊天', 'WagReply chat'), web: t('网页下单', 'Website'), store: t('门店下单', 'In store') })[s]

// The server answers in English; these are the messages staff can run into
const SERVER_ZH: Record<string, string> = {
  'Wrong email or password.': '邮箱或密码不对。',
  'Too many requests. Please wait a minute and try again.': '尝试次数太多，请过几分钟再试。',
  'Sign-in is not set up yet. Set ADMIN_EMAIL and ADMIN_PASSWORD on the server.': '还没有设置登录账号。请先在服务器上设置 ADMIN_EMAIL 和 ADMIN_PASSWORD（密码至少 10 位）。',
  'That time slot is already taken. Please choose a different time.': '这个时段已经有人约了，请换一个时间。',
  'Please choose a store, date and time from the list.': '请选择门店、日期和时间。',
  'Please enter a name, and a valid email if you add one.': '请填写姓名；如果填了邮箱，请确认格式正确。',
  'This was just changed somewhere else. Please refresh.': '这条记录刚刚在别处被改过，请刷新后再操作。',
  'The stock just changed, probably because of an order. Please check the new number.': '库存刚刚变了，可能是有人下单。请核对新的数量。',
  "Please choose a store, order type and a date that isn't in the future.": '请选择门店、下单方式和日期，日期不能是将来。',
  'Please enter a valid email address.': '邮箱格式不对。',
  'Please check the items, quantities and prices.': '请检查商品、数量和价格。',
  "This store doesn't have enough stock for these items.": '这家门店的库存不够。',
  'Please enter a whole number from 0 to 9999.': '请输入 0 到 9999 的整数。',
  "This change isn't possible.": '不能这样修改。',
}

export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message) }
}

export async function api<T>(path: string, method = 'GET', body?: unknown): Promise<T> {
  let res: Response
  try {
    res = await fetch('/admin/api' + path, {
      method,
      headers: { 'X-Admin-Request': '1', ...(body === undefined ? {} : { 'Content-Type': 'application/json' }) },
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: AbortSignal.timeout(30000),
    })
  } catch {
    throw new ApiError(t('连接不上服务器，请检查网络后重试。', "Can't reach the server. Check your connection and try again."), 0)
  }
  const data = await res.json().catch(() => null)
  if (!res.ok || data === null) {
    if (res.status === 401 && path !== '/login') window.dispatchEvent(new Event('signed-out'))
    const detail = typeof data?.detail === 'string' ? data.detail : 'Something went wrong. Please try again.'
    throw new ApiError(lang === 'zh' ? SERVER_ZH[detail] ?? '出了点问题，请重试。' : detail, res.status)
  }
  return data as T
}

/** Load a path, again whenever it changes, on reload(), and every minute while the tab is visible. */
export function useLoad<T>(path: string) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState('')
  const latest = useRef(0)
  const reload = useCallback(async () => {
    const id = ++latest.current
    try {
      const next = await api<T>(path)
      if (id === latest.current) { setData(next); setError('') }
    } catch (e) {
      if (id === latest.current) setError((e as Error).message)
    }
  }, [path])
  useEffect(() => {
    reload()
    const timer = setInterval(() => { if (!document.hidden) reload() }, 60000)
    return () => { clearInterval(timer); latest.current++ }
  }, [reload])
  return { data, error, reload }
}

/** The value, once it has stopped changing for a moment (for search boxes). */
export function useSettled(value: string) {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), 300)
    return () => clearTimeout(timer)
  }, [value])
  return settled
}

const locale = () => (lang === 'zh' ? 'zh-CN' : 'en-CA')
export const money = (cents: number) => '$' + (cents / 100).toLocaleString('en-CA', { minimumFractionDigits: 2 })
export const shortStore = (store: string) => store.replace('Happy Paws ', '')
/** '2026-12-19' -> '12月19日 周六' */
export const day = (date: string) =>
  new Date(date + 'T12:00:00').toLocaleDateString(locale(), { month: 'short', day: 'numeric', weekday: 'short' })
/** When something came in, in store time */
export const when = (utc: string) =>
  new Date(utc).toLocaleString(locale(), { timeZone: 'America/Toronto', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' })
