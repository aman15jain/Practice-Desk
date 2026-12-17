import { describe, expect, it, vi, beforeEach } from "vitest";
import { api, errMsg, setUnauthorizedHandler, tokenStore } from "../services/api";

const fail = (status: number, data: unknown, url = "/api/x") => {
  api.defaults.adapter = async (cfg) => Promise.reject({ isAxiosError: true, config: { ...cfg, url }, response: { status, data, config: cfg, headers: {}, statusText: "" }, message: "boom" });
};

describe("api client", () => {
  beforeEach(() => { localStorage.clear(); });

  it("attaches the bearer token", async () => {
    tokenStore.set("abc");
    let seen = "";
    api.defaults.adapter = async (cfg) => { seen = String(cfg.headers.Authorization); return { data: {}, status: 200, statusText: "", headers: {}, config: cfg }; };
    await api.get("/api/ping");
    expect(seen).toBe("Bearer abc");
  });

  it("clears the token and notifies on 401", async () => {
    tokenStore.set("abc"); const h = vi.fn(); setUnauthorizedHandler(h);
    fail(401, { error: { message: "expired" } });
    await expect(api.get("/api/me")).rejects.toBeTruthy();
    expect(tokenStore.get()).toBeNull(); expect(h).toHaveBeenCalledOnce();
  });

  it("does not treat a failed login as a session expiry", async () => {
    const h = vi.fn(); setUnauthorizedHandler(h);
    fail(401, { error: { message: "Invalid credentials" } }, "/api/auth/login");
    await expect(api.post("/api/auth/login", {})).rejects.toBeTruthy();
    expect(h).not.toHaveBeenCalled();
  });

  it("extracts API error envelopes", () => {
    expect(errMsg({ response: { data: { error: { message: "Nope" } } } })).toBe("Nope");
    expect(errMsg({ response: { data: { detail: [{ msg: "bad email" }] } } })).toBe("bad email");
  });
});
