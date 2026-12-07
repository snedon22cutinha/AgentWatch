import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "@/api/errors";

import { ChartCard } from "./ChartCard";
import { DataTable, type Column } from "./DataTable";
import { ErrorState } from "./ErrorState";
import { KpiCard } from "./KpiCard";
import { QueryBoundary } from "./QueryBoundary";
import { StatusBadge } from "./StatusBadge";
import { TimeSeriesChart } from "./TimeSeriesChart";

interface Row {
  id: string;
  name: string;
}
const columns: Column<Row>[] = [{ key: "name", header: "Name", cell: (r) => r.name }];

describe("DataTable + Pagination", () => {
  it("renders rows and paginates by offset", async () => {
    const onOffsetChange = vi.fn();
    render(
      <DataTable
        columns={columns}
        rows={[{ id: "1", name: "first" }]}
        rowKey={(r) => r.id}
        pagination={{ total: 120, limit: 50, offset: 50, onOffsetChange }}
      />,
    );
    expect(screen.getByRole("cell", { name: "first" })).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Pagination" })).toHaveTextContent(
      "Showing 51–100 of 120",
    );
    await userEvent.click(screen.getByRole("button", { name: "Next" }));
    await userEvent.click(screen.getByRole("button", { name: "Previous" }));
    expect(onOffsetChange.mock.calls).toEqual([[100], [0]]);
  });

  it("disables buttons at the edges", () => {
    render(
      <DataTable
        columns={columns}
        rows={[{ id: "1", name: "a" }]}
        rowKey={(r) => r.id}
        pagination={{ total: 1, limit: 50, offset: 0, onOffsetChange: vi.fn() }}
      />,
    );
    expect(screen.getByRole("button", { name: "Previous" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Next" })).toBeDisabled();
  });

  it("shows the empty state and no pagination with no rows", () => {
    render(
      <DataTable
        columns={columns}
        rows={[]}
        rowKey={(r) => r.id}
        pagination={{ total: 0, limit: 50, offset: 0, onOffsetChange: vi.fn() }}
      />,
    );
    expect(screen.getByText("No data yet")).toBeInTheDocument();
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });

  it("supports row clicks", async () => {
    const onRowClick = vi.fn();
    render(
      <DataTable
        columns={columns}
        rows={[{ id: "1", name: "a" }]}
        rowKey={(r) => r.id}
        onRowClick={onRowClick}
      />,
    );
    await userEvent.click(screen.getByRole("cell", { name: "a" }));
    expect(onRowClick).toHaveBeenCalledWith({ id: "1", name: "a" });
  });
});

describe("KpiCard", () => {
  it("shows unknown values as a dash, not zero", () => {
    render(<KpiCard label="Cost" value={null} />);
    expect(screen.getByText("—")).toBeInTheDocument();
  });
  it("shows a spinner while loading", () => {
    render(<KpiCard label="Cost" value="$1.00" loading />);
    expect(screen.getByRole("status", { name: "Loading Cost" })).toBeInTheDocument();
    expect(screen.queryByText("$1.00")).not.toBeInTheDocument();
  });
});

describe("StatusBadge", () => {
  it.each([
    ["success", "Success"],
    ["error", "Error"],
    ["no_pricing", "Unknown price"],
    ["something_new", "something_new"],
  ])("labels %s as %s", (status, label) => {
    render(<StatusBadge status={status} />);
    expect(screen.getByText(label)).toBeInTheDocument();
  });
});

describe("ErrorState", () => {
  it("shows the message, request id and retry", async () => {
    const onRetry = vi.fn();
    render(
      <ErrorState
        error={
          new ApiError({
            status: 404,
            code: "not_found",
            message: "Trace not found",
            requestId: "r-9",
          })
        }
        onRetry={onRetry}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Trace not found");
    expect(screen.getByText("Request ID: r-9")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });
});

describe("QueryBoundary", () => {
  const base = { refetch: vi.fn(), data: undefined, error: null, isPending: false, isError: false };

  it("renders loading, error, empty and data states", () => {
    const child = (d: number[]) => <p>count {d.length}</p>;
    const { rerender } = render(
      <QueryBoundary query={{ ...base, isPending: true }}>{child}</QueryBoundary>,
    );
    expect(screen.getByRole("status")).toBeInTheDocument();

    rerender(
      <QueryBoundary query={{ ...base, isError: true, error: new Error("x") }}>
        {child}
      </QueryBoundary>,
    );
    expect(screen.getByRole("alert")).toBeInTheDocument();

    rerender(
      <QueryBoundary query={{ ...base, data: [] }} isEmpty={(d) => d.length === 0}>
        {child}
      </QueryBoundary>,
    );
    expect(screen.getByText("No data yet")).toBeInTheDocument();

    rerender(
      <QueryBoundary query={{ ...base, data: [1, 2] }} isEmpty={(d) => d.length === 0}>
        {child}
      </QueryBoundary>,
    );
    expect(screen.getByText("count 2")).toBeInTheDocument();
  });
});

describe("ChartCard", () => {
  it("shows empty state instead of a chart when there is no data", () => {
    render(
      <ChartCard title="Traces" isLoading={false} isEmpty>
        <p>chart</p>
      </ChartCard>,
    );
    expect(screen.getByText("No data yet")).toBeInTheDocument();
    expect(screen.queryByText("chart")).not.toBeInTheDocument();
  });

  it("renders the chart when data is present", () => {
    const { container } = render(
      <ChartCard title="Traces" isLoading={false} isEmpty={false}>
        <TimeSeriesChart
          data={[
            { t: "2026-12-07T00:00:00Z", value: 3 },
            { t: "2026-12-07T01:00:00Z", value: null },
          ]}
        />
      </ChartCard>,
    );
    expect(screen.getByRole("heading", { name: "Traces" })).toBeInTheDocument();
    expect(container.querySelector(".recharts-responsive-container")).not.toBeNull();
  });

  it("shows errors with retry", () => {
    render(
      <ChartCard
        title="Traces"
        isLoading={false}
        isEmpty={false}
        error={new Error("x")}
        onRetry={vi.fn()}
      >
        <p>chart</p>
      </ChartCard>,
    );
    expect(screen.getByText("Couldn't load chart")).toBeInTheDocument();
  });
});
