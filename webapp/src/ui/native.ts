import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useRef } from 'react'
import { useNavigate } from 'react-router'
import { api, type Schemas } from '../api/client'
import { t } from '../i18n'
import { confirm, tg } from '../telegram'
import { toast } from './toast'

/** Telegram'ning pastdagi asosiy tugmasi. */
export function useMainButton(text: string, onClick: () => void, busy: boolean): void {
  const handler = useRef(onClick)
  handler.current = onClick
  useEffect(() => {
    const button = tg?.MainButton
    if (!button) return
    const press = () => handler.current()
    button.onClick(press)
    button.show()
    return () => {
      button.offClick(press)
      button.hideProgress()
      button.enable()
      button.hide()
    }
  }, [])
  useEffect(() => {
    tg?.MainButton.setText(text)
  }, [text])
  useEffect(() => {
    const button = tg?.MainButton
    if (busy) {
      button?.disable()
      button?.showProgress(false)
    } else {
      button?.hideProgress()
      button?.enable()
    }
  }, [busy])
}

/** Orqaga: ilova ichida yurilgan bo'lsa oldingi ekran, havoladan ochilgan bo'lsa bo'lim boshi. */
export function useGoBack(): (fallback: string) => void {
  const navigate = useNavigate()
  return (fallback) => {
    if (window.history.state?.idx > 0) navigate(-1)
    else navigate(fallback, { replace: true })
  }
}

export function useBackButton(visible: boolean, onBack: () => void): void {
  const handler = useRef(onBack)
  handler.current = onBack
  useEffect(() => {
    const button = tg?.BackButton
    if (!button || !tg?.isVersionAtLeast('6.1') || !visible) return
    const press = () => handler.current()
    button.onClick(press)
    button.show()
    return () => {
      button.offClick(press)
      button.hide()
    }
  }, [visible])
}

/** Har qanday yozuvdan keyin hamma ekran yangilanadi: bitta to'lov qarz, hisobot va loyihaga ta'sir qiladi. */
export function useRefresh(): () => Promise<void> {
  const client = useQueryClient()
  return () => client.invalidateQueries()
}

export type Module = 'finance' | 'tasks' | 'equipment' | 'files' | 'templates'

/** Foydalanuvchi o'chirib qo'ygan bo'limlar ilovada ham ko'rinmaydi. */
export function useModules(): (module: Module) => boolean {
  const me = useQuery({ queryKey: ['me'], queryFn: api.me })
  return (module) => me.data?.settings.modules[module] ?? true
}

/** Server nima o'chishini aytadi (masalan "2 ta to'lov birga o'chadi"), foydalanuvchi tasdiqlaydi. */
export function useRemove(): (kind: Schemas['DeleteIn']['kind'], id: number) => Promise<boolean> {
  const refresh = useRefresh()
  return async (kind, id) => {
    try {
      const ask = await api.askDelete(kind, id)
      if (!(await confirm(`${t.common.remove}? ${ask.description}`))) {
        await api.cancelDelete(ask.token)
        return false
      }
      await api.confirmDelete(ask.token)
      toast.ok(t.common.removed)
      void refresh()
      return true
    } catch (error) {
      toast.error(error)
      return false
    }
  }
}

export async function copy(text: string): Promise<void> {
  try {
    await navigator.clipboard.writeText(text)
    toast.ok(t.common.copied)
  } catch {
    toast.error(null)
  }
}
