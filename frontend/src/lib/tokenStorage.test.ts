import { describe, expect, it, vi } from "vitest";

import { TOKEN_STORAGE_KEY, tokenStorage } from "./tokenStorage";

describe("tokenStorage", () => {
  it("stores and returns a valid token", () => {
    tokenStorage.set("abc", 3600, 1_000_000);
    expect(tokenStorage.get(1_000_000)).toBe("abc");
    expect(tokenStorage.expiresAt()).toBe(1_000_000 + 3_600_000);
  });

  it("treats expired (and nearly expired) tokens as absent and removes them", () => {
    tokenStorage.set("abc", 60, 0);
    expect(tokenStorage.get(60_000 - 29_000)).toBeNull(); // within the 30 s skew
    expect(window.localStorage.getItem(TOKEN_STORAGE_KEY)).toBeNull();
  });

  it("ignores malformed storage", () => {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, "{not json");
    expect(tokenStorage.get()).toBeNull();
    window.localStorage.setItem(TOKEN_STORAGE_KEY, JSON.stringify({ accessToken: 1 }));
    expect(tokenStorage.get()).toBeNull();
  });

  it("notifies subscribers on set and clear", () => {
    const listener = vi.fn();
    const unsubscribe = tokenStorage.subscribe(listener);
    tokenStorage.set("x", 3600);
    tokenStorage.clear();
    tokenStorage.clear(); // no-op: nothing stored
    unsubscribe();
    tokenStorage.set("y", 3600);
    expect(listener.mock.calls).toEqual([["x"], [null]]);
  });
});
