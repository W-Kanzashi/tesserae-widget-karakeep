// Test helper: render karakeep_bookmarks/client.js in node with a fake shadow root.
// stdin: JSON {"client": "<abs path>", "cases": [{"locale", "size", "data", "translate": "mark"|"english"}]}
// stdout: JSON array of the resulting shadow.innerHTML, one per case.
import { pathToFileURL } from "node:url";

let input = "";
for await (const chunk of process.stdin) input += chunk;
const { client, cases } = JSON.parse(input);
const render = (await import(pathToFileURL(client).href)).default;
const out = [];
for (const c of cases) {
  const shadow = { innerHTML: "", querySelector: () => null };
  const t = c.translate === "mark" ? (key) => `«${key}»` : (_key, fallback) => fallback;
  await render(shadow, { locale: c.locale, cell: { size: c.size || "md", w: 640, h: 400 }, t, data: c.data });
  out.push(shadow.innerHTML);
}
process.stdout.write(JSON.stringify(out));
