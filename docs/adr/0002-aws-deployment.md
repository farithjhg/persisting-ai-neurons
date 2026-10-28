# ADR-0002: Deploying the brain server on AWS, one Fargate container per brain
- Date: 2026-10-18
- Status: Proposed
- Deciders: Farith Heras (project owner, acting tech lead)
- Guardrail rule: ARCH-DEC-01 (BLOCK)

## Context

The project owner asked to "add terraform to deploy the Server on AWS" and for "the best way to share this service".
That is the revisit trigger of [ADR-0001](0001-episode-api-contract.md) "a request to deploy the brain server outside
one machine", and it reopens ADR-0001's accepted standards divergence ("standard library server, files on disk, no
containers").

What the deployment must keep from today's server (`neurons/server.py`, `neurons/store.py`):

- **One writer per brain.** The store appends to `events.jsonl` and replaces `snapshot.json` with fsync and an atomic
  rename, but takes **no file lock**: only the deployment keeps a second process off a brain directory.
- **Tokens from the environment only** (`NEURONS_BRAIN_TOKEN`, `NEURONS_ADMIN_TOKEN`), which must differ; without one,
  every route answers 403.
- **Plain HTTP behind a TLS terminator**, HTTP/1.0 with one response per connection, no CORS, no rate limit of its own
  (`docs/BRAIN_SERVER_DESIGN.md`, `neurons/README.md` "HTTP server").

ADR-0001's library-first amendment already set the direction: a container per brain first, Lambda only after a store
built for it.

## Decision

The Terraform in `infra/terraform` (guide: [DEPLOY_AWS.md](../DEPLOY_AWS.md)):

1. **ECS Fargate, one service per brain** (`for_each` over `brains`): a container per brain with no servers to patch.
2. **Exactly one task**: `desired_count = 1`, minimum healthy 0 %, maximum 100 %, no autoscaling, AZ rebalancing off,
   circuit breaker with rollback. The only one-writer guard there is, since the store has no lock.
3. **One encrypted EFS file system, one access point per brain** (`/brains/<brain>`, uid/gid 10001), IAM-authorized
   and TLS-only, backed up daily by AWS Backup: a durable POSIX directory with fsync and atomic rename, as the store
   needs, that survives task replacement and zone loss.
4. **One internet-facing ALB** with a wildcard ACM certificate, HTTP to HTTPS redirect and one host rule per brain
   (`https://<brain>.<domain>`): TLS termination as the server design expects, and a new brain needs no new
   certificate or load balancer.
5. **Optional AWS WAF** (on by default): per-IP rate limit and the AWS common rule set, since the server has neither.
6. **Per-brain tokens in Secrets Manager**, random and distinct, injected through the task's `secrets` block by an
   execution role that can read only those two secrets; rotation by bumping a generation number.
7. **One ECR repository** with immutable tags, shared by all brains.
8. **A VPC across two zones**, tasks in public subnets with a public IP by default (security group admits only the
   ALB) or in private subnets behind one NAT gateway (`use_nat_gateway`): cost first, privacy when asked for.
9. **State in S3** with SSE-KMS, versioning and `use_lockfile` (Terraform 1.10 or later), created by a separate
   bootstrap stack: the state holds the tokens.

**Health check matcher 401.** The ALB can't send the token and the server checks the token before routing, so
`GET /v1/health` without a token answers 401 when the brain token is set and 403 when it isn't. Matching 401 only
proves the process is up, parses HTTP and has its token; a task with a missing secret is unhealthy.

**Sharing.** One brain per consumer, each with its own URL and tokens, the brain token delivered out of band, the admin
token kept by the brain's owner; IP allow-listing and an internal ALB for private sharing.

## Alternatives considered

- **AWS Lambda.** Rejected, as in ADR-0001: concurrent instances would be concurrent writers, and the ephemeral disk
  can't hold a brain. Waits for a DynamoDB or S3 store with conditional writes.
- **App Runner.** No persistent volume for the brain directory, and its deployments run old and new instances side by
  side: two writers.
- **A single EC2 instance with EBS.** Cheaper (no ALB/WAF floor), but the OS is ours to patch, the volume is bound to
  one zone, and every brain shares one host's failure.
- **EKS.** A cluster's operational weight for what is one process per brain.

## Consequences

- **Deploy downtime.** A deploy stops a brain before starting its replacement: about 1-3 minutes of 503 per brain.
- **No horizontal scale.** A brain is as fast as one Fargate task; more load means a bigger task size, not more tasks.
- **Cost floor.** The ALB, its public addresses, WAF, KMS keys and the hosted zone cost about $40 a month before the
  first brain (roughly $50-55 with one).
- **Tokens in the state.** Mitigated by the encrypted, versioned, access-restricted state bucket; old versions keep
  old tokens until they expire.
- **Backups outlive `forget`** by up to `backup_retention_days`.
- **The one-writer rule rests on ECS settings**, not on a lock: a manual `aws ecs run-task` against a brain's task
  definition, or a second stack pointing at the same access point, could still corrupt a brain.

## Revisit trigger

- A store with conditional writes (DynamoDB, S3) or a file lock in the file store: horizontal scale and zero-downtime
  deploys become possible, and Lambda reopens.
- More than about 20 brains: listener rules, per-brain fixed cost and the one shared file system need another look.
- A request for multi-region or a recovery objective tighter than a daily backup.
