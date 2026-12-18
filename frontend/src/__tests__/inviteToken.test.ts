import { describe, expect, it } from "vitest";
import { extractInviteToken } from "../pages/Register";

describe("extractInviteToken", () => {
  it("returns a bare token unchanged", () => expect(extractInviteToken("abc_DEF-123")).toBe("abc_DEF-123"));
  it("extracts the token from a pasted invitation link", () =>
    expect(extractInviteToken("http://13.210.190.46/register?invite=sDwUQQzUwA97wl1oQ_x-Y")).toBe("sDwUQQzUwA97wl1oQ_x-Y"));
  it("trims whitespace and ignores trailing params", () =>
    expect(extractInviteToken("  http://h/register?invite=TOK&x=1 \n")).toBe("TOK"));
});
