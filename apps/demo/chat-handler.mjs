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

// How many thumbs-up on one claim before we admin-approve it in demo mode
const DEMO_APPROVE_AFTER = 3;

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

  // claim_key → { id, state, e4_weight, accept_count, demo_approved }
  // e4_weight and accept_count persist across re-captures of the same key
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
    // Two passes: text-matched nodes + all FAQ-type facts (so the LLM always gets product FAQ data)
    let neuronsText = '';
    let neuronsCount = 0;
    try {
      const [textResult, faqResult] = await Promise.all([
        brainClient.query({ start: { text: message }, select: 'nodes', limit: 10 }).catch(() => null),
        brainClient.query({ start: { type: 'faq' }, select: 'nodes', limit: 20 }).catch(() => null),
      ]);

      const seenIds = new Set();
      const allNodes = [];
      for (const result of [textResult, faqResult]) {
        const nodes = result?.items ?? result?.nodes ?? result?.results ?? [];
        for (const n of nodes) {
          const nid = n.id ?? n.fact_id;
          if (nid && !seenIds.has(nid)) {
            seenIds.add(nid);
            allNodes.push(n);
          }
        }
      }

      neuronsCount = allNodes.length;
      neuronsText = allNodes
        .map(n => {
          const props = n.props ?? n.properties ?? {};
          return Object.entries(props).map(([k, v]) => `${k}: ${v}`).join(', ');
        })
        .filter(Boolean)
        .join('\n');
    } catch {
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
          // Preserve accumulated accept_count and e4_weight across re-captures of the same key
          const existing = claimIndex.get(captureKey) ?? { e4_weight: 0, accept_count: 0, demo_approved: false };
          claimIndex.set(captureKey, {
            id: claimId,
            state: 'captured',
            e4_weight: existing.e4_weight,
            accept_count: existing.accept_count,
            demo_approved: existing.demo_approved,
          });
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
   * After DEMO_APPROVE_AFTER accepts on the same key, also submits admin E5 approve
   * so the claim reaches trusted state within the demo session (risk:high key → E5 alone = trusted).
   * Thumbs-down on a demo_approved claim is silently skipped to prevent withdrawal of the trusted state.
   * @param {{ claim_key: string, outcome: 'accept'|'reject' }} param0
   */
  async function submitFeedback({ claim_key, outcome }) {
    const entry = claimIndex.get(claim_key);
    if (!entry) throw Object.assign(new Error('Unknown claim key.'), { status: 404, code: 'not_found' });

    // Don't submit E4 reject on a demo_approved trusted claim — high-risk keys withdraw on reject
    if (entry.demo_approved && outcome === 'reject') {
      return { skipped: true, reason: 'demo_approved_claim_protected', demo_approved: true };
    }

    const result = await brainClient.trustEvidence(entry.id, {
      kind: 'E4',
      outcome,
      event_id: randomUUID(),
      subject: 'demo-user',
    });

    // Update local weight (E4 via brain token → weight 0.25 per accept)
    const weightDelta = outcome === 'accept' ? 0.25 : -0.25;
    const newAcceptCount = entry.accept_count + (outcome === 'accept' ? 1 : 0);
    const newWeight = Math.max(0, entry.e4_weight + weightDelta);

    let newState = outcome === 'accept' ? 'observed' : 'rejected';
    let demoApproved = entry.demo_approved;

    // Demo-mode: promote to trusted with admin E5 after threshold accepts
    if (outcome === 'accept' && newAcceptCount >= DEMO_APPROVE_AFTER && !entry.demo_approved) {
      try {
        await brainClient.adminTrustEvidence(entry.id, {
          kind: 'E5',
          decision: 'approve',
          event_id: randomUUID(),
          subject: 'demo-user',
        });
        newState = 'trusted';
        demoApproved = true;
      } catch {
        // Admin approve failure is non-fatal — show as accepted
      }
    } else if (demoApproved) {
      newState = 'trusted';
    }

    claimIndex.set(claim_key, {
      ...entry,
      state: newState,
      e4_weight: newWeight,
      accept_count: newAcceptCount,
      demo_approved: demoApproved,
    });

    return { ...result, demo_approved: demoApproved };
  }

  /**
   * Return per-claim trust state, assembled from claimIndex.
   */
  async function getTrustClaims() {
    const claims = [];
    for (const [claim_key, entry] of claimIndex) {
      const progress = Math.min(Math.max(entry.accept_count, 0) / DEMO_APPROVE_AFTER, 1.0);
      claims.push({
        claim_key,
        claim_id: entry.id,
        state: entry.state,
        e4_weight: entry.e4_weight,
        evidence_weight: entry.e4_weight,
        accept_count: entry.accept_count,
        progress,
        demo_approved: entry.demo_approved ?? false,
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
