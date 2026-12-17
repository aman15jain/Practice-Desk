import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Badge, Empty, StatusBadge, statusTone } from "../components/ui";
import { fmtBytes } from "../utils/cn";

describe("ui", () => {
  it("maps job status to tone", () => {
    expect(statusTone("READY")).toBe("green"); expect(statusTone("FAILED")).toBe("red");
    expect(statusTone("PROCESSING")).toBe("blue"); expect(statusTone("QUEUED")).toBe("amber");
  });
  it("renders status and empty states", () => {
    render(<><StatusBadge status="FAILED" /><Empty>nothing here</Empty><Badge>x</Badge></>);
    expect(screen.getByText("FAILED")).toBeInTheDocument(); expect(screen.getByText("nothing here")).toBeInTheDocument();
  });
  it("formats sizes", () => { expect(fmtBytes(512)).toBe("512 B"); expect(fmtBytes(2048)).toBe("2.0 KB"); });
});
