// Self-check for the ported semantic-smart-linker shard reader.
// Runs the same load logic against the real vault outside Obsidian.
const assert = require("assert");
const fs = require("fs/promises");
const path = require("path");

const VAULT = "K:/Projects/Project Drifting Sands/Obsidian/TerraStrider UE5";
const MODEL = "TaylorAI/bge-micro-v2";
const SRC_DIR = path.join(VAULT, ".smart-env/smart_sources");

async function dims() {
  const text = await fs.readFile(
    path.join(VAULT, ".smart-env/embedding_models/embedding_models.ajson"),
    "utf8"
  );
  let d = 0;
  for (const line of text.split(/\r?\n/)) {
    const t = line.trim().replace(/,$/, "");
    if (!t.startsWith('"embedding_models:')) continue;
    const e = Object.values(JSON.parse(`{${t}}`))[0];
    if (e && e.model_key === MODEL && e.dims) d = e.dims;
  }
  return d;
}

async function load() {
  const d = await dims();
  const names = (await fs.readdir(SRC_DIR)).filter((n) => n.endsWith(".ajson"));
  const pointers = new Map();
  for (const name of names) {
    const text = await fs.readFile(path.join(SRC_DIR, name), "utf8");
    for (const line of text.split(/\r?\n/)) {
      const t = line.trim().replace(/,$/, "");
      if (!t.startsWith('"smart_sources:')) continue;
      let parsed;
      try {
        parsed = Object.values(JSON.parse(`{${t}}`))[0];
      } catch (e) {
        continue;
      }
      if (!parsed || !parsed.path) continue;
      const slot = Object.values((parsed.embedding && parsed.embedding.default) || {})[0];
      if (!slot || !slot.file || typeof slot.file_i !== "number") continue;
      pointers.set(parsed.path, slot);
    }
  }
  const shards = new Map();
  const out = [];
  for (const [p, slot] of pointers) {
    let buf = shards.get(slot.file);
    if (!buf) {
      buf = await fs.readFile(path.join(SRC_DIR, slot.file));
      shards.set(slot.file, buf);
    }
    const start = slot.file_i * d * 4;
    if (start + d * 4 > buf.length) continue;
    const vec = [];
    for (let i = 0; i < d; i++) vec.push(buf.readFloatLE(start + i * 4));
    out.push({ path: p, vec });
  }
  return { d, out };
}

function cos(a, b) {
  let dot = 0, na = 0, nb = 0;
  for (let i = 0; i < a.length; i++) {
    dot += a[i] * b[i];
    na += a[i] * a[i];
    nb += b[i] * b[i];
  }
  return dot / (Math.sqrt(na) * Math.sqrt(nb) || 1);
}

(async () => {
  const { d, out } = await load();
  assert.strictEqual(d, 384, "expected 384 dims");
  assert.ok(out.length > 50, `expected >50 embedded notes, got ${out.length}`);
  // every vector must be finite, non-zero, and unit-ish
  for (const { path: p, vec } of out) {
    assert.ok(vec.every(Number.isFinite), `non-finite floats in ${p}`);
    const n = Math.sqrt(vec.reduce((s, v) => s + v * v, 0));
    assert.ok(n > 0.5 && n < 2, `implausible norm ${n.toFixed(3)} for ${p}`);
  }
  // distinct notes must not all be identical, and self-similarity must be 1
  assert.ok(Math.abs(cos(out[0].vec, out[0].vec) - 1) < 1e-5, "self-similarity != 1");
  const scores = [];
  for (let i = 0; i < out.length; i++)
    for (let j = i + 1; j < out.length; j++)
      scores.push({ a: out[i].path, b: out[j].path, s: cos(out[i].vec, out[j].vec) });
  scores.sort((x, y) => y.s - x.s);
  assert.ok(scores[0].s < 0.9999, "all vectors identical - offsets are wrong");
  assert.ok(scores[0].s > 0.5, "no pair above 0.5 - vectors look like noise");

  console.log(`OK: ${out.length} notes, ${d} dims`);
  console.log("top 5 pairs:");
  for (const p of scores.slice(0, 5))
    console.log(`  ${p.s.toFixed(3)}  ${p.a}  <->  ${p.b}`);
})();
