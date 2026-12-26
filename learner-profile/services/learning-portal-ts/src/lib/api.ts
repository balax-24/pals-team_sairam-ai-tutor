export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://localhost:8010";

const KEY_NAME = "pals_access_key";
export const KEY_NEEDED = "pals-access-key-needed";

/** Kept for this browser tab only. */
export function getAccessKey(): string {
  return typeof window === "undefined" ? "" : window.sessionStorage.getItem(KEY_NAME) || "";
}

export function setAccessKey(key: string): void {
  if (key) window.sessionStorage.setItem(KEY_NAME, key);
  else window.sessionStorage.removeItem(KEY_NAME);
}

export async function apiFetch<T = unknown>(
  path: string,
  init?: RequestInit
): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    cache: "no-store",
    headers: {
      ...(getAccessKey() ? { "X-API-Key": getAccessKey() } : {}),
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers || {}),
    },
  });
  const data = await res.json().catch(() => ({}));
  if (res.status === 401 && typeof window !== "undefined") {
    window.dispatchEvent(new Event(KEY_NEEDED));
  }
  if (!res.ok) {
    throw new Error(data.detail || data.title || `HTTP ${res.status}`);
  }
  return data as T;
}

export function tierColor(tier: string): string {
  switch (tier) {
    case "Mastered":
      return "bg-[#1E6B47] text-white";
    case "Proficient":
      return "bg-[#0F6A6B] text-white";
    case "Developing":
      return "bg-[#B47B1B] text-white";
    case "Needs Remediation":
      return "bg-[#B84A27] text-white";
    case "Prereq-Locked":
      return "bg-[#5E439C] text-white";
    default:
      return "bg-slate-600 text-white";
  }
}

export function barColor(tier: string): string {
  switch (tier) {
    case "Mastered":
      return "bg-[#1E6B47]";
    case "Proficient":
      return "bg-[#0F6A6B]";
    case "Developing":
      return "bg-[#B47B1B]";
    case "Needs Remediation":
      return "bg-[#B84A27]";
    case "Prereq-Locked":
      return "bg-[#5E439C]";
    default:
      return "bg-slate-500";
  }
}
