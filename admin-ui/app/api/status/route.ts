import { proxyBackend } from '@/lib/backend'

export const dynamic = 'force-dynamic'

export function GET() {
  return proxyBackend('/admin/status')
}
