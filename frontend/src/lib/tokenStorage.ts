/**
 * Access-token holder.
 *
 * The short-lived access token is kept in memory only, so script injection cannot read it from
 * storage. The long-lived refresh token is an httpOnly cookie that JavaScript never sees; after
 * a reload the API client uses it to get a new access token. localStorage holds just a "signed
 * in" flag: whether to try that, and the signal that another tab signed out.
 */

const SESSION_KEY = "agentwatch.session";
/** Where earlier versions kept the token itself. */
const LEGACY_KEY = "agentwatch.auth";
/** Treat the token as expired slightly early so requests don't race the expiry. */
const EXPIRY_SKEW_MS = 30_000;

type Listener = (signedIn: boolean) => void;
const listeners = new Set<Listener>();

let current: { accessToken: string; expiresAt: number } | null = null;

function safeStorage(): Storage | null {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
}

safeStorage()?.removeItem(LEGACY_KEY);

function notify(signedIn: boolean): void {
  for (const listener of listeners) listener(signedIn);
}

export const tokenStorage = {
  /** The access token, or null when there is none or it has (nearly) expired. */
  get(now: number = Date.now()): string | null {
    if (current && current.expiresAt - EXPIRY_SKEW_MS <= now) current = null;
    return current?.accessToken ?? null;
  },

  /** A session may exist, even if the access token has to be refreshed first. */
  hasSession(): boolean {
    return current !== null || safeStorage()?.getItem(SESSION_KEY) === "1";
  },

  set(accessToken: string, expiresInSeconds: number, now: number = Date.now()): void {
    current = { accessToken, expiresAt: now + expiresInSeconds * 1000 };
    safeStorage()?.setItem(SESSION_KEY, "1");
    notify(true);
  },

  clear(): void {
    const had = this.hasSession();
    current = null;
    safeStorage()?.removeItem(SESSION_KEY);
    if (had) notify(false);
  },

  subscribe(listener: Listener): () => void {
    listeners.add(listener);
    const onStorage = (event: StorageEvent) => {
      if (event.key !== SESSION_KEY && event.key !== null) return;
      const signedIn = safeStorage()?.getItem(SESSION_KEY) === "1";
      if (!signedIn) current = null;
      listener(signedIn);
    };
    window.addEventListener("storage", onStorage);
    return () => {
      listeners.delete(listener);
      window.removeEventListener("storage", onStorage);
    };
  },
};

export const SESSION_STORAGE_KEY = SESSION_KEY;
