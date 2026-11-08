/**
 * mongo-config.mjs — MongoDB connection and brain config persistence.
 *
 * Schema (collection: brain_configs):
 *   brain_id     string   — partition key, default 'default'
 *   name         string
 *   domain       string
 *   llm_provider string
 *   llm_api_key  string   — stored encrypted-at-rest by Atlas; never returned by GET endpoints
 *   llm_model    string
 *   brain_token  string
 *   admin_token  string
 *   created_at   Date
 *   updated_at   Date
 */

import { MongoClient } from 'mongodb';

const MAX_ATTEMPTS = 3;
const RETRY_DELAY_MS = 2000;

/**
 * Sleep for `ms` milliseconds.
 * @param {number} ms
 */
function sleep(ms) {
  return new Promise(resolve => setTimeout(resolve, ms));
}

/**
 * Try to connect to MongoDB up to MAX_ATTEMPTS times with 2s delay between attempts.
 * Returns { db, connected: true } on success or { db: null, connected: false } on failure.
 * Never throws.
 * @returns {Promise<{ db: import('mongodb').Db|null, connected: boolean }>}
 */
export async function connectMongo() {
  const MONGO_URI = process.env.MONGODB_URI;
  if (!MONGO_URI) {
    console.log('[mongo] MONGODB_URI not set — MongoDB not connected');
    return { db: null, connected: false };
  }

  for (let attempt = 1; attempt <= MAX_ATTEMPTS; attempt++) {
    try {
      console.log(`[mongo] Connecting (attempt ${attempt}/${MAX_ATTEMPTS})…`);
      const client = new MongoClient(MONGO_URI, { serverSelectionTimeoutMS: 5000 });
      await client.connect();
      // Ping to confirm the connection is live
      await client.db('admin').command({ ping: 1 });
      const db = client.db();
      console.log('[mongo] Connected successfully');
      return { db, connected: true };
    } catch (err) {
      console.log(`[mongo] Attempt ${attempt} failed: ${err.message}`);
      if (attempt < MAX_ATTEMPTS) {
        await sleep(RETRY_DELAY_MS);
      }
    }
  }

  console.log('[mongo] All connection attempts failed — MongoDB not connected');
  return { db: null, connected: false };
}

/**
 * Returns the brain_configs collection.
 * @param {import('mongodb').Db} db
 * @returns {import('mongodb').Collection}
 */
export function getConfigCollection(db) {
  return db.collection('brain_configs');
}

/**
 * Find one brain config document by brain_id.
 * @param {import('mongodb').Db} db
 * @param {string} brainId
 * @returns {Promise<object|null>}
 */
export async function getConfig(db, brainId = 'default') {
  const col = getConfigCollection(db);
  return col.findOne({ brain_id: brainId });
}

/**
 * Upsert a brain config document. Sets updatedAt on every write; sets createdAt only on insert.
 * @param {import('mongodb').Db} db
 * @param {object} doc  — must include brain_id
 * @returns {Promise<import('mongodb').UpdateResult>}
 */
export async function saveConfig(db, doc) {
  const col = getConfigCollection(db);
  const { brain_id = 'default', ...rest } = doc;
  return col.updateOne(
    { brain_id },
    {
      $set: { ...rest, updated_at: new Date() },
      $setOnInsert: { brain_id, created_at: new Date() },
    },
    { upsert: true },
  );
}
