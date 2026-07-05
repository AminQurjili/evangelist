const BACKEND_URL = process.env.BACKEND_URL ?? 'http://localhost:8090'

export async function proxyBackend(path: string, init: RequestInit = {}) {
  const username = process.env.ADMIN_USERNAME
  const password = process.env.ADMIN_PASSWORD

  if (!username || !password) {
    return Response.json({ error: 'Admin credentials are not configured' }, { status: 500 })
  }

  const headers = new Headers(init.headers)
  headers.set('authorization', `Basic ${Buffer.from(`${username}:${password}`).toString('base64')}`)

  const response = await fetch(new URL(path, BACKEND_URL), {
    ...init,
    headers,
    cache: 'no-store',
  })
  const body = await response.text()
  const contentType = response.headers.get('content-type') ?? 'application/json'

  return new Response(body, {
    status: response.status,
    headers: {
      'content-type': contentType,
    },
  })
}
