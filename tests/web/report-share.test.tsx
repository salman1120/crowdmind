import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { ReportShare } from "../../src/web/components/report-share";

it("places the token in the link fragment and revokes through the owner endpoint", async () => {
  const fetcher = vi.spyOn(globalThis, "fetch")
    .mockResolvedValueOnce(new Response(JSON.stringify({ token: "signed" }), { status: 201 }))
    .mockResolvedValueOnce(new Response(null, { status: 204 }));
  try {
    render(<ReportShare api="https://api.example" runId="run-id" accessToken="owner" />);
    fireEvent.click(screen.getByRole("button", { name: "Create link" }));
    expect(await screen.findByDisplayValue(/\/share#signed$/)).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Revoke link" }));
    await waitFor(() => expect(screen.queryByDisplayValue(/\/share#signed$/)).toBeNull());
    expect(fetcher).toHaveBeenLastCalledWith("https://api.example/runs/run-id/share",
      expect.objectContaining({method: "DELETE", headers: { Authorization: "Bearer owner" }}));
  } finally {
    fetcher.mockRestore();
  }
});
