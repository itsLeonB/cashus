import { expect, test } from "bun:test";
import { formatTransactionDateValue, transactionDateSchema } from "./transaction";

test("early meal years keep four digits and use their own calendar", () => {
  const value = formatTransactionDateValue(new Date("0099-07-02T00:00:00"));
  expect(value).toBe("0099-07-02");
  expect(transactionDateSchema.parse(value)).toBe(value);
  expect(transactionDateSchema.safeParse("0004-02-29").success).toBe(true);
  expect(transactionDateSchema.safeParse("0099-02-29").success).toBe(false);
  expect(transactionDateSchema.safeParse("0000-01-01").success).toBe(false);
});
