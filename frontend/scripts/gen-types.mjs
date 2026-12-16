// Generates TypeScript types from the JSON schemas the agents validate against.
// Usage: node scripts/gen-types.mjs          write src/api/generated/schemas.ts
//        node scripts/gen-types.mjs --check  fail if the checked-in file is out of date (CI)
import { readFileSync, writeFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { compile } from "json-schema-to-typescript";

const here = dirname(fileURLToPath(import.meta.url));
const schemaDir = resolve(here, "../../agents/shared/schemas");
const outFile = resolve(here, "../src/api/generated/schemas.ts");
const check = process.argv.includes("--check");

const NAMES = [
  "flashcard",
  "evaluation_result",
  "cards",
  "gap_analysis",
  "focus_topics",
  "grade",
];
const ID_PREFIX = "https://interview-coach.local/schemas/";

// The schemas refer to each other by their $id. Resolve those to the local files.
const resolver = {
  order: 1,
  canRead: (file) => file.url.startsWith(ID_PREFIX),
  read: (file) =>
    readFileSync(join(schemaDir, file.url.slice(ID_PREFIX.length)), "utf8"),
};

const banner = [
  "/* eslint-disable */",
  "// Built by scripts/gen-types.mjs from agents/shared/schemas/. Do not edit by hand.",
  "// Run `npm run gen:types` after a schema change.",
].join("\n");

const parts = [];
for (const name of NAMES) {
  const file = `${name}.schema.json`;
  const schema = JSON.parse(readFileSync(join(schemaDir, file), "utf8"));
  const ts = await compile(schema, name, {
    bannerComment: "",
    cwd: schemaDir,
    additionalProperties: false,
    // Flashcard is declared once, from its own schema. The schemas that refer to it reuse that name.
    declareExternallyReferenced:
      name === "flashcard" || name === "gap_analysis" || name === "grade" || name === "focus_topics",
    // A plain array for "at most three weaknesses" instead of a union of tuples.
    ...(name === "grade" ? { maxItems: -1 } : {}),
    $refOptions: { resolve: { interview: resolver } },
    style: { singleQuote: false, printWidth: 100 },
  });
  parts.push(`// ${file}\n${ts.trim()}`);
}
const next = `${banner}\n\n${parts.join("\n\n")}\n`;

if (check) {
  const current = existsSync(outFile) ? readFileSync(outFile, "utf8") : "";
  if (current !== next) {
    console.error(
      "src/api/generated/schemas.ts is out of date. Run `npm run gen:types` and commit the result.",
    );
    process.exit(1);
  }
  console.log("Generated types are up to date.");
} else {
  mkdirSync(dirname(outFile), { recursive: true });
  writeFileSync(outFile, next);
  console.log(`Wrote ${outFile}`);
}
