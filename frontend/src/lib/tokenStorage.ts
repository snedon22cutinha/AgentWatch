/**
 * Access-token persistence.
 *
 * The backend issues a short-lived JWT (ACCESS_TOKEN_EXPIRE_MINUTES, default 60) and no refresh
 * token yet (Phase 10). We keep it in localStorage so a reload does not log the user out, store
 * its expiry next to it, and treat an expired token as absent. Listeners are notified on change,
 * including changes made in other tabs (storage event).
 */

const STORAGE_KEY = "agentwatch.auth";
/** Treat the token as expired slightly early so requests don't race the expiry. */
const EXPIRY_SKEW_MS = 30_000;

interface StoredToken {
  accessToken: string;
  expiresAt: number; // epoch ms
}

type Listener = (token: string | null) => void;
const listeners = new Set<Listener>();

function safeStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

function read(): StoredToken | null {
  const raw = safeStorage()?.getItem(STORAGE_KEY);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Partial<StoredToken>;
    if (typeof parsed.accessToken !== "string" || typeof parsed.expiresAt !== "number") {
      return null;
    }
    return { accessToken: parsed.accessToken, expiresAt: parsed.expiresAt };
  } catch {
    return null;
  }
}

function notify(token: string | null): void {
  for (const listener of listeners) listener(token);
}

export const tokenStorage = {
  /** The stored token, or null when missing, malformed or expired. */
  get(now: number = Date.now()): string | null {
    const stored = read();
    if (!stored) return null;
    if (stored.expiresAt - EXPIRY_SKEW_MS <= now) {
      safeStorage()?.removeItem(STORAGE_KEY);
      return null;
    }
    return stored.accessToken;
  },

  /** Epoch ms when the stored token expires, or null. */
  expiresAt(): number | null {
    return read()?.expiresAt ?? null;
  },

  set(accessToken: string, expiresInSeconds: number, now: number = Date.now()): void {
    const value: StoredToken = { accessToken, expiresAt: now + expiresInSeconds * 1000 };
    safeStorage()?.setItem(STORAGE_KEY, JSON.stringify(value));
    notify(accessToken);
  },

  clear(): void {
    const had = read() !== null;
    safeStorage()?.removeItem(STORAGE_KEY);
    if (had) notify(null);
  },

  subscribe(listener: Listener): () => void {
    listeners.add(listener);
    const onStorage = (event: StorageEvent) => {
      if (event.key === STORAGE_KEY || event.key === null) listener(tokenStorage.get());
    };
    window.addEventListener("storage", onStorage);
    return () => {
      listeners.delete(listener);
      window.removeEventListener("storage", onStorage);
    };
  },
};

export const TOKEN_STORAGE_KEY = STORAGE_KEY;
