import test from "node:test";
import assert from "node:assert/strict";
import { applyParsed, buildLayoutBody, emptyForm, isEmpty, peopleCount, setCount, stepCount, toggleField } from "./form.mjs";

const fields = [
  { key: "staff", kind: "count", min: 0, max: 200 },
  { key: "managers", kind: "count", min: 0, max: 200 },
  { key: "team_leads", kind: "count", min: 0, max: 200 },
  { key: "meeting_seats", kind: "count", min: 0, max: 200 },
  { key: "reception", kind: "toggle" },
  { key: "lounge", kind: "toggle" },
];

test("the empty form has zeros and false", () => {
  const form = emptyForm(fields);
  assert.deepEqual(form, { staff: 0, managers: 0, team_leads: 0, meeting_seats: 0, reception: false, lounge: false });
  assert.equal(isEmpty(form), true);
});

test("plus and minus stay between the minimum and the maximum", () => {
  let form = emptyForm(fields);
  const staff = fields[0];
  form = stepCount(form, staff, -1);
  assert.equal(form.staff, 0);
  form = stepCount(form, staff, 3);
  assert.equal(form.staff, 3);
  form = stepCount({ ...form, staff: 200 }, staff, 1);
  assert.equal(form.staff, 200);
});

test("typing in the counter box is cleaned up", () => {
  const staff = fields[0];
  const form = emptyForm(fields);
  assert.equal(setCount(form, staff, "12").staff, 12);
  assert.equal(setCount(form, staff, "").staff, 0);
  assert.equal(setCount(form, staff, "abc").staff, 0);
  assert.equal(setCount(form, staff, "-5").staff, 0);
  assert.equal(setCount(form, staff, "9999").staff, 200);
});

test("a toggle flips and the form stops being empty", () => {
  const form = toggleField(emptyForm(fields), "reception");
  assert.equal(form.reception, true);
  assert.equal(isEmpty(form), false);
  assert.equal(toggleField(form, "reception").reception, false);
});

test("people are staff plus managers plus team leads", () => {
  assert.equal(peopleCount({ staff: 6, managers: 1, team_leads: 2, meeting_seats: 10 }), 9);
});

test("the chat box fills the form and ignores keys the form does not have", () => {
  const filled = applyParsed(fields, emptyForm(fields),
    { staff: 6, managers: 1, team_leads: 1, meeting_seats: 6, reception: true, lounge: false, surprise: 5 });
  assert.deepEqual(filled, { staff: 6, managers: 1, team_leads: 1, meeting_seats: 6, reception: true, lounge: false });
});

test("form and text together: the form gives the numbers, the text is extra wishes", () => {
  const form = { ...emptyForm(fields), staff: 4 };
  const { body } = buildLayoutBody({ roomJson: "{}", form, text: " keep the window free ", useAi: true });
  assert.deepEqual(body, { room_json: "{}", requirements: form, requirements_text: "keep the window free", use_ai: true });
});

test("form only sends the numbers", () => {
  const form = { ...emptyForm(fields), reception: true };
  const { body } = buildLayoutBody({ roomJson: "{}", form, text: "", useAi: false });
  assert.deepEqual(body, { room_json: "{}", requirements: form, requirements_text: "", use_ai: false });
});

test("text only works like the MVP", () => {
  const { body } = buildLayoutBody({ roomJson: "{}", form: emptyForm(fields), text: "6 staff and a reception", useAi: true });
  assert.deepEqual(body, { room_json: "{}", requirements_text: "6 staff and a reception" });
});

test("nothing at all, or text without AI, is explained", () => {
  assert.match(buildLayoutBody({ roomJson: "{}", form: emptyForm(fields), text: "", useAi: true }).error, /Add at least one item/);
  assert.match(buildLayoutBody({ roomJson: "{}", form: emptyForm(fields), text: "6 staff", useAi: false }).error, /Fill the form/);
});
