import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { tokenStorage } from "@/lib/tokenStorage";
import { errorBody, mockFetch } from "@/test/fetchMock";
import { makeProject, page, testUser } from "@/test/fixtures";
import { renderApp } from "@/test/render";
import { emptySummary, makeSpan, makeTrace, makeTraceDetail } from "@/test/telemetryFixtures";

const project = makeProject();
const P = `/projects/${project.id}`;
const A = `${P}/analytics`;

function signIn(routes: Parameters<typeof mockFetch>[0] = {}, projects = [project]) {
  tokenStorage.set("good", 3600);
  return mockFetch({
    "GET /auth/me": { body: testUser },
    "GET /projects": { body: page(projects) },
    ...routes,
  });
}

const kpi = (label: string) => screen.getByText(label, { selector: "dt" }).parentElement!;

describe("Overview", () => {
  it("shows unknown metrics as unknown and charts as empty", async () => {
    signIn({
      [`GET ${A}/summary`]: { body: emptySummary },
      [`GET ${A}/timeseries`]: {
        body: { points: [{ bucket_start: "2026-12-07T00:00:00Z", value: null }] },
      },
    });
    renderApp("/");
    await waitFor(() => expect(kpi("Estimated cost")).toHaveTextContent("unknown"));
    expect(kpi("Tokens")).toHaveTextContent("—");
    expect(kpi("Success rate")).toHaveTextContent("—");
    expect(kpi("Traces")).toHaveTextContent("0");
    expect(await screen.findAllByText("No data yet")).toHaveLength(6);
  });

  it("shows the server error with a retry", async () => {
    signIn({
      [`GET ${A}/summary`]: { status: 404, body: errorBody("not_found", "Project not found") },
      [`GET ${A}/timeseries`]: { status: 404, body: errorBody("not_found", "Project not found") },
    });
    renderApp("/");
    expect(await screen.findAllByText("Project not found")).not.toHaveLength(0);
    expect(screen.getAllByRole("button", { name: "Try again" })).not.toHaveLength(0);
  });
});

describe("Traces", () => {
  it("sends filters to the API and pages by cursor", async () => {
    const { calls } = signIn({
      [`GET ${P}/traces`]: ({ url }) => {
        const second = url.searchParams.get("cursor") === "c2";
        return {
          body: {
            items: [makeTrace({ name: second ? "second page" : "first page" })],
            next_cursor: second ? null : "c2",
            limit: 50,
            total: 51,
          },
        };
      },
    });
    const user = userEvent.setup();
    const { router } = renderApp("/traces?status=error");
    await screen.findByRole("link", { name: "first page" });
    const first = calls.find((c) => c.url.pathname.endsWith("/traces"))!;
    expect(first.url.searchParams.get("status")).toBe("error");
    expect(first.url.searchParams.get("from")).toBeTruthy();
    expect(first.url.searchParams.has("cursor")).toBe(false);

    await user.click(screen.getByRole("button", { name: "Next" }));
    await screen.findByRole("link", { name: "second page" });
    await user.click(screen.getByRole("button", { name: "Previous" }));
    await screen.findByRole("link", { name: "first page" });

    await user.type(screen.getByLabelText("Name contains"), "bot");
    await user.click(screen.getByRole("button", { name: "Apply" }));
    await waitFor(() => expect(router.state.location.search).toContain("name=bot"));
    await waitFor(() =>
      expect(calls.some((c) => c.url.searchParams.get("name") === "bot")).toBe(true),
    );
  });
});

describe("Trace detail", () => {
  const spans = [
    makeSpan({ id: "root", name: "agent run" }),
    makeSpan({
      id: "llm",
      name: "chat call",
      kind: "llm",
      depth: 1,
      status: "error",
      model: "m1",
      cost_status: "no_pricing",
      output: "<img src=x onerror=alert(1)>",
      error: {
        error_type: "TimeoutError",
        message: "too slow",
        stack_trace: null,
        occurred_at: "2026-12-07T10:00:00Z",
      },
    }),
  ];

  it("shows the span tree and the selected span, treating text as text", async () => {
    signIn({ "GET /traces/trace-1": { body: makeTraceDetail(spans) } });
    const user = userEvent.setup();
    const { container } = renderApp("/traces/trace-1");
    const tree = await screen.findByRole("list", { name: "Spans" });
    await user.click(within(tree).getByRole("button", { name: /chat call/ }));
    expect(screen.getByRole("heading", { name: "Span: chat call" })).toBeInTheDocument();
    expect(screen.getByText("TimeoutError")).toBeInTheDocument();
    expect(screen.getByText("Unknown price")).toBeInTheDocument();
    expect(screen.getByText("<img src=x onerror=alert(1)>")).toBeInTheDocument();
    expect(container.querySelector('img[src="x"]')).toBeNull();

    await user.click(screen.getByRole("button", { name: "Toggle children of agent run" }));
    expect(within(tree).queryByRole("button", { name: /chat call/ })).not.toBeInTheDocument();
  });

  it("leaves the trace when the project is switched", async () => {
    const other = makeProject({ id: "other", name: "Other" });
    signIn({ "GET /traces/trace-1": { body: makeTraceDetail(spans) } }, [project, other]);
    const { router } = renderApp(`/traces/trace-1?project=${project.id}`);
    await screen.findByRole("list", { name: "Spans" });
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Project" }), "other");
    await waitFor(() => expect(router.state.location.pathname).toBe("/traces"));
  });
});

describe("Models & Cost", () => {
  it("flags unpriced models and filters series by model", async () => {
    const row = {
      key: "gpt-4.1",
      provider: "openai",
      kind: null,
      count: 2,
      error_count: 0,
      error_rate: 0,
      avg_ms: 1,
      p50_ms: 1,
      p95_ms: 1,
      max_ms: 1,
      input_tokens: 10,
      output_tokens: 5,
      total_tokens: 15,
      estimated_cost_usd: null,
      reported_cost_usd: null,
      no_pricing_spans: 2,
      no_usage_spans: 0,
    };
    const { calls } = signIn({
      [`GET ${A}/breakdown`]: { body: { by: "model", items: [row] } },
      [`GET ${A}/timeseries`]: { body: { points: [] } },
    });
    renderApp("/models");
    expect(await screen.findByText("Unknown price")).toBeInTheDocument();
    expect(screen.getByRole("cell", { name: "unknown" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Add model prices" })).toBeInTheDocument();
    await waitFor(() =>
      expect(calls.filter((c) => c.url.searchParams.get("model") === "gpt-4.1")).toHaveLength(2),
    );
  });
});

describe("Errors", () => {
  it("drills down from an occurrence to the failing span", async () => {
    signIn({
      [`GET ${P}/errors/abc`]: {
        body: page([
          {
            id: "e1",
            trace_id: "trace-1",
            span_id: "llm",
            span_name: "chat call",
            span_kind: "llm",
            error_type: "TimeoutError",
            message: "too slow",
            stack_trace: null,
            occurred_at: "2026-12-07T10:00:00Z",
          },
        ]),
      },
    });
    renderApp("/errors/abc");
    const link = await screen.findByRole("link", { name: "View trace" });
    expect(link.getAttribute("href")).toContain("/traces/trace-1?");
    expect(link.getAttribute("href")).toContain("span=llm");
  });
});

describe("Quality", () => {
  it("says nothing was evaluated instead of showing scores", async () => {
    signIn({
      [`GET ${A}/quality`]: {
        body: {
          window: { start: "2026-12-06T00:00:00Z", end: "2026-12-07T00:00:00Z" },
          interval: "hour",
          overall: [{ dimension: "clarity", avg_score: null, count: 0 }],
          timeseries: [],
          by_model: [],
        },
      },
    });
    renderApp("/quality");
    expect(await screen.findByText(/Nothing has been evaluated/)).toBeInTheDocument();
  });
});

describe("Settings", () => {
  const key = {
    id: "k1",
    project_id: project.id,
    name: "ci",
    key_prefix: "aw_abc",
    created_at: "2026-12-07T10:00:00Z",
    last_used_at: null,
    revoked_at: null,
  };
  const routes = {
    [`GET ${P}/api-keys`]: { body: page([key]) },
    [`GET ${P}/pricing`]: { body: page([]) },
    [`GET ${P}/members`]: { body: [] },
  };

  it("offers a viewer no way to change the project", async () => {
    const { calls } = signIn(routes, [makeProject({ role: "viewer" })]);
    renderApp("/settings");
    await screen.findByText("No prices configured");
    expect(screen.getByRole("button", { name: "Leave project" })).toBeInTheDocument();
    for (const name of ["Create key", "Add viewer", "Add price", "Save", "Save retention"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
    }
    expect(calls.some((c) => c.url.pathname.endsWith("/api-keys"))).toBe(false);
  });

  it("asks for confirmation before retention deletes data", async () => {
    const { calls } = signIn({ ...routes, [`PATCH ${P}`]: { body: project } });
    const user = userEvent.setup();
    renderApp("/settings");
    await user.type(await screen.findByLabelText("Keep telemetry for (days)"), "30");
    const save = screen.getByRole("button", { name: "Save retention" });
    expect(save).toBeDisabled();
    await user.click(screen.getByRole("checkbox", { name: /Permanently delete/ }));
    await user.click(save);
    await waitFor(() => expect(calls.some((c) => c.method === "PATCH")).toBe(true));
    expect(calls.find((c) => c.method === "PATCH")!.body).toEqual({ retention_days: 30 });
  });

  it("adds a viewer by email", async () => {
    const { calls } = signIn({ ...routes, [`POST ${P}/members`]: { status: 201, body: {} } });
    const user = userEvent.setup();
    renderApp("/settings");
    await user.type(await screen.findByLabelText("Account email"), "bob@example.com");
    await user.click(screen.getByRole("button", { name: "Add viewer" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ email: "bob@example.com" });
  });

  it("shows a new API key once and forgets it", async () => {
    const secret = "test-only-not-a-real-key";
    const { calls } = signIn({
      ...routes,
      [`POST ${P}/api-keys`]: { status: 201, body: { ...key, id: "k2", key: secret } },
    });
    const user = userEvent.setup();
    const { queryClient } = renderApp("/settings");
    await user.type(await screen.findByLabelText("Key name"), "prod");
    await user.click(screen.getByRole("button", { name: "Create key" }));
    const region = await screen.findByRole("region", { name: "New API key" });
    expect(region).toHaveTextContent(secret);
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({ name: "prod" });

    await user.click(within(region).getByRole("button", { name: "Done" }));
    expect(screen.queryByText(secret)).not.toBeInTheDocument();
    await waitFor(() =>
      expect(JSON.stringify(queryClient.getMutationCache().getAll())).not.toContain(secret),
    );
  });

  it("asks for confirmation before revoking a key", async () => {
    const { calls } = signIn({
      ...routes,
      [`POST ${P}/api-keys/k1/revoke`]: { body: { ...key, revoked_at: key.created_at } },
    });
    const user = userEvent.setup();
    renderApp("/settings");
    await user.click(await screen.findByRole("button", { name: "Revoke" }));
    expect(calls.some((c) => c.method === "POST")).toBe(false);
    await user.click(screen.getByRole("button", { name: "Confirm revoke" }));
    await waitFor(() => expect(calls.some((c) => c.url.pathname.endsWith("/revoke"))).toBe(true));
  });

  it("sends prices as exact strings and omits blank fields", async () => {
    const { calls } = signIn({ ...routes, [`POST ${P}/pricing`]: { status: 201, body: {} } });
    const user = userEvent.setup();
    renderApp("/settings");
    await user.type(await screen.findByLabelText("Provider"), "openai");
    await user.type(screen.getByLabelText("Model name"), "m1");
    await user.type(screen.getByLabelText("Input price (USD per 1M)"), "0.07500001");
    await user.type(screen.getByLabelText("Output price (USD per 1M)"), "2");
    await user.click(screen.getByRole("button", { name: "Add price" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST")).toBe(true));
    expect(calls.find((c) => c.method === "POST")!.body).toEqual({
      provider: "openai",
      model: "m1",
      match_prefix: false,
      input_price_per_mtok: "0.07500001",
      output_price_per_mtok: "2",
    });
  });

  it("only deletes a project once its name is typed, and works with no projects", async () => {
    const { calls } = signIn({ ...routes, [`DELETE ${P}`]: { status: 204 } });
    const user = userEvent.setup();
    renderApp("/settings");
    const button = await screen.findByRole("button", { name: "Delete project", hidden: true });
    expect(button).toBeDisabled();
    await user.click(screen.getByText("Delete this project"));
    await user.type(screen.getByLabelText("Type the project name to confirm"), project.name);
    await user.click(button);
    await waitFor(() => expect(calls.some((c) => c.method === "DELETE")).toBe(true));
  });

  it("offers project creation when there are no projects", async () => {
    signIn({}, []);
    renderApp("/settings");
    expect(await screen.findByRole("form", { name: "Create project" })).toBeInTheDocument();
    expect(await screen.findByText("No projects yet", { selector: "p" })).toBeInTheDocument();
  });
});
