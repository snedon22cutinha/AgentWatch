import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { SESSION_STORAGE_KEY, tokenStorage } from "@/lib/tokenStorage";
import { errorBody, mockFetch } from "@/test/fetchMock";
import { makeProject, page, testUser } from "@/test/fixtures";
import { renderApp } from "@/test/render";

const signedInRoutes = {
  "GET /auth/me": { body: testUser },
  "GET /projects": { body: page([makeProject()]) },
};

describe("route guard", () => {
  it("redirects anonymous users to /login, remembering where they were going", async () => {
    mockFetch({});
    const { router } = renderApp("/traces?range=7d");
    expect(
      await screen.findByRole("heading", { name: "Sign in to AgentWatch" }),
    ).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(router.state.location.state).toEqual({ from: "/traces?range=7d" });
  });

  it("loads the current user from a stored token and renders the shell", async () => {
    tokenStorage.set("good", 3600);
    const { calls } = mockFetch(signedInRoutes);
    renderApp("/");
    expect(await screen.findByText("Ada Lovelace")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(calls.find((c) => c.url.pathname === "/api/v1/auth/me")?.headers.Authorization).toBe(
      "Bearer good",
    );
  });

  it("restores the session after a reload using the refresh cookie", async () => {
    window.localStorage.setItem(SESSION_STORAGE_KEY, "1"); // memory is empty after a reload
    const { calls } = mockFetch({
      "POST /auth/refresh": {
        body: { access_token: "renewed", token_type: "bearer", expires_in: 900 },
      },
      ...signedInRoutes,
    });
    renderApp("/");
    expect(await screen.findByText("Ada Lovelace")).toBeInTheDocument();
    expect(tokenStorage.get()).toBe("renewed");
    expect(calls.filter((c) => c.url.pathname === "/api/v1/auth/refresh")).toHaveLength(1);
  });

  it("drops an invalid stored token and goes to /login", async () => {
    tokenStorage.set("revoked", 3600);
    const refused = { status: 401, body: errorBody("authentication_failed", "x") };
    mockFetch({ "GET /auth/me": refused, "POST /auth/refresh": refused });
    const { router } = renderApp("/");
    await screen.findByRole("heading", { name: "Sign in to AgentWatch" });
    expect(router.state.location.pathname).toBe("/login");
    expect(tokenStorage.get()).toBeNull();
  });

  it("keeps the session and offers retry when /auth/me fails for another reason", async () => {
    tokenStorage.set("good", 3600);
    let fail = true;
    mockFetch({
      "GET /auth/me": () =>
        fail ? { status: 503, body: errorBody("http_error", "down") } : { body: testUser },
      "GET /projects": { body: page([]) },
    });
    renderApp("/");
    expect(await screen.findByText("Couldn't load your account")).toBeInTheDocument();
    expect(tokenStorage.get()).toBe("good");
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Ada Lovelace")).toBeInTheDocument();
  });

  it("signs out: clears the token and returns to /login", async () => {
    tokenStorage.set("good", 3600);
    const { calls } = mockFetch({ ...signedInRoutes, "POST /auth/logout": { status: 204 } });
    const { router } = renderApp("/");
    await userEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    await screen.findByRole("heading", { name: "Sign in to AgentWatch" });
    expect(tokenStorage.get()).toBeNull();
    expect(tokenStorage.hasSession()).toBe(false);
    expect(router.state.location.pathname).toBe("/login");
    expect(calls.some((c) => c.url.pathname === "/api/v1/auth/logout")).toBe(true);
  });
});

describe("LoginPage", () => {
  it("logs in, stores the token and returns to the original page", async () => {
    const { calls } = mockFetch({
      "POST /auth/login": {
        body: { access_token: "new-token", token_type: "bearer", expires_in: 3600 },
      },
      ...signedInRoutes,
    });
    const { router } = renderApp("/traces");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Email"), " ada@example.com ");
    await user.type(screen.getByLabelText("Password"), "correct horse");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    await waitFor(() => expect(router.state.location.pathname).toBe("/traces"));
    expect(tokenStorage.get()).toBe("new-token");
    const loginCall = calls.find((c) => c.url.pathname === "/api/v1/auth/login")!;
    expect(loginCall.body).toEqual({ email: "ada@example.com", password: "correct horse" });
    expect(loginCall.headers.Authorization).toBeUndefined();
  });

  it("ignores an off-site redirect target", async () => {
    mockFetch({
      "POST /auth/login": { body: { access_token: "t", token_type: "bearer", expires_in: 3600 } },
      ...signedInRoutes,
    });
    const { router } = renderApp("/login", { state: { from: "//evil.example/phish" } });
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Email"), "ada@example.com");
    await user.type(screen.getByLabelText("Password"), "pw");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
  });

  it("shows a friendly message on wrong credentials", async () => {
    mockFetch({
      "POST /auth/login": {
        status: 401,
        body: errorBody("authentication_failed", "Incorrect email or password"),
      },
    });
    renderApp("/login");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Email"), "ada@example.com");
    await user.type(screen.getByLabelText("Password"), "wrong");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Incorrect email or password.");
    expect(tokenStorage.get()).toBeNull();
    expect(screen.getByRole("button", { name: "Sign in" })).toBeEnabled();
  });

  it("shows a connection message when the API is unreachable", async () => {
    const { fn } = mockFetch({});
    fn.mockRejectedValue(new TypeError("Failed to fetch"));
    renderApp("/login");
    const user = userEvent.setup();
    await user.type(await screen.findByLabelText("Email"), "ada@example.com");
    await user.type(screen.getByLabelText("Password"), "pw");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Can't reach the AgentWatch server/);
  });
});

describe("RegisterPage", () => {
  async function fill(values: {
    email?: string;
    password?: string;
    confirm?: string;
    name?: string;
  }) {
    const user = userEvent.setup();
    if (values.name)
      await user.type(await screen.findByLabelText("Full name (optional)"), values.name);
    if (values.email) await user.type(await screen.findByLabelText("Email"), values.email);
    if (values.password) await user.type(screen.getByLabelText("Password"), values.password);
    if (values.confirm) await user.type(screen.getByLabelText("Confirm password"), values.confirm);
    await user.click(screen.getByRole("button", { name: "Create account" }));
  }

  it("validates client-side before calling the API", async () => {
    const { fn } = mockFetch({});
    renderApp("/register");
    await fill({ email: "nope", password: "short", confirm: "different" });
    expect(screen.getByText("Enter a valid email address.")).toBeInTheDocument();
    expect(screen.getByText("Use at least 8 characters.")).toBeInTheDocument();
    expect(screen.getByText("Passwords don't match.")).toBeInTheDocument();
    expect(screen.getByLabelText("Email")).toHaveAttribute("aria-invalid", "true");
    expect(fn).not.toHaveBeenCalled();
  });

  it("registers, signs in and lands in the app", async () => {
    const { calls } = mockFetch({
      "POST /auth/register": { status: 201, body: testUser },
      "POST /auth/login": {
        body: { access_token: "fresh", token_type: "bearer", expires_in: 3600 },
      },
      ...signedInRoutes,
    });
    const { router } = renderApp("/register");
    await fill({
      name: "Ada Lovelace",
      email: "ada@example.com",
      password: "longenough",
      confirm: "longenough",
    });
    await waitFor(() => expect(router.state.location.pathname).toBe("/"));
    expect(await screen.findByText("Ada Lovelace")).toBeInTheDocument();
    expect(calls.find((c) => c.url.pathname === "/api/v1/auth/register")!.body).toEqual({
      email: "ada@example.com",
      password: "longenough",
      full_name: "Ada Lovelace",
    });
    expect(tokenStorage.get()).toBe("fresh");
  });

  it("shows a field error for a duplicate email", async () => {
    mockFetch({
      "POST /auth/register": {
        status: 409,
        body: errorBody("conflict", "A user with this email already exists"),
      },
    });
    renderApp("/register");
    await fill({ email: "ada@example.com", password: "longenough", confirm: "longenough" });
    expect(
      await screen.findByText("An account with this email already exists."),
    ).toBeInTheDocument();
  });

  it("maps backend 422 validation errors to fields", async () => {
    mockFetch({
      "POST /auth/register": {
        status: 422,
        body: errorBody("validation_error", "Request validation failed", [
          { field: "email", message: "value is not a valid email address", type: "value_error" },
        ]),
      },
    });
    renderApp("/register");
    await fill({ email: "ada@localhost.x", password: "longenough", confirm: "longenough" });
    expect(await screen.findByText("value is not a valid email address")).toBeInTheDocument();
  });
});
