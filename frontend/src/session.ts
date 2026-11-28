import { useSyncExternalStore } from "react";

// Who is logged in, shared by every component. The token lives in memory and in
// localStorage so a reload keeps the session (spec Phase 6). localStorage is readable by
// any script on the page, so an XSS bug could steal it; an httpOnly cookie would not
// be readable (decision 023).

export type User = { id: string; email: string; display_name: string };
export type Session = { token: string; user: User; expiresAt: number };

const KEY = "cinematch.session";
const listeners = new Set<() => void>();
let current: Session | null = load();

function load(): Session | null {
  try {
    const stored = JSON.parse(localStorage.getItem(KEY) ?? "null") as Session | null;
    // An expired token would only earn a 401 on the first request: drop it now.
    return stored && stored.expiresAt > Date.now() ? stored : null;
  } catch {
    return null; // storage blocked (private mode) or corrupted: start logged out
  }
}

export function getSession(): Session | null {
  return current;
}

export function setSession(session: Session | null): void {
  current = session;
  try {
    if (session) localStorage.setItem(KEY, JSON.stringify(session));
    else localStorage.removeItem(KEY);
  } catch {
    // Storage unavailable: the session still works until the tab closes.
  }
  listeners.forEach((listener) => listener());
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

// Logging in or out in another tab updates this one too.
window.addEventListener("storage", (event) => {
  if (event.key === KEY) {
    current = load();
    listeners.forEach((listener) => listener());
  }
});

/** The current session; components re-render when it changes. */
export function useSession(): Session | null {
  return useSyncExternalStore(subscribe, getSession);
}
