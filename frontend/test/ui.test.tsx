import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import axe from "axe-core";
import Login from "@/components/Login";
import Workbench from "@/components/Workbench";
import { isChatAnswer } from "@/lib/contracts";
import { DEMO_USERS } from "@/lib/demo-users";

const me = { username: "adv.rao", display_name: "Corporate Counsel", role: "corporate_counsel", collections: ["general", "contracts"], matters: ["MTR-017"] };

afterEach(() => vi.unstubAllGlobals());

describe("login", () => {
  it("renders the eight exact demo accounts as one-click cards", () => {
    render(<Login onLogin={vi.fn()} />);
    expect(screen.getAllByRole("button")).toHaveLength(8);
    for (const user of DEMO_USERS) expect(screen.getByRole("button", { name: (name) => name.startsWith(user.displayName) })).toBeVisible();
    expect(document.body.textContent).not.toContain("demo@123");
  });

  it("sends username only and never uses browser credential storage", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}", { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    render(<Login onLogin={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: /Corporate Counsel — Falcon/i }));
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ username: "adv.rao" });
    expect(fetchMock.mock.calls[0][1].body).not.toMatch(/password|token|role|matter|collection/i);
  });
});

describe("authenticated workbench", () => {
  it("renders authority badges exclusively from me and has no authority selectors", () => {
    render(<Workbench me={me} onLogout={vi.fn()} />);
    expect(screen.getByText("corporate counsel")).toBeVisible();
    expect(screen.getByText("contracts")).toBeVisible();
    expect(screen.getByText("MTR-017")).toBeVisible();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
    expect(screen.getByTestId("workbench-shell")).toHaveAttribute("data-responsive", "sidebar-stack");
  });

  it("renders neutral empty access context states", () => {
    render(<Workbench me={{ ...me, collections: [], matters: [] }} onLogout={vi.fn()} />);
    expect(screen.getByText("No accessible collections")).toBeVisible();
    expect(screen.getByText("No assigned matters")).toBeVisible();
  });

  it("sends question only and renders status, retrieval type, answer and source cards", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      answer: "Use seven years. [E1]", retrieval_type: "hybrid_rag", role: "corporate_counsel", access_status: "ok",
      sources: [{ citation_id: "E1", source_document: "Retention Policy.pdf", section_title: "Retention schedule", collection: "general" }]
    }), { status: 200, headers: { "content-type": "application/json" } })));
    render(<Workbench me={me} onLogout={vi.fn()} />);
    const input = screen.getByLabelText("Ask a legal question");
    await userEvent.type(input, "How long should records be kept?");
    fireEvent.submit(input.closest("form")!);
    await screen.findByText("Use seven years. [E1]");
    expect(screen.getByText("Document retrieval")).toBeVisible();
    expect(screen.getByText("Answer available")).toBeVisible();
    const source = screen.getByRole("article", { name: /Retention Policy/ });
    expect(within(source).getByText("E1")).toBeVisible();
    expect(within(source).getByText("Retention schedule")).toBeVisible();
    const body = JSON.parse((fetch as ReturnType<typeof vi.fn>).mock.calls[0][1].body);
    expect(body).toEqual({ question: "How long should records be kept?" });
  });

  it("maps only E2 to E2 card and preserves role and matter context", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      answer: "“Written notice is required.” [E2]", retrieval_type: "hybrid_rag", role: "corporate_counsel", access_status: "ok",
      sources: [{ citation_id: "E2", source_document: "Notice.pdf", section_title: "Notice", collection: "contracts" }]
    }), { status: 200 })));
    render(<Workbench me={me} onLogout={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: /Summarize the contract/i }));
    const source = await screen.findByRole("article", { name: /Notice.pdf/ });
    expect(within(source).getByText("E2")).toBeVisible();
    expect(within(source).queryByText("01")).not.toBeInTheDocument();
    expect(screen.getByText("MTR-017")).toBeVisible();
    expect(screen.getByText("corporate counsel")).toBeVisible();
  });

  it("rejects malformed or duplicate citation ids and extra source keys", () => {
    const base = { answer: "“Notice.” [E1]", retrieval_type: "hybrid_rag", role: "corporate_counsel", access_status: "ok" };
    const source = { citation_id: "E1", source_document: "Notice.pdf", section_title: "Notice", collection: "contracts" };
    expect(isChatAnswer({ ...base, sources: [source] })).toBe(true);
    expect(isChatAnswer({ ...base, sources: [{ ...source, citation_id: "E0" }] })).toBe(false);
    expect(isChatAnswer({ ...base, sources: [{ ...source, citation_id: "E2" }, { ...source, citation_id: "E2" }] })).toBe(false);
    expect(isChatAnswer({ ...base, sources: [{ ...source, extra: "untrusted" }] })).toBe(false);
    expect(isChatAnswer({ ...base, sources: [{ source_document: "Notice.pdf", section_title: "Notice", collection: "contracts" }] })).toBe(false);
    expect(isChatAnswer({ ...base, sources: [source], invented: true })).toBe(false);
  });

  it("renders untrusted answer text inert", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({ answer: '<img src=x onerror="alert(1)">', retrieval_type: "sql_rag", role: "corporate_counsel", access_status: "no_accessible_results", sources: [] }), { status: 200 })));
    render(<Workbench me={me} onLogout={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: /How many contracts/i }));
    expect(await screen.findByText('<img src=x onerror="alert(1)">')).toBeVisible();
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByText("No accessible results")).toBeVisible();
  });

  it("announces loading and presents generic errors without existence details", async () => {
    let resolve!: (r: Response) => void;
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>((r) => { resolve = r; })));
    render(<Workbench me={me} onLogout={vi.fn()} />);
    await userEvent.click(screen.getByRole("button", { name: /How many contracts/i }));
    expect(screen.getByRole("status")).toHaveTextContent("Researching");
    resolve(new Response(JSON.stringify({ error: "upstream secret" }), { status: 502 }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Unable to complete your request"));
    expect(document.body.textContent).not.toContain("upstream secret");
  });

  it("has no automatically detectable accessibility violations in login and workbench states", async () => {
    const axeOptions = { rules: { "color-contrast": { enabled: false } } };
    const loginView = render(<Login onLogin={vi.fn()} />);
    expect((await axe.run(loginView.container, axeOptions)).violations).toEqual([]);
    loginView.unmount();
    const workbenchView = render(<Workbench me={me} onLogout={vi.fn()} />);
    expect((await axe.run(workbenchView.container, axeOptions)).violations).toEqual([]);
  });
});
