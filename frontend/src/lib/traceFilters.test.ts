import { describe, expect, it } from "vitest";

import { parseTraceFilters, traceQuery, writeTraceFilters } from "./traceFilters";

const parse = (qs: string) => parseTraceFilters(new URLSearchParams(qs));

describe("trace filters", () => {
  it("ignores values the API would reject", () => {
    expect(parse("status=bogus&sort=drop&order=sideways&min_ms=-4")).toEqual(parse(""));
    expect(parse("min_ms=abc").minDurationMs).toBe("");
  });

  it("round-trips through the URL and keeps global params", () => {
    const filters = parse(
      "status=error&name=chat&model=m1&has_error=true&min_ms=5&sort=cost&order=asc",
    );
    const url = writeTraceFilters(new URLSearchParams("project=p&range=7d&name=old"), filters);
    expect(url.get("project")).toBe("p");
    expect(url.get("range")).toBe("7d");
    expect(parseTraceFilters(url)).toEqual(filters);
  });

  it("omits defaults from the URL and unset filters from the query", () => {
    expect(writeTraceFilters(new URLSearchParams(), parse("")).toString()).toBe("");
    const query = traceQuery(parse(""));
    expect(query.status).toBeUndefined();
    expect(query.has_error).toBeUndefined();
    expect(query.min_duration_ms).toBeUndefined();
    expect(traceQuery(parse("min_ms=0")).min_duration_ms).toBe(0);
  });
});
