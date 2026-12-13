import type { Schemas } from '../api/client'
import type { Tone } from '../ui/base'

type Status = Schemas['Project']['status']

export const WAITING: Status = "mijoz ko'ryapti"
export const CLOSED: Status[] = ['topshirildi', 'bekor qilindi']

export const statusTone = (status: Status): Tone =>
  status === 'topshirildi' ? 'good' : status === "mijoz ko'ryapti" || status === 'tuzatish' ? 'warn' : 'plain'

export const dueTone = (days: number): Tone => (days < 0 ? 'bad' : days <= 1 ? 'warn' : 'plain')

export const upper = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1)
