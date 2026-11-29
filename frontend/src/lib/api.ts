import { apiUrl } from "./config";

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function apiGet<T>(path: string, init?: RequestInit): Promise<T> {
  const url = apiUrl(path);
  let res: Response;
  try {
    res = await fetch(url, {
      method: "GET",
      cache: init?.cache ?? "no-store",
      ...init,
    });
  } catch (e) {
    throw new ApiError(`Network error reaching ${url}: ${(e as Error).message}`, 0);
  }
  if (!res.ok) {
    const text = await res.text().catch(() => "");
    throw new ApiError(text || `Request failed (${res.status})`, res.status);
  }
  return (await res.json()) as T;
}