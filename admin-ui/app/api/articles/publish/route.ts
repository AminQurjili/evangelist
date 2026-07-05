import { proxyBackend } from '@/lib/backend'

export const dynamic = 'force-dynamic'

export async function POST(request: Request) {
  return proxyBackend('/admin/articles/publish', {
    method: 'POST',
    headers: {
      'content-type': request.headers.get('content-type') ?? 'application/json',
    },
    body: await request.text(),
  })
}
