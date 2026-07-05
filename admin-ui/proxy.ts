import type { NextRequest } from 'next/server'
import { NextResponse } from 'next/server'

export function proxy(request: NextRequest) {
  const username = process.env.ADMIN_USERNAME
  const password = process.env.ADMIN_PASSWORD

  if (!username || !password) {
    return new NextResponse('Admin credentials are not configured', { status: 500 })
  }

  const authorization = request.headers.get('authorization')
  const expected = `Basic ${Buffer.from(`${username}:${password}`).toString('base64')}`

  if (authorization === expected) {
    return NextResponse.next()
  }

  return new NextResponse('Authentication required', {
    status: 401,
    headers: {
      'WWW-Authenticate': 'Basic realm="Telegram Agent Admin"',
    },
  })
}

export const config = {
  matcher: ['/((?!_next/static|_next/image|favicon.ico).*)'],
}
