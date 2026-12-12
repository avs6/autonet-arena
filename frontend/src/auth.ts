const KEY = "arenaToken";

export function getToken(): string {
  return localStorage.getItem(KEY) ?? "";
}

export function setToken(token: string) {
  if (token) localStorage.setItem(KEY, token);
  else localStorage.removeItem(KEY);
}