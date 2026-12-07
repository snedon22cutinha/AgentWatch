import { describe, expect, it, vi } from "vitest";

import { SESSION_STORAGE_KEY, tokenStorage } from "./tokenStorage";

const everyStoredValue = () =>
  Object.keys(window.localStorage).map((k) => window.localStorage.getItem(k));

describe("tokenStorage", () => {
  it("keeps the token in memory, never in localStorage", () => {
    tokenStorage.set("very-secret", 3600, 1_000_000);
    expect(tokenStorage.get(1_000_000)).toBe("very-secret");
    expect(everyStoredValue().join()).not.toContain("very-secret");
  });

  it("drops an expired token but remembers there is a session to refresh", () => {
    tokenStorage.set("abc", 60, 0);
    expect(tokenStorage.get(60_000 - 29_000)).toBeNull(); // within the 30 s skew
    expect(tokenStorage.hasSession()).toBe(true);
  });

  it("notifies subscribers on set and clear", () => {
    const listener = vi.fn();
    const unsubscribe = tokenStorage.subscribe(listener);
    tokenStorage.set("x", 3600);
    tokenStorage.clear();
    tokenStorage.clear(); // no-op: no session
    unsubscribe();
    tokenStorage.set("y", 3600);
    expect(listener.mock.calls).toEqual([[true], [false]]);
  });

  it("drops the token when another tab signs out", () => {
    tokenStorage.set("x", 3600);
    const listener = vi.fn();
    const unsubscribe = tokenStorage.subscribe(listener);
    window.localStorage.removeItem(SESSION_STORAGE_KEY);
    window.dispatchEvent(new StorageEvent("storage", { key: SESSION_STORAGE_KEY }));
    expect(tokenStorage.get()).toBeNull();
    expect(listener).toHaveBeenCalledWith(false);
    unsubscribe();
  });
});
