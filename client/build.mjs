import { build } from "esbuild";
import { cp, mkdir, readdir, rm } from "node:fs/promises";
import { homedir } from "node:os";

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
// Our own plain icon, replaced by T3 Code's if it is installed on this computer
// (which is not redistributed here).
await cp("src/icon.png", "dist/t3.png");
const t3 = `${homedir()}/.t3/runtime/versions`;
const icons = await readdir(t3).catch(() => []);
for (const version of icons.sort()) {
  await cp(`${t3}/${version}/client/favicon-32x32.png`, "dist/t3.png").catch(() => {});
}
