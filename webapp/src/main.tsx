import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { Component, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { BrowserRouter } from 'react-router'
import { ApiError } from './api/client'
import { App, Outside } from './app'
import './index.css'
import { Failed } from './ui/base'
import { insideTelegram, startPath, startTelegram, tg } from './telegram'

startTelegram()
const start = startPath(tg?.initDataUnsafe.start_param)
if (start && window.location.pathname === '/') window.history.replaceState(null, '', start)

const client = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 15_000, refetchOnWindowFocus: true,
      // Faqat aloqa uzilganda qayta uriniladi: server rad etgan so'rovni takrorlash foydasiz
      retry: (count, error) => count < 2 && error instanceof ApiError && error.code === 'network',
    },
  },
})

/** Kutilmagan xatoda yoki server yangilanib, eski fayl topilmaganda: oq ekran o'rniga qayta yuklash tugmasi */
class Guard extends Component<{ children: ReactNode }, { error: unknown }> {
  state = { error: null }
  static getDerivedStateFromError = (error: unknown) => ({ error })
  render() {
    return this.state.error ? <div className="p-4 pt-16"><Failed error={this.state.error} retry={() => window.location.reload()} /></div> : this.props.children
  }
}

createRoot(document.getElementById('root')!).render(
  insideTelegram ? <QueryClientProvider client={client}><BrowserRouter><Guard><App /></Guard></BrowserRouter></QueryClientProvider> : <Outside />,
)
