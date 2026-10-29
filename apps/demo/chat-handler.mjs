/**
 * chat-handler.mjs — trust/LLM decision logic with Anthropic claude-3-5-haiku-20241022.
 *
 * Trust flow:
 *   1. Build a claim key from the user message.
 *   2. Ask the brain: POST /trust/answer {subject, key}.
 *      - decision === 'trusted' → serve from brain, no LLM call.
 *      - decision === 'miss'/'unknown' → query neurons, call LLM, capture into brain.
 *   3. After LLM reply: trustCapture to teach the brain so future identical queries
 *      can be answered without the LLM.
 *   4. Feedback (E4): accept/reject a captured claim to reinforce or weaken trust.
 */

import { randomUUID } from 'node:crypto';
import Anthropic from '@anthropic-ai/sdk';

/**
 * Normalise a user message into a stable claim key (≤80 chars).
 * @param {string} message
 * @returns {string}
 */
function buildClaimKey(message) {
  return message
    .toLowerCase()
    .replace(/[^\w\s]/g, '')
    .trim()
    .slice(0, 80);
}

/**
 * @param {{ connection: object, anthropicKey: string }} options
 */
export function createChatHandler({ connection, anthropicKey }) {
  const workspaceId = process.env.ANTHROPIC_WORKSPACE_ID;
  const anthropic = new Anthropic({
    apiKey: anthropicKey,
    maxRetries: 0,
    ...(workspaceId ? { defaultHeaders: { 'anthropic-workspace-id': workspaceId } } : {}),
  });

  // In-memory stats
  const stats = { total_turns: 0, brain_answered: 0, llm_answered: 0, llm_only: 0 };

  // claim_key → { id, state, e4_weight }
  const claimIndex = new Map();

  // Lazy reference to BrainClient — set by the server after wireUp
  let brainClient = null;

  function setBrainClient(client) {
    brainClient = client;
  }

  /**
   * Main chat handler. Returns { reply, source, claim_key }.
   * @param {{ message: string, episode_id?: string }} param0
   */
  async function handleChat({ message, episode_id }) {
    // 1. Check trust — use `question` so the brain matches via declared key patterns
    const trustResult = await brainClient.trustAnswer({ subject: 'demo-user', question: message });
    // The brain returns the matched declared key (e.g. 'support.refund') in trustResult.key
    const declaredKey = trustResult.key ?? null;

    if (trustResult.decision === 'trusted' && declaredKey) {
      stats.brain_answered++;
      stats.total_turns++;
      return { reply: trustResult.text, source: 'brain', claim_key: declaredKey };
    }

    // 2. Query neurons for context
    let neuronsText = '';
    let neuronsCount = 0;
    try {
      const queryResult = await brainClient.query({ start: { text: message }, select: 'nodes', limit: 10 });
      const nodes = queryResult?.nodes ?? queryResult?.results ?? [];
      neuronsCount = nodes.length;
      neuronsText = nodes
        .map(n => {
          const props = n.props ?? n.properties ?? {};
          return Object.entries(props).map(([k, v]) => `${k}: ${v}`).join(', ');
        })
        .filter(Boolean)
        .join('\n');
    } catch {
      // Query failure is non-fatal; we proceed with empty context
      neuronsText = '';
      neuronsCount = 0;
    }

    // 3. Call LLM
    const systemPrompt = neuronsText
      ? `You are a support assistant for Neurons Platform. Answer using only the following known facts:\n${neuronsText}\nIf the facts do not cover the question, say so.`
      : 'You are a support assistant for Neurons Platform. Answer the user question as best you can based on general product support knowledge.';

    const response = await anthropic.messages.create({
      model: 'claude-haiku-5-5',
      max_tokens: 500,
      system: systemPrompt,
      messages: [{ role: 'user', content: message }],
    });

    const llmAnswer = response.content.find(b => b.type === 'text')?.text ?? '';

    // 4. Record a support episode
    try {
      const ep = await brainClient.openEpisode('support-demo', { context: {} });
      const epId = ep.id ?? ep.episode_id;
      if (epId) {
        await brainClient.record(epId, 'answered', {
          data: { question: message, answer: llmAnswer },
          idempotencyKey: `${epId}:qa`,
        });
        await brainClient.closeEpisode(epId, 'answered', { idempotencyKey: `${epId}:close` });
      }
    } catch {
      // Episode tracking failure is non-fatal
    }

    // 5. Capture into trust so the brain can answer next time
    // Only capture if the brain matched a declared key for this question
    const captureKey = declaredKey;
    if (captureKey) {
      try {
        const captureResult = await brainClient.trustCapture(captureKey, {
          conditions: {},
          answer: llmAnswer,
          origin: 'model',
          subject: 'demo-seed',
          event_id: randomUUID(),
        });
        const claimId = captureResult?.id ?? captureResult?.claim_id ?? captureResult?.claim?.id;
        if (claimId) {
          claimIndex.set(captureKey, { id: claimId, state: 'captured', e4_weight: 0 });
        }
      } catch {
        // Trust capture failure is non-fatal
      }
    }

    const source = neuronsCount > 0 ? 'llm+brain' : 'llm';
    if (source === 'llm') stats.llm_only++;
    stats.llm_answered++;
    stats.total_turns++;

    return { reply: llmAnswer, source, claim_key: captureKey ?? buildClaimKey(message) };
  }

  /**
   * Submit E4 feedback (accept/reject) for a captured claim.
   * @param {{ claim_key: string, outcome: 'accept'|'reject' }} param0
   */
  async function submitFeedback({ claim_key, outcome }) {
    const entry = claimIndex.get(claim_key);
    if (!entry) throw Object.assign(new Error('Unknown claim key.'), { status: 404, code: 'not_found' });

    const result = await brainClient.trustEvidence(entry.id, {
      kind: 'E4',
      outcome,
      event_id: randomUUID(),
      subject: 'demo-user',
    });

    // Update local state
    const delta = outcome === 'accept' ? 1 : -1;
    claimIndex.set(claim_key, {
      ...entry,
      state: outcome === 'accept' ? 'accepted' : 'rejected',
      e4_weight: entry.e4_weight + delta,
    });

    return result;
  }

  /**
   * Return per-claim trust state, assembled from claimIndex.
   */
  async function getTrustClaims() {
    const claims = [];
    for (const [claim_key, entry] of claimIndex) {
      const progress = Math.min(Math.max(entry.e4_weight, 0) / 3.0, 1.0);
      claims.push({
        claim_key,
        claim_id: entry.id,
        state: entry.state,
        e4_weight: entry.e4_weight,
        evidence_weight: entry.e4_weight,
        progress,
      });
    }
    return claims;
  }

  /**
   * Return aggregate stats.
   */
  function getStats() {
    return { ...stats };
  }

  return { setBrainClient, handleChat, submitFeedback, getTrustClaims, getStats };
}
