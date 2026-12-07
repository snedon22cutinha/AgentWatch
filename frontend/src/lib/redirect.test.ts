import { describe, expect, it } from "vitest";

import { safeRedirectPath } from "./redirect";

describe("safeRedirectPath", () => {
  it.each(["/", "/traces?project=1&range=7d", "/settings#keys"])("accepts in-app path %s", (p) => {
    expect(safeRedirectPath(p)).toBe(p);
  });

  it.each([
    undefined,
    null,
    42,
    "",
    "https://evil.example",
    "//evil.example",
    "/\\evil.example",
    "/foo\\bar",
    "/\tevil",
    "javascript:alert(1)",
    "traces",
  ])("rejects %j", (p) => {
    expect(safeRedirectPath(p, "/home")).toBe("/home");
  });
});
