import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import Ajv from 'ajv';

export const seedSchema = JSON.parse(readFileSync(new URL('./public/contracts/seed.schema.json', import.meta.url)));
const validate = new Ajv({ allErrors: true, strict: false }).compile(seedSchema);

export class InputError extends Error {
  constructor(message, status = 422) { super(message); this.status = status; }
}

export function validateSeed(document) {
  if (!validate(document)) throw new InputError(validate.errors.map(error => `${error.instancePath || '/'} ${error.message}`).join('; '));
  const seen = new Set();
  const operations = [];
  for (const kind of ['facts', 'synapses', 'constraints', 'signals']) {
    for (const entry of document[kind]) {
      const { id, ...body } = entry;
      const normalized = kind === 'constraints' ? (id.startsWith('constraint:') ? id : `constraint:${id}`)
        : kind === 'signals' ? (id.startsWith('signal:') ? id : `signal:${id}`) : id;
      const key = kind === 'synapses' ? JSON.stringify([entry.src, entry.rel, entry.dst]) : normalized;
      const namespace = kind === 'synapses' ? 'edge' : 'node';
      if (seen.has(`${namespace}:${key}`)) throw new InputError(`Duplicate resource: ${key}`);
      if (normalized?.length > 200) throw new InputError(`Normalized ID exceeds 200 characters: ${id}`);
      if (Buffer.byteLength(JSON.stringify(body), 'utf8') > 65536) throw new InputError(`Resource exceeds the Brain's 64 KB request limit: ${key}`);
      const inspect = (value, depth = 0) => {
        if (depth > 32) throw new InputError(`Resource exceeds the Brain's JSON nesting limit: ${key}`);
        if (typeof value === 'number' && (!Number.isFinite(value) || (Number.isInteger(value) && !Number.isSafeInteger(value)))) throw new InputError(`Resource contains an unsafe number: ${key}`);
        if (value && typeof value === 'object') for (const nested of Object.values(value)) inspect(nested, depth + 1);
      };
      inspect(body);
      seen.add(`${namespace}:${key}`);
      operations.push({ kind, id: normalized, key, body });
    }
  }
  return operations;
}

async function optional(read) {
  try { return await read(); } catch (error) { if (error.status === 404) return null; throw error; }
}

export async function previewSeed(client, document) {
  const operations = validateSeed(document);
  const declared = new Map(document.facts.map(fact => [fact.id, fact]));
  const cache = new Map();
  const fact = async id => {
    if (!cache.has(id)) cache.set(id, await optional(() => client.fact(id)));
    return cache.get(id);
  };
  for (const edge of document.synapses) {
    for (const id of [edge.src, edge.dst]) {
      const node = declared.get(id) ?? await fact(id);
      if (!node || ['constraint', 'signal'].includes(node.type)) throw new InputError(`Missing ordinary fact: ${id}`);
    }
  }
  for (const signal of document.signals) {
    if (signal.src && !declared.has(signal.src) && !await fact(signal.src)) throw new InputError(`Missing signal source: ${signal.src}`);
  }
  const signals = document.signals.length ? await client.signals() : [];
  const warnings = [];
  for (const operation of operations) {
    let before;
    if (operation.kind === 'facts') {
      before = await fact(operation.id);
      if (before && before.type !== operation.body.type) throw new InputError(`Cannot change fact type: ${operation.id}`);
    } else if (operation.kind === 'synapses') {
      const { src, rel, dst } = operation.body;
      before = (await fact(src))?.out.find(edge => edge.rel === rel && edge.dst === dst) ?? null;
    } else if (operation.kind === 'constraints') {
      before = await optional(() => client.constraint(operation.id));
      const rule = operation.body;
      if (!(rule.shape === 'path_hits_record' || (rule.shape === 'path' && rule.expect === 'absent'))) {
        warnings.push(`${operation.id}: stored but NOT enforced by neurons 0.3.0.`);
      }
    } else before = signals.find(signal => signal.id === operation.id) ?? null;
    operation.action = before ? 'replace' : 'create';
    operation.before = before;
  }
  const fingerprint = createHash('sha256').update(JSON.stringify(operations)).digest('hex');
  return { operations, warnings, fingerprint, replacements: operations.filter(operation => operation.action === 'replace').length };
}

export async function importSeed(client, plan, allowReplace = false) {
  if (plan.replacements && !allowReplace) throw new InputError('Replacement approval is required.', 409);
  const completed = [];
  for (const [index, operation] of plan.operations.entries()) {
    const { kind, id, key, body } = operation;
    try {
      let result;
      if (kind === 'facts') result = await client.declareFact(id, body);
      else if (kind === 'constraints') result = await client.declareConstraint(id, body);
      else if (kind === 'signals') result = await client.declareSignal(id, body);
      else {
        const { src, rel, dst, ...properties } = body;
        result = await client.declareSynapse(src, rel, dst, properties);
      }
      completed.push({ kind, key, action: operation.action, result });
    } catch (error) {
      return {
        status: 'partial', completed,
        failed: { kind, key, code: error.code ?? 'error', effect: error.status === 0 || error.status >= 500 ? 'unknown' : 'rejected' },
        unattempted: plan.operations.slice(index + 1).map(item => ({ kind: item.kind, key: item.key })),
      };
    }
  }
  return { status: 'complete', completed, failed: null, unattempted: [] };
}