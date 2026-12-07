import { describe, expect, it } from "vitest";

import { ApiError, errorFromResponse, getErrorMessage, getFieldErrors } from "./errors";
import { shouldRetry } from "./queryClient";

describe("getFieldErrors", () => {
  it("maps 422 validation details by last path segment", () => {
    const error = errorFromResponse(
      422,
      {
        error: {
          code: "validation_error",
          message: "Request validation failed",
          details: [
            { field: "email", message: "value is not a valid email address", type: "value_error" },
            { field: "password", message: "String should have at least 8 characters", type: "x" },
            { field: "nested.full_name", message: "Value error, too long", type: "value_error" },
            { nonsense: true },
          ],
        },
      },
      null,
    );
    expect(getFieldErrors(error)).toEqual({
      email: "value is not a valid email address",
      password: "String should have at least 8 characters",
      full_name: "too long",
    });
  });

  it("returns {} for other errors", () => {
    expect(getFieldErrors(new Error("x"))).toEqual({});
    expect(getFieldErrors(new ApiError({ status: 409, code: "conflict", message: "dup" }))).toEqual(
      {},
    );
  });
});

describe("getErrorMessage", () => {
  it("uses the backend message for 4xx", () => {
    expect(
      getErrorMessage(new ApiError({ status: 409, code: "conflict", message: "Already exists" })),
    ).toBe("Already exists");
  });

  it("hides server internals on 5xx", () => {
    expect(
      getErrorMessage(
        new ApiError({ status: 500, code: "internal_error", message: "Traceback ..." }),
      ),
    ).toBe("The server hit an unexpected error.");
  });

  it("explains network errors and unknown throws", () => {
    expect(
      getErrorMessage(new ApiError({ status: 0, code: "network_error", message: "x" })),
    ).toMatch(/Can't reach/);
    expect(getErrorMessage("boom")).toBe("Something went wrong.");
  });
});

describe("shouldRetry", () => {
  const err = (status: number, code = "x") => new ApiError({ status, code, message: "" });
  it("retries transient errors up to twice", () => {
    expect(shouldRetry(0, err(503))).toBe(true);
    expect(shouldRetry(1, err(0, "network_error"))).toBe(true);
    expect(shouldRetry(2, err(503))).toBe(false);
  });
  it("never retries client errors or unknown throws", () => {
    expect(shouldRetry(0, err(401))).toBe(false);
    expect(shouldRetry(0, err(404))).toBe(false);
    expect(shouldRetry(0, err(0, "aborted"))).toBe(false);
    expect(shouldRetry(0, new Error("x"))).toBe(false);
  });
});
