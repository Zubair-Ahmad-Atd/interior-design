import test from "node:test";
import assert from "node:assert/strict";
import { FT_TO_M, dateStamp, exportFileName, feetToMetres } from "./export3d.mjs";

test("one foot is 0.3048 m", () => {
  assert.equal(FT_TO_M, 0.3048);
  assert.equal(feetToMetres(30), 9.144);
  assert.equal(feetToMetres(9), 2.743);            // a 9 ft wall is 2.743 m high
});

test("file names carry the date, with zeros in front of single digits", () => {
  assert.equal(dateStamp(new Date(2026, 11, 2)), "2026-12-02");
  assert.equal(dateStamp(new Date(2027, 0, 5)), "2027-01-05");
  assert.equal(exportFileName("png", new Date(2026, 11, 2)), "interior-3d-2026-12-02.png");
  assert.equal(exportFileName("glb", new Date(2026, 11, 2)), "interior-3d-2026-12-02.glb");
});
