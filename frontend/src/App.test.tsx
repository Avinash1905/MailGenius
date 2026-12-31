import React from "react";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { App } from "./App";
import type { DraftResponse } from "./types";

describe("MailGenius App", () => {
  it("renders inbox items and selects a thread with phishing alert", () => {
    render(<App />);

    expect(screen.getByRole("heading", { name: "MailGenius" })).toBeTruthy();
    expect(screen.getAllByText("Invoice #4821 due Friday").length).toBeGreaterThanOrEqual(1);

    fireEvent.click(screen.getByRole("button", { name: /Verify your password immediately/i }));
    expect(screen.getByRole("alert").textContent).toMatch(/phishing risk/i);
  });

  it("filters inbox messages through the search bar", () => {
    render(<App />);

    const input = screen.getByRole("searchbox");
    fireEvent.change(input, { target: { value: "invoice" } });
    fireEvent.submit(screen.getByRole("search"));

    expect(screen.getAllByText("Invoice #4821 due Friday").length).toBeGreaterThanOrEqual(1);
    expect(screen.queryByRole("button", { name: /Verify your password/i })).toBeNull();
  });

  it("generates an AI draft and displays DLP warnings", async () => {
    const mockDraft: DraftResponse = {
      draft_id: "drf-test",
      thread_id: "thr-1",
      subject: "Re: Invoice #4821 due Friday",
      body: "Hello,\n\nConfirmed payment.\n\nBest,\nMailGenius",
      tone: "concise",
      dlp_warnings: ["possible_ssn"],
      created_at: "2026-12-30T12:00:00Z",
    };
    const generator = vi.fn().mockResolvedValue(mockDraft);

    render(<App onGenerateDraft={generator} />);

    fireEvent.change(screen.getByLabelText(/Tone/i), { target: { value: "concise" } });
    fireEvent.change(screen.getByLabelText(/Reply guidance/i), {
      target: { value: "Confirm invoice payment." },
    });
    fireEvent.click(screen.getByRole("button", { name: "Generate Draft" }));

    await waitFor(() => {
      expect(screen.getByTestId("draft-preview")).toBeTruthy();
    });
    expect(generator).toHaveBeenCalledTimes(1);
    expect(screen.getByText(/possible_ssn/i)).toBeTruthy();
  });

  it("adds and deletes triage rules and completes follow-ups", () => {
    render(<App />);

    fireEvent.change(screen.getByLabelText("Rule name"), { target: { value: "VIP sender" } });
    fireEvent.change(screen.getByLabelText("Match keyword"), { target: { value: "ceo" } });
    fireEvent.click(screen.getByRole("button", { name: "Add Rule" }));
    expect(screen.getByText("VIP sender")).toBeTruthy();

    fireEvent.click(screen.getByRole("button", { name: "Delete VIP sender" }));
    expect(screen.queryByText("VIP sender")).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Mark Done" }));
    expect(screen.getByText(/\(done\)/i)).toBeTruthy();
  });
});
