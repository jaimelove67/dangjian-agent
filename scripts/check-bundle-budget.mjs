import fs from "node:fs";
import path from "node:path";
import zlib from "node:zlib";

const ROOT = path.resolve(import.meta.dirname, "..");
const DIST = path.join(ROOT, "dist", "client");
const INDEX = path.join(DIST, "index.html");

if (!fs.existsSync(INDEX)) {
  console.error("Missing dist/client/index.html. Run `npm run build` first.");
  process.exit(1);
}

const html = fs.readFileSync(INDEX, "utf8");
const initialAssets = [
  ...html.matchAll(/(?:src|href)="(\/assets\/[^"]+\.(?:js|css))"/g),
].map((match) => match[1]);

if (!initialAssets.length) {
  console.error("No initial JS/CSS assets found in dist/client/index.html.");
  process.exit(1);
}

let initialRaw = 0;
let initialGzip = 0;
for (const asset of initialAssets) {
  const file = path.join(DIST, asset.replace(/^\//, ""));
  if (!fs.existsSync(file)) {
    console.error(`Initial asset referenced by index.html is missing: ${asset}`);
    process.exit(1);
  }
  const content = fs.readFileSync(file);
  initialRaw += content.length;
  initialGzip += zlib.gzipSync(content, { level: 9 }).length;
}

const assetsDir = path.join(DIST, "assets");
const images = fs
  .readdirSync(assetsDir)
  .filter((name) => /\.(png|jpe?g|webp|avif|svg)$/i.test(name))
  .map((name) => ({
    name,
    size: fs.statSync(path.join(assetsDir, name)).size,
  }));
const imageTotal = images.reduce((total, image) => total + image.size, 0);

const budgets = {
  initialGzipKb: 300,
  singleImageKb: 300,
  imageTotalKb: 1536,
};
const failures = [];

const initialGzipKb = initialGzip / 1024;
if (initialGzipKb > budgets.initialGzipKb) {
  failures.push(
    `Initial JS+CSS is ${initialGzipKb.toFixed(0)}KB gzip; budget is ${budgets.initialGzipKb}KB.`,
  );
}

for (const image of images) {
  const sizeKb = image.size / 1024;
  if (sizeKb > budgets.singleImageKb) {
    failures.push(
      `${image.name} is ${sizeKb.toFixed(0)}KB; single image budget is ${budgets.singleImageKb}KB.`,
    );
  }
}

const imageTotalKb = imageTotal / 1024;
if (imageTotalKb > budgets.imageTotalKb) {
  failures.push(
    `Images total ${imageTotalKb.toFixed(0)}KB; budget is ${budgets.imageTotalKb}KB.`,
  );
}

console.log("Bundle budget");
console.log(
  `  Initial JS+CSS: ${(initialRaw / 1024).toFixed(0)}KB raw / ${initialGzipKb.toFixed(0)}KB gzip (budget ${budgets.initialGzipKb}KB gzip)`,
);
console.log(`  Initial assets: ${initialAssets.join(", ")}`);
console.log(
  `  Images: ${images.length} files / ${imageTotalKb.toFixed(0)}KB total (budget ${budgets.imageTotalKb}KB; single ${budgets.singleImageKb}KB)`,
);
for (const image of images.sort((a, b) => b.size - a.size).slice(0, 5)) {
  console.log(`    ${image.name}: ${(image.size / 1024).toFixed(0)}KB`);
}

if (failures.length) {
  console.error("\nBudget check failed:");
  for (const failure of failures) console.error(`  - ${failure}`);
  process.exit(1);
}

console.log("\nBudget check passed.");
