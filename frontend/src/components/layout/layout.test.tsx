import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { tokenStorage } from "@/lib/tokenStorage";
import { errorBody, mockFetch } from "@/test/fetchMock";
import { makeProject, page, testUser } from "@/test/fixtures";
import { renderApp } from "@/test/render";

const alpha = makeProject({ id: "aaaaaaaa-0000-0000-0000-000000000001", name: "Alpha" });
const beta = makeProject({
  id: "bbbbbbbb-0000-0000-0000-000000000002",
  name: "Beta",
  is_demo: true,
});

function signIn(projects = [alpha, beta]) {
  tokenStorage.set("good", 3600);
  return mockFetch({
    "GET /auth/me": { body: testUser },
    "GET /projects": { body: page(projects) },
  });
}

describe("AppLayout", () => {
  it("selects the first project and writes it to the URL", async () => {
    signIn();
    const { router } = renderApp("/");
    const select = await screen.findByRole("combobox", { name: "Project" });
    expect(select).toHaveValue(alpha.id);
    expect(within(select).getByRole("option", { name: "Beta (demo)" })).toBeInTheDocument();
    await waitFor(() => expect(router.state.location.search).toContain(`project=${alpha.id}`));
  });

  it("honours ?project= and switching updates the URL", async () => {
    signIn();
    const { router } = renderApp(`/?project=${beta.id}`);
    const select = await screen.findByRole("combobox", { name: "Project" });
    expect(select).toHaveValue(beta.id);
    await userEvent.selectOptions(select, alpha.id);
    await waitFor(() => expect(router.state.location.search).toContain(`project=${alpha.id}`));
  });

  it("time range picker writes ?range= and nav links keep global params", async () => {
    signIn();
    const { router } = renderApp(`/?project=${alpha.id}`);
    const range = await screen.findByRole("combobox", { name: "Time range" });
    expect(range).toHaveValue("24h");
    await userEvent.selectOptions(range, "7d");
    await waitFor(() => expect(router.state.location.search).toContain("range=7d"));

    await userEvent.click(screen.getAllByRole("link", { name: "Traces" })[0]!);
    await waitFor(() => expect(router.state.location.pathname).toBe("/traces"));
    expect(router.state.location.search).toContain("range=7d");
    expect(router.state.location.search).toContain(`project=${alpha.id}`);
    expect(await screen.findByRole("heading", { name: "Traces" })).toBeInTheDocument();
  });

  it("shows an empty state (no fake data) when the user has no projects", async () => {
    signIn([]);
    renderApp("/");
    expect(await screen.findByText("No projects yet", { selector: "p" })).toBeInTheDocument();
  });

  it("shows a retry when projects fail to load", async () => {
    tokenStorage.set("good", 3600);
    mockFetch({
      "GET /auth/me": { body: testUser },
      "GET /projects": { status: 500, body: errorBody("internal_error", "Internal server error") },
    });
    renderApp("/");
    expect(
      await screen.findByRole("button", { name: /Couldn't load projects/ }),
    ).toBeInTheDocument();
  });

  it("renders a 404 page for unknown routes", async () => {
    signIn();
    renderApp("/nope");
    expect(await screen.findByRole("heading", { name: "Page not found" })).toBeInTheDocument();
  });
});
