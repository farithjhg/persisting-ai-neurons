/**
 * seed-data.mjs — product support scenario seed data.
 */

export const DEMO_SEED = {
  facts: [
    {
      id: 'product:neurons-platform',
      type: 'product',
      props: { name: 'Neurons Platform', category: 'AI infrastructure' },
    },
    {
      id: 'feature:trust-core',
      type: 'feature',
      props: { name: 'Trust Core', status: 'beta' },
    },
    {
      id: 'feature:episode-api',
      type: 'feature',
      props: { name: 'Episode API', status: 'stable' },
    },
    {
      id: 'feature:constraint-engine',
      type: 'feature',
      props: { name: 'Constraint Engine', status: 'stable' },
    },
    {
      id: 'plan:starter',
      type: 'plan',
      props: { name: 'Starter', price_usd: 0, max_brains: 1 },
    },
    {
      id: 'plan:pro',
      type: 'plan',
      props: { name: 'Pro', price_usd: 49, max_brains: 10 },
    },
    {
      id: 'plan:enterprise',
      type: 'plan',
      props: { name: 'Enterprise', price_usd: 299, max_brains: 100, requires_contract: true },
    },
    {
      id: 'support:faq-refunds',
      type: 'faq',
      props: {
        question: 'Can I get a refund?',
        answer: 'Refunds are available within 30 days of purchase. No refunds after 30 days.',
      },
    },
    {
      id: 'support:faq-upgrade',
      type: 'faq',
      props: {
        question: 'How do I upgrade?',
        answer: 'Upgrade from the billing page in your dashboard. Changes take effect immediately.',
      },
    },
  ],

  synapses: [
    { src: 'product:neurons-platform', rel: 'includes', dst: 'feature:trust-core' },
    { src: 'product:neurons-platform', rel: 'includes', dst: 'feature:episode-api' },
    { src: 'product:neurons-platform', rel: 'includes', dst: 'feature:constraint-engine' },
    { src: 'product:neurons-platform', rel: 'offers', dst: 'plan:starter' },
    { src: 'product:neurons-platform', rel: 'offers', dst: 'plan:pro' },
    { src: 'product:neurons-platform', rel: 'offers', dst: 'plan:enterprise' },
  ],

  constraints: [
    {
      id: 'constraint:no-refund-after-30d',
      shape: 'path_hits_record',
      paths: [['refund_request']],
      record: 'refund_event',
      owner: 'usecase:support-demo',
      engine: 'constraint/v1',
      on_fail: 'refuse',
    },
    {
      id: 'constraint:enterprise-requires-contract',
      shape: 'membership',
      owner: 'usecase:support-demo',
      engine: 'constraint/v1',
      on_fail: 'confirm',
    },
    {
      id: 'constraint:starter-single-brain',
      shape: 'compare',
      owner: 'usecase:support-demo',
      engine: 'constraint/v1',
      on_fail: 'drop',
    },
  ],

  signals: [],
};

/**
 * KNOWLEDGE_TEMPLATE — empty knowledge document users can fill in.
 * Served at GET /api/brain/template.
 */
export const KNOWLEDGE_TEMPLATE = {
  domain: 'your-domain',
  facts: [
    {
      id: 'product:example',
      type: 'product',
      name: 'Example Product',
      description: 'A short description of your product.',
      props: { category: 'software' },
    },
    {
      id: 'feature:example',
      type: 'feature',
      name: 'Example Feature',
      description: 'A key feature of your product.',
      props: { status: 'stable' },
    },
    {
      id: 'plan:example',
      type: 'plan',
      name: 'Example Plan',
      description: 'A pricing or service tier.',
      props: { price_usd: 0, max_brains: 1 },
    },
    {
      id: 'support:faq-example',
      type: 'faq',
      name: 'Example FAQ',
      description: 'A frequently asked question.',
      props: {
        question: 'How do I get started?',
        answer: 'Sign up at our website and follow the onboarding guide.',
      },
    },
  ],
  relationships: [
    { from: 'product:example', rel: 'includes', to: 'feature:example' },
    { from: 'product:example', rel: 'offers', to: 'plan:example' },
  ],
  // Rules are OPTIONAL. A rule is a hard gate (constraint), not descriptive text —
  // put descriptive policy in an faq fact instead. Every rule needs a `check` plus
  // the operands that check requires; a `check` with no operands will be rejected.
  //
  // Supported checks and their required operands:
  //   membership: { values, allowed, expect: "in" | "not_in" }
  //   compare:    { left, op: "=" | "!=" | "<" | "<=" | ">" | ">=", right }
  //   count:      { set, min?, max? }
  //   required:   { ref }
  //   path:       { paths: [[rel,...],...], against, expect: "absent" | "present" | "all_in" }
  //   scope:      { a, b, keys: [...] }
  //
  // Example below: an enterprise plan may only be offered after a contract is signed.
  rules: [
    {
      id: 'constraint:enterprise-requires-contract',
      name: 'Enterprise requires a signed contract',
      description: 'Only offer the enterprise plan when a signed contract is on record.',
      check: 'membership',
      values: 'subject.props.requires_contract',
      allowed: [false],
      expect: 'in',
      on_fail: 'confirm',
    },
  ],
};

export const DEMO_TRUST_KEYS = [
  {
    key: 'support.refund',
    fields: [],
    risk: 'high',
    patterns: ['can i get a refund', 'refund policy', 'money back'],
    template: 'Refund policy: {answer}',
  },
  {
    key: 'support.upgrade',
    fields: [],
    risk: 'high',
    patterns: ['how do i upgrade', 'upgrade plan', 'change my plan'],
    template: 'Upgrade instructions: {answer}',
  },
];
