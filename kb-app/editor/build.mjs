import { readdir, readFile, writeFile } from "node:fs/promises";
import { build } from "esbuild";

const outfile = "../static/vendor/markdown-editor.js";
const { metafile } = await build({
  entryPoints: ["src.js"],
  outfile,
  bundle: true,
  minify: true,
  format: "esm",
  banner: { js: "/* Third-party notices: markdown-editor.LICENSE.txt */" },
  legalComments: "inline",
  metafile: true,
});

const packagePaths = new Set();
for (const input of Object.keys(metafile.inputs)) {
  const path = input.match(/^node_modules\/(?:@[^/]+\/)?[^/]+/);
  if (path) packagePaths.add(path[0]);
}
const notices = [];
for (const path of [...packagePaths].sort()) {
  const { name, version } = JSON.parse(await readFile(path + "/package.json", "utf8"));
  const license = (await readdir(path)).find((file) => /^license(?:\.|$)/i.test(file));
  if (!license) throw new Error("Missing license: " + name);
  notices.push(name + " " + version + "\n\n" + await readFile(path + "/" + license, "utf8"));
}
await writeFile("../static/vendor/markdown-editor.LICENSE.txt", notices.join("\n\n"));
