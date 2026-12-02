import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fromRoomText } from "./room.mjs";
import { buildScene } from "./scene3d.mjs";
import { buildIfc, ifcGuid, real } from "./ifc.mjs";

const load = (n) => fromRoomText(readFileSync(new URL(`../../rooms/${n}.json`, import.meta.url), "utf8")).room;
const catalog = JSON.parse(readFileSync(new URL("./measure.fixture.json", import.meta.url), "utf8")).catalog;
const items = [
  { id: "desk1", type: "team_desk", x: 10, y: 8, rotation: 0 },
  { id: "desk2", type: "team_desk", x: 20, y: 8, rotation: 90 },
  { id: "cabin1", type: "manager_cabin", x: 6, y: 5, rotation: 0 },
];
const date = new Date(Date.UTC(2026, 11, 2, 10, 0, 0));
const make = (name) => buildIfc(buildScene(load(name), items, catalog), { date });

test("real numbers always carry a decimal point, never -0", () => {
  assert.equal(real(1), "1.");
  assert.equal(real(0.3048), "0.3048");
  assert.equal(real(-0), "0.");
  assert.equal(real(2.7432000001), "2.7432");
  assert.equal(real(1e-9), "0.");
});

test("ids are 22 characters from the IFC alphabet and do not repeat", () => {
  const seen = new Set();
  for (let i = 1; i <= 2000; i++) {
    const g = ifcGuid(i);
    assert.match(g, /^[0-3][0-9A-Za-z_$]{21}$/);
    seen.add(g);
  }
  assert.equal(seen.size, 2000);
});

test("the file is IFC2X3 text with a header and an end", () => {
  const { text } = make("rect");
  assert.ok(text.startsWith("ISO-10303-21;\nHEADER;"));
  assert.ok(text.includes("FILE_SCHEMA(('IFC2X3'));"));
  assert.ok(text.trimEnd().endsWith("END-ISO-10303-21;"));
  assert.ok(text.includes(".METRE."));
  assert.ok(/^[\x09\x0a\x20-\x7e]*$/.test(text), "plain ASCII only");
});

test("the right number of floors, walls, glass panes, pillars and furniture", () => {
  const rect = make("rect").counts, pil = make("pillars").counts;
  assert.equal(rect.slab, 1);
  assert.equal(rect.furniture, 3);
  assert.equal(rect.plate, 1);                       // rect.json has one window
  assert.equal(rect.column, 0);
  assert.equal(pil.column, 2);
  assert.ok(pil.wall >= 4);
});

test("every #reference points at a line that exists, and every line is closed with a semicolon", () => {
  const { text } = make("pillars");
  const defs = new Set([...text.matchAll(/^#(\d+)=/gm)].map((m) => Number(m[1])));
  for (const m of text.matchAll(/#(\d+)/g)) assert.ok(defs.has(Number(m[1])), `missing #${m[1]}`);
  for (const line of text.split("\n").filter((l) => l.startsWith("#"))) assert.ok(line.endsWith(";"), line);
});

test("feet are converted to metres: a 9 ft wall is 2.7432 m high, wall pieces 0.1524 m thick", () => {
  const { text } = make("rect");
  assert.ok(text.includes("2.7432"));                                    // wall height
  assert.ok(text.includes(",0.1524)"));                                  // 0.5 ft thick
  assert.ok(text.includes("6.4008"));                                    // the 20 ft side wall plus its corner fill (21 ft)
  assert.ok(text.includes("1.3716") && text.includes("0.762"));          // desk 4.5 x 2.5 ft
});

test("furniture elements are named with id, type and size in feet", () => {
  const { text } = make("rect");
  assert.ok(text.includes("'desk2 (Team desk, 2.5 x 4.5 ft)'"));
  assert.ok(text.includes("'cabin1 (Manager cabin, 10 x 8 ft)'"));
});

test("same layout, same file", () => {
  assert.equal(make("l_shape").text, make("l_shape").text);
});
