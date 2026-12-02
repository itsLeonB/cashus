import { expect, test } from "bun:test";
import type { ExpenseConfirmationResponse } from "@/lib/api/types";
import { exportExpensePdf } from "./exportExpensePdf";

function expense(participantCount: number): ExpenseConfirmationResponse {
  const participants = Array.from({ length: participantCount }, (_, index) => ({
    profile: {
      id: `profile-${index + 1}`,
      name: `Guest ${index + 1}`,
      avatar: "",
      isUser: index === 0,
    },
    items: [{
      id: "meal",
      name: "Dinner",
      baseAmount: "12",
      shareAmount: "12",
      shareRate: "1",
    }],
    itemsTotal: "12",
    fees: [],
    feesTotal: "0",
    total: "12",
    hasProxy: false,
  }));

  return {
    id: "expense",
    description: "Team dinner",
    currency: "USD",
    totalAmount: String(participantCount * 12),
    payer: participants[0].profile,
    participants,
  };
}

for (const { participantCount, minimumPages } of [
  { participantCount: 1, minimumPages: 1 },
  { participantCount: 12, minimumPages: 2 },
]) {
  test(`exports a real PDF for ${participantCount} participants`, async () => {
    const file = await exportExpensePdf(expense(participantCount));

    expect(file instanceof File).toBe(true);
    expect(file.name).toBe("Team_dinner.pdf");
    expect(file.type).toBe("application/pdf");
    expect(file.size > 0).toBe(true);

    const contents = await file.text();
    expect(contents.slice(0, 5)).toBe("%PDF-");
    expect(contents.trimEnd()).toEndWith("%%EOF");
    expect(contents).toContain("Team dinner");
    expect(contents).toContain(`Guest ${participantCount}`);
    // Match page dictionaries without counting the /Pages tree.
    const pages = contents.match(/\/Type\s*\/Page\b/g) ?? [];
    expect(pages.length >= minimumPages).toBe(true);
  });
}
