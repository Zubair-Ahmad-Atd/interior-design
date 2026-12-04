// Writes the room as an IFC file that Revit (and other BIM programs) can open (Phase 7).
// IFC is plain text, so this runs in the browser with no library. It is built from the same scene data as the
// 3D view (lib/scene3d.mjs). Feet become metres here (1 ft = 0.3048 m), because IFC files are in metres.
//
// What Revit receives: the floor as an IfcSlab, wall pieces as IfcWall, window glass as IfcPlate, pillars as
// IfcColumn, and every piece of furniture as one IfcFurnishingElement named with its id and size.
//
// Axes: scene (x, up, z) becomes IFC (X = x, Y = -z, Z = up), so the plan looks the same from above as in the 2D editor.

import { FT_TO_M } from "./export3d.mjs";

const B64 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$";

// A repeatable 22-character IFC id from a counter (same layout gives the same ids).
export function ifcGuid(n) {
  let a = (n * 2654435761 + 12345) >>> 0, b = (n * 40503 + 977) >>> 0, c = (n * 69069 + 1) >>> 0, d = (n * 1103515245 + 54321) >>> 0;
  const bytes = [];
  for (const w of [a, b, c, d]) {
    let x = w;
    for (let i = 0; i < 4; i++) { x = (Math.imul(x, 1664525) + 1013904223) >>> 0; bytes.push(x >>> 24); }
  }
  let bits = bytes.reduce((acc, v) => (acc << 8n) | BigInt(v), 0n);          // 128 bits
  let out = "";
  for (let i = 0; i < 22; i++) {
    const shift = BigInt(128 - (i === 0 ? 2 : 2 + i * 6));
    out += B64[Number((bits >> (shift < 0n ? 0n : shift)) & (i === 0 ? 3n : 63n))];
  }
  return out;
}

export const real = (n) => {
  let v = Math.round(n * 1e6) / 1e6;
  if (Object.is(v, -0)) v = 0;
  const s = String(v);
  return s.includes(".") || s.includes("e") ? s : `${s}.`;
};
const text = (s) => `'${String(s).replace(/[^\x20-\x7e]/g, "?").replace(/'/g, "''")}'`;
const m = (ft) => ft * FT_TO_M;

export function buildIfc(scene, { fileName = "interior-layout.ifc", date = new Date(), projectName = "Interior layout" } = {}) {
  const lines = [];
  let next = 0, guidCount = 0;
  const add = (body) => { next += 1; lines.push(`#${next}=${body};`); return `#${next}`; };
  const guid = () => `'${ifcGuid(++guidCount)}'`;
  const list = (refs) => `(${refs.join(",")})`;
  const point3 = (x, y, z) => add(`IFCCARTESIANPOINT((${real(x)},${real(y)},${real(z)}))`);
  const dir = (x, y, z) => add(`IFCDIRECTION((${real(x)},${real(y)},${real(z)}))`);

  // ----- who, units, context -----
  const person = add("IFCPERSON($,$,'',$,$,$,$,$)");
  const org = add(`IFCORGANIZATION($,'Interior layout agent',$,$,$)`);
  const pao = add(`IFCPERSONANDORGANIZATION(${person},${org},$)`);
  const app = add(`IFCAPPLICATION(${org},'1.0','Interior layout agent','ILA')`);
  const owner = add(`IFCOWNERHISTORY(${pao},${app},$,.NOCHANGE.,$,$,$,${Math.floor(date.getTime() / 1000)})`);
  const units = add(`IFCUNITASSIGNMENT(${list([
    add("IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.)"), add("IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.)"),
    add("IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.)"), add("IFCSIUNIT(*,.PLANEANGLEUNIT.,$,.RADIAN.)"),
  ])})`);
  const origin = point3(0, 0, 0), zDir = dir(0, 0, 1), xDir = dir(1, 0, 0);
  const world = add(`IFCAXIS2PLACEMENT3D(${origin},${zDir},${xDir})`);
  const context = add(`IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-05,${world},$)`);
  const project = add(`IFCPROJECT(${guid()},${owner},${text(projectName)},$,$,$,$,${list([context])},${units})`);

  // ----- site, building, level -----
  const sitePlace = add(`IFCLOCALPLACEMENT($,${world})`);
  const site = add(`IFCSITE(${guid()},${owner},'Site',$,$,${sitePlace},$,$,.ELEMENT.,$,$,$,$,$)`);
  const buildingPlace = add(`IFCLOCALPLACEMENT(${sitePlace},${world})`);
  const building = add(`IFCBUILDING(${guid()},${owner},'Office',$,$,${buildingPlace},$,$,.ELEMENT.,$,$,$)`);
  const levelPlace = add(`IFCLOCALPLACEMENT(${buildingPlace},${world})`);
  const level = add(`IFCBUILDINGSTOREY(${guid()},${owner},'Level 1',$,$,${levelPlace},$,$,.ELEMENT.,0.)`);
  add(`IFCRELAGGREGATES(${guid()},${owner},$,$,${project},${list([site])})`);
  add(`IFCRELAGGREGATES(${guid()},${owner},$,$,${site},${list([building])})`);
  add(`IFCRELAGGREGATES(${guid()},${owner},$,$,${building},${list([level])})`);

  const contained = [];
  const counts = { slab: 0, wall: 0, plate: 0, column: 0, furniture: 0 };

  // ----- shapes -----
  const profilePlace2d = add(`IFCAXIS2PLACEMENT2D(${add("IFCCARTESIANPOINT((0.,0.))")},$)`);
  const up = dir(0, 0, 1);
  const bodyOf = (solids) => {
    const rep = add(`IFCSHAPEREPRESENTATION(${context},'Body','SweptSolid',${list(solids)})`);
    return add(`IFCPRODUCTDEFINITIONSHAPE($,$,${list([rep])})`);
  };
  // A box with its centre line on the element's origin: width x depth footprint (feet), height (feet).
  const boxSolid = (width, depth, height, at = [0, 0, 0]) => {
    const profile = add(`IFCRECTANGLEPROFILEDEF(.AREA.,$,${profilePlace2d},${real(m(width))},${real(m(depth))})`);
    const place = add(`IFCAXIS2PLACEMENT3D(${point3(m(at[0]), m(at[1]), m(at[2]))},$,$)`);
    return add(`IFCEXTRUDEDAREASOLID(${profile},${place},${up},${real(m(height))})`);
  };
  // Where an element stands: scene position (x, up, z) and a turn about the up axis.
  const placement = (x, upY, z, angle) => {
    const p = add(`IFCAXIS2PLACEMENT3D(${point3(m(x), m(-z), m(upY))},${zDir},${dir(Math.cos(angle), Math.sin(angle), 0)})`);
    return add(`IFCLOCALPLACEMENT(${levelPlace},${p})`);
  };

  // ----- floor -----
  {
    const pts = scene.floor.outline.map(([x, y]) => add(`IFCCARTESIANPOINT((${real(m(x))},${real(m(-y))}))`));
    const line = add(`IFCPOLYLINE(${list([...pts, pts[0]])})`);
    const profile = add(`IFCARBITRARYCLOSEDPROFILEDEF(.AREA.,$,${line})`);
    const place = add(`IFCAXIS2PLACEMENT3D(${point3(0, 0, -0.1)},$,$)`);       // a 10 cm slab just under the floor level
    const solid = add(`IFCEXTRUDEDAREASOLID(${profile},${place},${up},0.1)`);
    const slab = add(`IFCSLAB(${guid()},${owner},'Floor',$,$,${add(`IFCLOCALPLACEMENT(${levelPlace},${world})`)},${bodyOf([solid])},$,.FLOOR.)`);
    contained.push(slab); counts.slab += 1;
  }

  // ----- walls, window glass -----
  scene.walls.forEach((boxes, n) => boxes.forEach((b, i) => {
    const solid = boxSolid(b.length, b.thickness, b.height);
    const place = placement(b.cx, b.y0, b.cz, b.angle);
    if (b.kind === "glass") {
      contained.push(add(`IFCPLATE(${guid()},${owner},${text(`Window glass ${n + 1}.${i + 1}`)},$,$,${place},${bodyOf([solid])},$)`));
      counts.plate += 1;
    } else {
      const label = b.kind === "wall" ? "Wall" : b.kind === "sill" ? "Wall below window" : "Wall above opening";
      contained.push(add(`IFCWALL(${guid()},${owner},${text(`${label} ${n + 1}.${i + 1}`)},$,$,${place},${bodyOf([solid])},$)`));
      counts.wall += 1;
    }
  }));

  // ----- pillars -----
  for (const p of scene.pillars) {
    const solid = boxSolid(p.w, p.d, p.h);
    contained.push(add(`IFCCOLUMN(${guid()},${owner},${text(`Pillar ${p.id}`)},$,$,${placement(p.cx, 0, p.cz, 0)},${bodyOf([solid])},$)`));
    counts.column += 1;
  }

  // ----- furniture: one element per item, one solid per part -----
  for (const item of scene.items) {
    const solids = item.parts.map((p) => boxSolid(p.sx, p.sz, p.sy, [p.ox, -p.oz, p.oy]));
    contained.push(add(
      `IFCFURNISHINGELEMENT(${guid()},${owner},${text(`${item.id} (${item.label}, ${item.w} x ${item.d} ft)`)},` +
      `${text(item.label)},$,${placement(item.x, 0, item.z, item.angle)},${bodyOf(solids)},$)`));
    counts.furniture += 1;
  }

  add(`IFCRELCONTAINEDINSPATIALSTRUCTURE(${guid()},${owner},$,$,${list(contained)},${level})`);

  const stamp = date.toISOString().slice(0, 19);
  const header = [
    "ISO-10303-21;", "HEADER;",
    "FILE_DESCRIPTION(('ViewDefinition [CoordinationView]'),'2;1');",
    `FILE_NAME(${text(fileName)},'${stamp}',('Interior layout agent'),(''),'Interior layout agent','Interior layout agent','');`,
    "FILE_SCHEMA(('IFC2X3'));", "ENDSEC;", "DATA;",
  ];
  const text_ = [...header, ...lines, "ENDSEC;", "END-ISO-10303-21;", ""].join("\n");
  return { text: text_, counts };
}
