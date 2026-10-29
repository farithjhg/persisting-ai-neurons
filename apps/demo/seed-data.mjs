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
