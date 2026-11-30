export const API_BASE_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://127.0.0.1:8000";

export function docsUrl(): string {
  return `${API_BASE_URL}/docs`;
}

export function figureUrl(filename: string): string {
  return `${API_BASE_URL}/report/figures/${encodeURIComponent(filename)}`;
}

export function apiUrl(path: string): string {
  const p = path.startsWith("/") ? path : `/${path}`;
  return `${API_BASE_URL}${p}`;
}