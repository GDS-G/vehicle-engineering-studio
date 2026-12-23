// Generates src/contracts.gen.ts from the published contract schema. Run `npm run types`.
import { readFile, writeFile } from 'node:fs/promises';
import { isDeepStrictEqual } from 'node:util';
import { compile } from 'json-schema-to-typescript';

const SOURCE = new URL('../../../contracts/foundation-v1.json', import.meta.url);
const TARGET = new URL('../src/contracts.gen.ts', import.meta.url);

/** Pydantic titles every field, which would emit one alias per field. Keep model names only. */
function clean(node) {
  if (Array.isArray(node)) return node.map(clean);
  if (!node || typeof node !== 'object') return node;
  const out = {};
  for (const [key, value] of Object.entries(node)) {
    if (key === 'title' && typeof value === 'string') continue;
    // The generator reads draft-04 tuples; the schema publishes draft 2020-12 ones.
    if (key === 'prefixItems') out.items = value.map(clean);
    else if (key === 'properties' || key === '$defs') {
      out[key] = Object.fromEntries(Object.entries(value).map(([k, v]) => [k, clean(v)]));
    } else out[key] = clean(value);
  }
  return out;
}

const published = JSON.parse(await readFile(SOURCE, 'utf8'));
const defs = {};
for (const [name, contract] of Object.entries(published.contracts)) {
  const { $defs = {}, ...model } = clean(contract);
  for (const [key, value] of Object.entries({ ...$defs, [name]: model })) {
    if (defs[key] && !isDeepStrictEqual(defs[key], value)) {
      throw new Error(`Contract ${key} is published with two different shapes`);
    }
    defs[key] = value;
  }
}
const root = {
  type: 'object',
  additionalProperties: false,
  required: Object.keys(defs),
  properties: Object.fromEntries(
    Object.keys(defs).sort().map((name) => [name, { $ref: `#/$defs/${name}` }]),
  ),
  $defs: defs,
};
const body = await compile(root, 'Contracts', {
  bannerComment: `// Generated from contracts/foundation-v1.json, schema ${published.schema_version}. Do not edit.\n// Run \`npm run types\` after a contract change.`,
  ignoreMinAndMaxItems: true,
  additionalProperties: false,
});

if (process.argv.includes('--check')) {
  const current = await readFile(TARGET, 'utf8').catch(() => '');
  if (current.replaceAll('\r\n', '\n') !== body) {
    console.error('src/contracts.gen.ts is out of date. Run `npm run types`.');
    process.exit(1);
  }
  console.log(`Contract types match schema ${published.schema_version}`);
} else {
  await writeFile(TARGET, body);
  console.log(`Wrote contract types for schema ${published.schema_version}`);
}
