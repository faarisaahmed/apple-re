// Run by test_site.py: node site_check.mjs SITE FOLDER. Prints what the website's code makes of each file.
import { readFileSync, readdirSync } from "node:fs";
import { pathToFileURL } from "node:url";
const [site, folder] = process.argv.slice(2);
const load = name => import(pathToFileURL(`${site}/${name}`));
const { Collector, WAVE_TILE, message, tile } = await load("codec.js"), { read } = await load("reader.js");
const text = readFileSync(`${folder}/text`, "utf8"), pictures = {};
for (const name of readdirSync(folder).filter(n => n.endsWith(".rgba")).sort()) {
  const found = read(readFileSync(`${folder}/${name}`), 1280, 720), got = found?.packet && new Collector().add(found.packet);
  pictures[name] = got ? new TextDecoder().decode(got) : null;
}
console.log(JSON.stringify({ tiles: [0, 7, 31].map(n => Array.from(tile(message(text), n))), waves: Array.from(WAVE_TILE), pictures }));
