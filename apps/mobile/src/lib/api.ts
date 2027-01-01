import { config } from './config';
import { supabase } from './supabase';

export class ApiError extends Error {
  status: number;
  alternatives: string[];

  constructor(status: number, message: string, alternatives: string[] = []) {
    super(message);
    this.status = status;
    this.alternatives = alternatives;
  }
}

/** Call the Lately backend as the signed-in user. A FormData body goes up as a file upload. */
export async function api<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  const { data } = await supabase.auth.getSession();
  const headers: Record<string, string> = {};
  if (data.session?.access_token) headers.Authorization = `Bearer ${data.session.access_token}`;
  const form = typeof FormData !== 'undefined' && init.body instanceof FormData;
  if (init.body !== undefined && !form) headers['Content-Type'] = 'application/json';

  let response: Response;
  try {
    response = await fetch(`${config.apiUrl}${path}`, {
      method: init.method ?? 'GET',
      headers,
      body: init.body === undefined ? undefined : form ? (init.body as FormData) : JSON.stringify(init.body),
    });
  } catch {
    throw new ApiError(0, "Lately can't reach its server. Check your connection and try again.");
  }

  if (!response.ok) {
    let detail: unknown = null;
    try {
      detail = (await response.json()).detail;
    } catch {
      // Not JSON: fall through to the generic message.
    }
    if (detail && typeof detail === 'object' && 'reason' in detail) {
      const { reason, alternatives } = detail as { reason: string; alternatives?: string[] };
      throw new ApiError(response.status, reason, alternatives ?? []);
    }
    throw new ApiError(response.status, typeof detail === 'string' ? detail : 'Something went wrong on our side. Try again.');
  }
  return (await response.json()) as T;
}

export function query(params: Record<string, string | number | undefined>): string {
  const parts = Object.entries(params)
    .filter(([, value]) => value !== undefined)
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(String(value))}`);
  return parts.length ? `?${parts.join('&')}` : '';
}
