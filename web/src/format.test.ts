import { expect, test } from "vitest";
import { rangeOf, resultOf } from "./format";

test.each([
  ["106", 106, "106 mg/dL"],
  ["<0.01", 0.01, "<0.01 mg/dL"],
  ["1,200", 1200, "1,200 mg/dL"],
  ["", 9, "9 mg/dL"],
  [null, 0, "0 mg/dL"],
  ["Positive", null, "Positive mg/dL"],
  ["", null, ""],
])("a result written %s and kept as %s reads %s", (result_value, numeric_value, said) => {
  expect(resultOf({ result_value, numeric_value, unit: "mg/dL" }).replace("\u00A0", " ")).toBe(said);
});

test("a number that disagrees with the written result is shown beside it", () => {
  const said = (result_value: string, numeric_value: number) => resultOf({ result_value, numeric_value, unit: null });
  expect(said("106", 160)).toBe("106 (160 as a number)");
  expect(said("Positive", 1)).toBe("Positive (1 as a number)");
});

test("a result with no unit has no space after it", () => {
  expect(resultOf({ result_value: "Negative", numeric_value: null, unit: null })).toBe("Negative");
});

test.each([
  [0, 100, "0 to 100"],
  [null, 5.6, "up to 5.6"],
  [0, null, "from 0"],
  [null, null, null],
  [undefined, undefined, null],
])("a range from %s to %s reads %s", (reference_low, reference_high, said) => {
  expect(rangeOf({ reference_low, reference_high } as Parameters<typeof rangeOf>[0])).toBe(said);
});
