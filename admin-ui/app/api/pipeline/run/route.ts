import { proxyBackend } from '@/lib/backend'

export const dynamic = 'force-dynamic'

export function POST() {
  return proxyBackend('/admin/pipeline/run', { method: 'POST' })
}
