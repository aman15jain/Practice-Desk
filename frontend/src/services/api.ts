import axios, { AxiosError } from "axios";

export const API_URL: string = (import.meta.env.VITE_API_URL as string | undefined) ?? "http://localhost:8000";
const TOKEN_KEY = "pd.token";

export const tokenStore = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

export const api = axios.create({ baseURL: API_URL });

api.interceptors.request.use((cfg) => {
  const t = tokenStore.get();
  if (t) cfg.headers.Authorization = `Bearer ${t}`;
  return cfg;
});

let onUnauthorized: (() => void) | null = null;
export const setUnauthorizedHandler = (fn: (() => void) | null) => { onUnauthorized = fn; };

api.interceptors.response.use(
  (r) => r,
  (err: AxiosError) => {
    const url = err.config?.url ?? "";
    if (err.response?.status === 401 && !url.includes("/auth/login") && !url.includes("/auth/register")) {
      tokenStore.clear();
      onUnauthorized?.();
    }
    return Promise.reject(err);
  },
);

/** Extract a human-readable message from the API error envelope. */
export function errMsg(e: unknown): string {
  const ax = e as AxiosError<any>;
  const d = ax?.response?.data;
  if (d?.error?.message) return d.error.message;
  if (typeof d?.detail === "string") return d.detail;
  if (Array.isArray(d?.detail)) return d.detail.map((x: any) => x.msg).join("; ");
  return ax?.message ?? "Unexpected error";
}
export const errStatus = (e: unknown): number | undefined => (e as AxiosError)?.response?.status;

/** Fetch a protected file with the bearer token (an <img>/<iframe> cannot send headers). */
export async function fetchBlob(path: string): Promise<Blob> {
  const r = await api.get(path, { responseType: "blob" });
  return r.data as Blob;
}

export async function downloadJson(path: string, filename: string) {
  const blob = await fetchBlob(path);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url; a.download = filename; a.click();
  URL.revokeObjectURL(url);
}
