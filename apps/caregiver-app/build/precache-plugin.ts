import { createHash } from "node:crypto";
import { readFile, readdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import type { Plugin } from "vite";

/** Generate an exact shell manifest and content-addressed cache identity. */
export function precacheManifest(): Plugin {
  return {
    name: "careos-precache-manifest",
    async closeBundle() {
      const dist = join(process.cwd(), "dist");
      const swPath = join(dist, "sw.js");
      const source = await readFile(swPath, "utf8");
      const assets = (await readdir(join(dist, "assets"), { recursive: true, withFileTypes: true }))
        .filter((entry) => entry.isFile())
        .map((entry) => join(entry.parentPath, entry.name).slice(dist.length).replaceAll("\\", "/"))
        .sort();
      if (!assets.some((path) => path.endsWith(".js")) || !assets.some((path) => path.endsWith(".css"))) {
        throw new Error("Caregiver shell requires built JavaScript and CSS");
      }
      const urls = ["/", "/index.html", "/manifest.webmanifest", "/icon.svg", ...assets];
      const hash = createHash("sha256").update(source);
      for (const url of urls) {
        hash.update(url).update(await readFile(join(dist, url === "/" ? "index.html" : url)));
      }
      const version = hash.digest("hex").slice(0, 24);
      for (const marker of ["__PRECACHE_MANIFEST__", "__PRECACHE_VERSION__"]) {
        if (source.split(marker).length !== 2) throw new Error("Invalid shell marker: " + marker);
      }
      await writeFile(swPath, source
        .replace("__PRECACHE_MANIFEST__", JSON.stringify(urls))
        .replace("__PRECACHE_VERSION__", version), "utf8");
      this.info(`precached ${urls.length} shell assets (${version})`);
    },
  };
}
