import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import LoginPage from "../pages/Login";
import { AuthProvider } from "../context/Auth";
import { api } from "../services/api";

const wrap = () => render(
  <QueryClientProvider client={new QueryClient()}><MemoryRouter><AuthProvider><LoginPage /></AuthProvider></MemoryRouter></QueryClientProvider>);

describe("LoginPage", () => {
  it("shows the server's message on bad credentials", async () => {
    vi.spyOn(api, "post").mockRejectedValueOnce({ response: { status: 401, data: { error: { message: "Invalid email or password" } } } });
    wrap();
    await userEvent.type(screen.getByLabelText("Email"), "a@b.co");
    await userEvent.type(screen.getByLabelText("Password"), "wrongpassword");
    await userEvent.click(screen.getByRole("button", { name: /sign in/i }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Invalid email or password"));
  });
});
