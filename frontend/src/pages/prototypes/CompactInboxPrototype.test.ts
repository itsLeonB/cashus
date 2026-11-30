import { expect, test } from "bun:test";
import { prototypeVariant, receivedOpen } from "./CompactInboxPrototype";

test("prototype requires a development build and a valid variant", () => {
  expect(prototypeVariant(false, "A")).toBeNull();
  expect(prototypeVariant(true, null)).toBeNull();
  expect(prototypeVariant(true, "D")).toBeNull();
  expect(prototypeVariant(true, "B")).toBe("B");
});

test("count includes only received open reminders", () => {
  const items = [{ direction: "received", status: "open" }, { direction: "received", status: "open" }, { direction: "sent", status: "open" }, { direction: "received", status: "dismissed" }];
  expect(receivedOpen(items)).toHaveLength(2);
  expect(receivedOpen(items.slice(1))).toHaveLength(1);
});
