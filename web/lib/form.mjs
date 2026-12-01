// Pure logic for the input form (Phase 2). No React here, so it can be tested with node alone.
// `fields` is the list the backend sends in GET /catalog -> requirement_fields.

export function emptyForm(fields) {
  const form = {};
  for (const f of fields) form[f.key] = f.kind === "toggle" ? false : 0;
  return form;
}

// Press + or - on a counter: stays between the field's min and max.
export function stepCount(form, field, delta) {
  const next = Math.min(field.max, Math.max(field.min, (form[field.key] || 0) + delta));
  return { ...form, [field.key]: next };
}

// Type a number into the counter box: anything that is not a whole number becomes the minimum.
export function setCount(form, field, raw) {
  const n = Number.parseInt(String(raw).replace(/[^0-9-]/g, ""), 10);
  const value = Number.isFinite(n) ? n : field.min;
  return { ...form, [field.key]: Math.min(field.max, Math.max(field.min, value)) };
}

export function toggleField(form, key) {
  return { ...form, [key]: !form[key] };
}

export function isEmpty(form) {
  return Object.values(form).every((v) => v === 0 || v === false);
}

// People who need a seat: the same sum as the backend's people_count.
export function peopleCount(form) {
  return (form.staff || 0) + (form.managers || 0) + (form.team_leads || 0);
}

// Put the numbers the chat box understood into the form. Unknown keys are ignored, so the
// form can never hold something the backend would not accept.
export function applyParsed(fields, form, parsed) {
  const next = { ...form };
  for (const f of fields) {
    if (!(f.key in parsed)) continue;
    next[f.key] = f.kind === "toggle" ? Boolean(parsed[f.key]) : Math.min(f.max, Math.max(f.min, Number(parsed[f.key]) || 0));
  }
  return next;
}

// What to send to POST /layout. Both inputs stay available:
//   form filled + text   -> the form gives the numbers, the text is extra wishes
//   form filled only     -> the numbers only
//   text only            -> the old way: the AI reads the sentence
export function buildLayoutBody({ roomJson, form, text, useAi }) {
  const wishes = text.trim();
  if (isEmpty(form)) {
    if (!wishes) return { error: "Add at least one item with the + buttons, or type what the office needs." };
    if (!useAi) return { error: "The instant planner needs the numbers. Press “Fill the form from my text” first, or use the + buttons." };
    return { body: { room_json: roomJson, requirements_text: wishes } };
  }
  return { body: { room_json: roomJson, requirements: form, requirements_text: wishes, use_ai: useAi } };
}
