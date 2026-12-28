import { build } from "esbuild";
import { cp, mkdir, rm } from "node:fs/promises";

await rm("dist", { recursive: true, force: true });
await mkdir("dist");
await build({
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
for (const file of ["swagger-ui-bundle.js", "swagger-ui.css", "LICENSE", "NOTICE"]) {
  const name = file.startsWith("swagger") ? file : `swagger-ui.${file}`;
  await cp(`node_modules/swagger-ui-dist/${file}`, `dist/${name}`);
}
