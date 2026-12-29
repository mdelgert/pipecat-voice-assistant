import { build } from "esbuild";
import { cp, mkdir, readFile, readdir, rm, writeFile } from "node:fs/promises";

await rm("dist", { recursive: true, force: true });
await mkdir("dist");
const { metafile } = await build({
  metafile: true,
  entryPoints: ["src/main.js"],
  bundle: true,
  minify: true,
  format: "esm",
  target: "es2022",
  outfile: "dist/app.js",
  // The transport's default media manager is Daily's, which downloads its code
  // from c.daily.co. We pass our own (src/media.js), so leave daily-js out.
  alias: { "@daily-co/daily-js": "./src/no-daily.js" },
});
await cp("src/index.html", "dist/index.html");
await cp("src/style.css", "dist/style.css");
await cp("src/icon.png", "dist/icon.png");
// The API documentation at /docs: our own copy, as the page's policy allows no CDN
// and no inline script.
await cp("src/docs.js", "dist/docs.js");
for (const file of ["swagger-ui-bundle.js", "swagger-ui-bundle.js.LICENSE.txt", "swagger-ui.css", "LICENSE", "NOTICE"]) {
  const name = file.startsWith("swagger") ? file : `swagger-ui.${file}`;
  await cp(`node_modules/swagger-ui-dist/${file}`, `dist/${name}`);
}

// The licenses of everything inside app.js, and of the icons. Minifying removes them,
// and they must stay with the copies that browsers are sent.
const bundled = new Set(Object.values(metafile.outputs).flatMap(({ inputs }) =>
  Object.entries(inputs).filter(([, { bytesInOutput }]) => bytesInOutput)
    .map(([path]) => path.match(/.*node_modules\/((?:@[^/]+\/)?[^/]+)/)?.[1]).filter(Boolean)));
const notices = [`Lucide icons\n\n${await readFile("licenses/lucide.txt", "utf8")}`];
for (const name of [...bundled].sort()) {
  const folder = `node_modules/${name}`;
  const { version, license } = JSON.parse(await readFile(`${folder}/package.json`, "utf8"));
  const own = (await readdir(folder)).find((file) => /^(licen[cs]e|copying)/i.test(file));
  // Its npm package has no license file; this is the one in its repository.
  const file = own ? `${folder}/${own}` : name === "@pipecat-ai/client-js" && "licenses/pipecat-client-js.txt";
  if (!file) throw new Error(`${name} is bundled but has no license file. See compliance/README.md.`);
  notices.push(`${name} ${version} (${license})\n\n${await readFile(file, "utf8")}`);
}
await writeFile("dist/THIRD_PARTY_LICENSES.txt", notices.map((text) => text.trim()).join(`\n\n${"-".repeat(80)}\n\n`) + "\n");
