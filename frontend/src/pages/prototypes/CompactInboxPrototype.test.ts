import { expect, test } from "bun:test";
import { prototypeVariant } from "./CompactInboxPrototype";

test("prototype requires a development build and a valid variant", () => {
  expect(prototypeVariant(false, "A")).toBeNull();
  expect(prototypeVariant(true, null)).toBeNull();
  expect(prototypeVariant(true, "D")).toBeNull();
  expect(prototypeVariant(true, "B")).toBe("B");
});
