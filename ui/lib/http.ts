// SPDX-License-Identifier: GPL-3.0-only
// Copyright (C) 2026 

export class HttpError extends Error {
  constructor(
    message: string,
    readonly status: number,
    /** The whole error body, for routes that say more than one message, like problems by field. */
    readonly body: Record<string, unknown> = {},
  ) {
    super(message);
  }
}

/** fetch + JSON, turning the API's `{ error }` bodies into thrown errors. */
export async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const res = await fetch(url, {
    ...init,
    headers: { "Content-Type": "application/json", ...init?.headers },
    cache: "no-store",
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new HttpError(body.error || `Server answered ${res.status}`, res.status, body);
  return body as T;
}
