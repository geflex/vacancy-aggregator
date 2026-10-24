

export class ApiError extends Error {
  status: number
  errors: string[]

  constructor(status: number, message: string, errors: string[] = []) {
    super(message)
    this.status = status
    this.errors = errors
  }
}

function errorFromBody(status: number, body: any): ApiError {
  const detail = body?.detail
  if (typeof detail === 'string') return new ApiError(status, detail)
  if (detail?.message) return new ApiError(status, detail.message, detail.errors ?? [])
  if (Array.isArray(detail)) {
    return new ApiError(status, 'Некорректный запрос', detail.map((d: any) => `${d.loc?.join('.')}: ${d.msg}`))
  }
  return new ApiError(status, `HTTP ${status}`)
}

export async function api<T>(path: string, init: RequestInit & { json?: unknown } = {}): Promise<T> {
  const { json, ...rest } = init
  const response = await fetch(`/api${path}`, {
    ...rest,
    headers: json !== undefined ? { 'Content-Type': 'application/json', ...rest.headers } : rest.headers,
    body: json !== undefined ? JSON.stringify(json) : rest.body,
  })
  if (!response.ok) {
    let body: unknown = null
    try {
      body = await response.json()
    } catch {
      /* not JSON */
    }
    throw errorFromBody(response.status, body)
  }
  return (response.status === 204 ? undefined : await response.json()) as T
}

/** Filters -> query string with repeated keys for lists (FastAPI convention). */
export function toQuery(params: Record<string, unknown>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === '') continue
    if (Array.isArray(value)) value.forEach((v) => search.append(key, String(v)))
    else search.append(key, String(value))
  }
  const text = search.toString()
  return text ? `?${text}` : ''
}

