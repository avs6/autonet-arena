import { getToken } from "./auth";

export type ApiOptions = {
  method?: string;
  body?: unknown;
  console?: boolean;
  token?: string;
};

export async function api<T>(path: string, options: ApiOptions = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  const token = options.token ?? getToken();
  if (token) headers["Authorization"] = `Bearer ${token}`;
  if (options.console && !token) headers["X-ANL4-Console"] = "1";
  const response = await fetch(path, {
    method: options.method ?? "GET",
    headers,
    body: options.body === undefined ? undefined : JSON.stringify(options.body),
    cache: "no-store",
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof data.detail === "string" ? data.detail : `Request failed (${response.status})`);
  }
  return data as T;
}