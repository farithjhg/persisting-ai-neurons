# Deploying the brain server on AWS

This guide deploys `python -m neurons.server` on AWS with the Terraform in `infra/terraform`, and explains how to share
a brain with the systems that use it. The decision and the alternatives are recorded in
[adr/0002-aws-deployment.md](adr/0002-aws-deployment.md) (status: proposed).

The short version: every brain is one ECS Fargate service running exactly one container, with its brain directory on
an encrypted EFS access point, its own tokens in Secrets Manager and its own HTTPS host name,
`https://<brain>.<domain>`, behind one shared load balancer. You share a brain by giving a consumer that URL and the
brain token, delivered out of band.

The Terraform was checked offline only (`terraform validate`, `terraform test` with mocked providers, `tflint`, and
a local container smoke test). Run the first `terraform plan` against a sandbox account before production.

## Architecture

```mermaid
flowchart LR
  consumers["Consumer backends (Node.js, Python, ...)"] -->|"HTTPS, Bearer token"| dns["Route 53: brain.domain"]
  dns --> waf["AWS WAF: rate limit, common rules"]
  waf --> alb["Application Load Balancer: TLS, host rules"]
  alb -->|"tutor.domain"| svcA["ECS service tutor: 1 Fargate task"]
  alb -->|"cafe.domain"| svcB["ECS service cafe: 1 Fargate task"]
  svcA --> apA["EFS access point /brains/tutor"]
  svcB --> apB["EFS access point /brains/cafe"]
  apA --> efs[("EFS, KMS encrypted")]
  apB --> efs
  efs --> backup["AWS Backup: daily"]
  secrets["Secrets Manager: 2 tokens per brain"] -.->|"injected at start"| svcA
  secrets -.-> svcB
  ecr["ECR: server image"] -.-> svcA
  ecr -.-> svcB
  svcA -.-> logs["CloudWatch Logs: one group per brain"]
  svcB -.-> logs
  state[("S3 state bucket, KMS")] -.- tf["Terraform"]
```

What gets created:

| Piece | Where | Notes |
|---|---|---|
| State bucket and KMS key | `infra/terraform/bootstrap` | Versioned, SSE-KMS, TLS-only, public access blocked, `prevent_destroy`. Locking with `use_lockfile` (no DynamoDB) |
| VPC in two zones | `modules/network` | Public subnets; with `use_nat_gateway = true`, private subnets and one NAT gateway. Three security groups: ALB, tasks (port 8000 from the ALB only), EFS (NFS from the tasks only) |
| EFS file system | `modules/storage` | Customer-managed KMS key, elastic throughput, TLS-only policy, one access point per brain at `/brains/<brain>` as uid/gid 10001, daily AWS Backup |
| Load balancer | `modules/edge` | Wildcard certificate `*.<domain_name>`, HTTP 301 to HTTPS, TLS 1.2/1.3 policy, unknown hosts get 404. Optional WAF and access logs |
| One brain | `modules/brain_service` | ECS service and task definition, brain and admin tokens plus the trust credentials (connector token, verifier token, report key), execution and task roles scoped to that brain, log group, target group, host rule, DNS record |
| Image repository | `root/ecr.tf` | One repository for all brains, immutable tags, scan on push |

## Prerequisites

- An AWS account you reach through IAM Identity Center (AWS SSO), with a permission set that can create the resources
  above (`AdministratorAccess`, or a narrower set covering VPC, ECS, ECR, EFS, ELB, ACM, Route 53, WAF, Secrets
  Manager, KMS, S3, IAM roles, CloudWatch Logs and Backup). AWS CLI v2 is required for SSO.
- Terraform 1.10 or later (the S3 backend's `use_lockfile` needs it) and podman (or docker).
- A Route 53 public hosted zone, and a domain for the brains inside it, such as `brains.example.com`: brain `tutor` is
  then served at `https://tutor.brains.example.com`. `domain_name` may be the zone's own name or a subdomain of it.

## Step by step

Commands run from the repository root.

0. **Sign in with AWS SSO.** No access keys are configured anywhere: Terraform, its S3 backend and the AWS CLI all
   read the SSO profile's cached session. Create the profile once, then sign in whenever the session expires (the
   permission set's session duration, 1 hour by default; an apply that outlives it fails mid-way, so sign in fresh
   before a long apply).

   ```sh
   aws configure sso --profile neurons-admin   # once: SSO start URL, SSO region, account, permission set, region
   aws sso login --profile neurons-admin
   export AWS_PROFILE=neurons-admin
   aws sts get-caller-identity                 # the Arn shows AWSReservedSSO_<permission set>_...
   ```

   With `AWS_PROFILE` exported, every command below picks the profile up. Alternatively set `aws_profile` in
   `terraform.tfvars` (and `-var aws_profile=...` for the bootstrap), which also writes `profile` into the generated
   `backend.hcl`. Set `allowed_account_ids` too: Terraform then refuses to run against any other account, which
   guards against a session left signed in to the wrong one. Leave `aws_profile` unset in CI, which signs in with
   OIDC instead of a profile.

1. **Create the state bucket** (once per account and region). The bootstrap stack keeps its own state locally in
   `infra/terraform/bootstrap/terraform.tfstate` (gitignored, no secrets in it): keep that file somewhere safe.

   ```sh
   terraform -chdir=infra/terraform/bootstrap init
   terraform -chdir=infra/terraform/bootstrap apply -var aws_region=us-east-1 \
     -var 'allowed_account_ids=["123456789012"]'
   ```

2. **Point the main stack at it.** `backend.hcl` is gitignored; `backend.hcl.example` shows its shape.

   ```sh
   terraform -chdir=infra/terraform/bootstrap output -raw backend_hcl > infra/terraform/root/backend.hcl
   terraform -chdir=infra/terraform/root init -backend-config=backend.hcl
   ```

3. **Describe your brains and apply once, without an image.** Copy the example and set `domain_name`,
   `hosted_zone_id` and `brains`. Leave `image_tag` unset: the services are created with 0 tasks, because the
   repository has no image yet.

   ```sh
   cp infra/terraform/root/terraform.tfvars.example infra/terraform/root/terraform.tfvars
   terraform -chdir=infra/terraform/root apply
   ```

   The certificate validation waits for DNS; the first apply takes about 5-10 minutes.

4. **Build and push the image.** The tag is a version (the repository is immutable, `latest` is refused).

   ```sh
   REPO=$(terraform -chdir=infra/terraform/root output -raw ecr_repository_url)
   aws ecr get-login-password --region us-east-1 | podman login --username AWS --password-stdin "${REPO%%/*}"
   podman build --platform linux/amd64 -t "$REPO:0.3.0" .
   podman push "$REPO:0.3.0"
   ```

5. **Run it.** Set `image_tag = "0.3.0"` in `terraform.tfvars` and apply again: each service goes to 1 task.

   ```sh
   terraform -chdir=infra/terraform/root apply
   terraform -chdir=infra/terraform/root output brain_urls
   ```

6. **Read the tokens.** Terraform outputs only the secret ARNs (`brain_token_secret_arns`,
   `admin_token_secret_arns`); the secrets are named `<project>-<environment>/<brain>/brain-token` and
   `.../admin-token`. Reading one prints it to your terminal, so don't do this in a recorded session, and keep it
   out of shell history (a leading space with `HISTCONTROL=ignorespace`, or read it into a variable).

   An episode brain also has the trust layer's credentials (`trust_secret_arns`): `.../connector-token`
   (`NEURONS_CONNECTOR_TOKEN`, source-of-record reads, E2), `.../verifier-token` (`NEURONS_VERIFIER_TOKEN`, grounding
   and verification, E1/E3) and `.../report-key` (`NEURONS_REPORT_KEY`, signs the reports that let a caller's outcome
   weigh more than 0.25). Give each only to the system that plays that role; set `trust_credentials = false` on a
   brain that does not use them (those routes then answer 403), and bump `trust_token_generation` to rotate all three.

   ```sh
   aws secretsmanager get-secret-value --secret-id neurons-prod/tutor/brain-token --query SecretString --output text
   ```

7. **Smoke test.** The health route needs no token. The brain's status route without a token answers 401: that is
   what the load balancer's health check expects (a 403 would mean the task has no token). With the token it answers
   200.

   ```sh
   TOKEN=$(aws secretsmanager get-secret-value --secret-id neurons-prod/tutor/brain-token --query SecretString --output text)
   curl -s https://tutor.brains.example.com/v1/health                                                                   # {"ok": true}
   curl -s -o /dev/null -w '%{http_code}\n' https://tutor.brains.example.com/v1/brains/tutor                             # 401
   curl -s -H "Authorization: Bearer $TOKEN" https://tutor.brains.example.com/v1/brains/tutor
   ```

No Python change was needed: the server already takes its tokens only from `NEURONS_BRAIN_TOKEN` and
`NEURONS_ADMIN_TOKEN`, which ECS injects from Secrets Manager.

## A consult brain for a host (ai-waiter-pro)

A host such as ai-waiter-pro does not call the episode API: it calls the waiter consult edge (`POST /consult`,
`/consult/learn`, `/consult/answers`, `/consult/forget`, `GET /consult/metrics`), served by `waiter_brain.server`
from its own image, `Dockerfile.consult`. Declare it as a brain with `kind = "consult"`. It shares the cluster, load
balancer, file system and backups with the episode brains, and differs in four ways:

- **One token**, the consult token (`WAITER_CONSULT_TOKEN`, secret `<project>-<environment>/<brain>/consult-token`),
  listed in `brain_token_secret_arns`. There is no admin token.
- **Only `/consult` and `/consult/*` are routed.** The waiter server's other routes (the floor waiter's `/visits` and
  `/t/...`, which take no token, `/admin`, `/staff`) answer the load balancer's 404.
- **The menu is never in the image.** The image holds code only. The brain's `menu` is the path of the host's menu
  export on your machine (keep it in `deploy/menus/`, gitignored). Terraform uploads it to a private S3 bucket
  (`menus.tf`, the state keeps only its hash), and a short-lived `menu` container in the task copies it onto the
  brain's volume before the server starts. Only that brain's task role may read its object. A changed file uploads
  and restarts the brain on the next apply; no new image is needed.
- **Its health check** is `GET /consult/metrics` without a token, which answers 401.

The consult session is built in memory from the menu at startup. The EFS access point holds what must survive a
restart: the answers learned from the host (`consult-answers.jsonl`), the copied menu and the floor waiter's own brain
(`waiter/`). Visits in flight are lost on restart, as when run locally. The server runs with `--nlu rules` and no
Anthropic key: a MISS the host does not resolve itself (`"resolve": false`) is answered by the model-free fallback.

### Without a domain (CloudFront)

Leave `domain_name` and `hosted_zone_id` unset when the account has no Route 53 hosted zone. Then:

- the load balancer is **internal** (private subnets, no public address) and listens on HTTP 80 only;
- each brain gets its own **CloudFront distribution**, `https://<id>.cloudfront.net` (in `brain_urls`), with
  CloudFront's certificate. Viewers must use HTTPS (`https-only`);
- CloudFront reaches the load balancer through a **CloudFront VPC origin**: the hop from CloudFront to the load balancer
  stays inside AWS's network, and the load balancer admits only CloudFront's origin-facing prefix list. The
  distribution adds `X-Neurons-Brain: <brain>`, which the listener rule routes on;
- nothing is cached: the cache policy has a 0 s default TTL and exists so CloudFront forwards `Authorization`;
- the tasks stay in public subnets with a public IP (no NAT gateway), reachable only from the load balancer;
- `allowed_ingress_cidrs` can't be narrowed (only CloudFront reaches the load balancer), and WAF's per-IP rate limit
  counts the viewer address CloudFront puts in `X-Forwarded-For`. A client can forge the first entry of that header,
  so treat the rate limit as a guard against accidents, not abuse.

A new distribution takes about 5-15 minutes to deploy, and as long to delete.

### Deploying the POC

The POC runs in one account and region with everything in Terraform and its state in S3, so `terraform destroy`
removes all of it at the end (see **Ending the POC** below). Commands run from the repository root, in Git Bash or
another POSIX shell.

1. **Sign in** (`aws sso login --profile <profile>`), then create the state bucket with the POC's environment name and
   `force_destroy`, so the bucket can go at the very end:

   ```sh
   terraform -chdir=infra/terraform/bootstrap init
   terraform -chdir=infra/terraform/bootstrap apply -var aws_region=eu-central-1 -var aws_profile=<profile> \
     -var 'allowed_account_ids=["<account id>"]' -var environment=poc -var force_destroy=true
   terraform -chdir=infra/terraform/bootstrap output -raw backend_hcl > infra/terraform/root/backend.hcl
   terraform -chdir=infra/terraform/root init -backend-config=backend.hcl
   ```

   The bootstrap stack keeps its own state locally (`infra/terraform/bootstrap/terraform.tfstate`, gitignored):
   keep that file until the POC is torn down.

2. **Describe the POC** in `infra/terraform/root/terraform.tfvars`:

   ```hcl
   aws_region          = "eu-central-1"
   aws_profile         = "<profile>"
   allowed_account_ids = ["<account id>"]
   environment         = "poc"
   force_destroy       = true   # destroy removes images, recovery points, menus; secrets at once
   brains = {
     nano = { priority = 20, kind = "consult", menu = "../../../deploy/menus/menu-restaurant-1.neurons.json" }
   }
   ```

   Copy the host's menu into `deploy/menus/` first (`deploy/menus/README.md`), then apply once without an image:

   ```sh
   terraform -chdir=infra/terraform/root apply
   ```

3. **Build and push the consult image** (code only):

   ```sh
   REPO=$(terraform -chdir=infra/terraform/root output -raw consult_ecr_repository_url)
   aws ecr get-login-password --region eu-central-1 | podman login --username AWS --password-stdin "${REPO%%/*}"
   podman build --platform linux/amd64 -f Dockerfile.consult -t "$REPO:0.3.0-r1" .
   podman push "$REPO:0.3.0-r1"
   ```

4. **Run it:** set `consult_image_tag = "0.3.0-r1"` and apply again. The task's `menu` container logs to the brain's
   log group under the `menu/` prefix; the server under `server/`.

5. **Smoke test** (`URL` from `terraform output brain_urls`):

   ```sh
   URL=$(terraform -chdir=infra/terraform/root output -json brain_urls | python -c "import sys,json;print(json.load(sys.stdin)['nano'])")
   TOKEN=$(aws secretsmanager get-secret-value --secret-id neurons-poc/nano/consult-token --query SecretString --output text)
   curl -s -o /dev/null -w '%{http_code}\n' "$URL/consult/metrics"                       # 401
   curl -s -H "Authorization: Bearer $TOKEN" "$URL/consult/metrics"                     # metrics JSON
   curl -s -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
     -d '{"message": "Does the Guatita contain peanuts?", "resolve": false}' "$URL/consult"
   curl -s -o /dev/null -w '%{http_code}\n' "$URL/visits"                                 # 404
   ```

6. **Point the host at it.** In ai-waiter-pro's server environment (never the browser):
   `NEURONS_CONSULT_URL=<URL>` and `NEURONS_CONSULT_TOKEN=<the consult token>`. Then run its
   `scripts/neurons/demo-shift.ps1` as described in its `DEMO.md`.

## A console brain: try a brain without an application

A brain of `kind = "console"` runs the [Brain Console](../apps/console/README.md) (`Dockerfile.console`) next to its
own episode server, in one task. In the browser you import a JSON knowledge seed (facts, relationships, rules, learning
signals), chat with the brain through the console's deterministic chatbot, and call any of the 41 API operations from
the explorer, trust included. The chatbot records its answers in the trust layer: each answer becomes a claim, an
accepted or rejected answer a customer outcome, and the inspector shows the claim's state and the evidence it still
needs. The console holds every credential but the report key, so the explorer can also submit grounding (E1) and
source-of-record reads (E2). The console's own DEMO workflows (returns, waiter) run too, on disposable brains inside the task.

The console is a local, single-user tool with no login: it listens on `127.0.0.1` only and refuses any other `Host`.
So a console brain is **private**: no target group, listener rule, DNS name or CloudFront distribution, and no
public URL (`brain_urls` shows `null`; its `priority` is unused). You reach it through an **SSM port-forwarding
tunnel** (ECS Exec): only someone who can sign in to the AWS account can open it. Its knowledge lives on the brain's
own EFS access point and is backed up like any other brain; the console's conversations are in memory and reset on
restart. It needs no model key: the chat answers from the brain's facts and ranking only.

1. **Declare it** next to the others in `terraform.tfvars`, and apply (it waits at 0 tasks until both images exist):

   ```hcl
   brains = {
     nano = { priority = 20, kind = "consult", menu = "../../../deploy/menus/menu-restaurant-1.neurons.json" }
     lab  = { priority = 30, kind = "console" }
   }
   ```

2. **Push both images**: the episode server (`Dockerfile`) and the console (`Dockerfile.console`).

   ```sh
   SERVER=$(terraform -chdir=infra/terraform/root output -raw ecr_repository_url)
   CONSOLE=$(terraform -chdir=infra/terraform/root output -raw console_ecr_repository_url)
   aws ecr get-login-password --region eu-central-1 | podman login --username AWS --password-stdin "${SERVER%%/*}"
   podman build --platform linux/amd64 -t "$SERVER:0.3.0" . && podman push "$SERVER:0.3.0"
   podman build --platform linux/amd64 -f Dockerfile.console -t "$CONSOLE:0.1.0" . && podman push "$CONSOLE:0.1.0"
   ```

3. **Run it:** set `image_tag = "0.3.0"` and `console_image_tag = "0.1.0"`, and apply. (`image_tag` also starts any
   other episode brain you have declared.)

4. **Open it** (needs the AWS CLI's Session Manager plugin), then browse to <http://localhost:5173>:

   ```powershell
   powershell -ExecutionPolicy Bypass -File deploy/open-console.ps1 -Brain lab -AwsProfile <profile>
   ```

   The local port must stay 5173: the console checks that the `Host` is `localhost:5173`. Keep the window open while
   you work; Ctrl+C closes the tunnel.

5. **Use it:** in **Knowledge / Import**, paste or upload a seed (start from
   [support.seed.json](../apps/console/public/examples/support.seed.json); the format is
   [seed.schema.json](../apps/console/public/contracts/seed.schema.json)), preview, then import. In **Chat**, ask a
   question that matches the seed's facts, give feedback, and watch the learned weights change on the next
   conversation. The import replaces properties of existing facts only after you approve it; nothing deletes facts.

## Operations

**Adding a brain.** Add an entry to `brains` with a priority no other brain uses, and apply. The wildcard certificate
already covers the new host name; the new brain gets its own access point, tokens, service and DNS record.

```hcl
brains = {
  tutor = { priority = 10 }
  cafe  = { priority = 20, cpu = 512, memory = 1024 }
}
```

Brain names are DNS labels (lowercase letters, digits, `-`) and `<project>-<environment>-<brain>` must fit in 32
characters. Never change a brain's priority or name once it is in use: a new name is a new, empty brain.

**Deploying a new version.** Push the image under a new tag, set `image_tag`, apply. Each brain is stopped before its
new task starts (`deployment_minimum_healthy_percent = 0`, `deployment_maximum_percent = 100`), so a deploy costs
about 1-3 minutes during which that brain answers 503. That is deliberate: two tasks writing one brain directory
would corrupt it. The consumers' clients should retry 503 (the TypeScript client does). For the same reason the
service never autoscales and ECS zone rebalancing is off. A failed deploy rolls back.

**The brain's file lock on EFS.** `open_brain` takes an exclusive advisory lock on `brain.lock` in the brain directory
(`fcntl.flock`; on NFS, Linux emulates it with a whole-file POSIX lock) and a second opener exits with status 2 and
one line naming the directory. This phase tested it only on a local Windows disk (the `msvcrt` lock, holders killed
with TerminateProcess); the Linux `fcntl.flock` path that a task uses has not been run yet, locally or on EFS.
UNVERIFIED on EFS: that the advisory lock refuses a second ECS task on the same access point, and how long the lock of
a task that died without closing (host or network loss, not process death) survives before the NFS lease expires. With
`deployment_minimum_healthy_percent = 0` a replacement task could start while that lease is still held, exit, and
count against the deployment circuit breaker. Keep the one-task deployment settings above until this is checked. The
deployed check: open the brain from a running task; try a second open with `python -m neurons.server --brain <dir>
--port 0` (or `python -m neurons.mcp --brain <dir>`) from `aws ecs execute-command` in the same task and from a second
task (both must exit 2 naming the directory); then stop the first task with SIGKILL and time how long it takes until a
new task opens the brain.

**Rotating a token.** Bump that brain's `token_generation` (or `admin_token_generation`) and apply. Terraform writes a
new random token as a new secret version and redeploys the brain (a token change is a trigger of the service), so
the old token stops working within the deploy's 1-3 minutes. Deliver the new token to the consumer. Rotation is also
how you revoke a consumer.

**Logs.** Each brain logs to `/<project>-<environment>/<brain>`: one JSON line per request (`brain`, `episode`, `op`,
`status`, `ms`, `replayed`), never a body, data or token. Each health check adds an `op=brain status=401` line.
Tracebacks from `neurons.errors` can hold request data, so the log group is as private as the brain itself.

**Restoring a brain from backup.** AWS Backup takes a daily recovery point of the whole file system and keeps it
`backup_retention_days` (35) days. To restore one brain:

1. Stop it: `aws ecs update-service --cluster neurons-prod --service tutor --desired-count 0`.
2. Find a recovery point: `aws backup list-recovery-points-by-backup-vault --backup-vault-name neurons-prod-brains`.
3. Restore the brain's directory into the same file system:

   ```sh
   aws backup start-restore-job --recovery-point-arn <arn> --resource-type EFS \
     --iam-role-arn arn:aws:iam::<account>:role/neurons-prod-backup \
     --metadata '{"file-system-id":"<efs_file_system_id>","newFileSystem":"false","Encrypted":"true","PerformanceMode":"generalPurpose","ItemsToRestore":"[\"/brains/tutor\"]"}'
   ```

   `aws backup get-recovery-point-restore-metadata --backup-vault-name neurons-prod-brains --recovery-point-arn <arn>`
   lists the metadata keys the recovery point expects (add `KmsKeyId` or `CreationToken` if it shows them). AWS Backup
   writes the directory under `/aws-backup-restore_<timestamp>/brains/tutor` at the file system's root.
4. Copy it into place from a temporary EC2 instance (Amazon Linux, SSM-managed, no SSH) in one of `task_subnet_ids`
   with `tasks_security_group_id`, and an instance role allowed `elasticfilesystem:ClientMount`, `ClientWrite` and
   `ClientRootAccess` on the file system:

   ```sh
   sudo dnf install -y amazon-efs-utils && sudo mkdir -p /mnt/efs
   sudo mount -t efs -o tls,iam <efs_file_system_id>:/ /mnt/efs
   sudo rsync -a --delete /mnt/efs/aws-backup-restore_<timestamp>/brains/tutor/ /mnt/efs/brains/tutor/
   sudo chown -R 10001:10001 /mnt/efs/brains/tutor && sudo rm -rf /mnt/efs/aws-backup-restore_<timestamp>
   ```

5. Terminate the instance and run `terraform -chdir=infra/terraform/root apply`: the service goes back to 1 task.

**Removing a brain.** Delete its entry and apply. Its service, tokens, DNS record and access point go; its directory
stays on EFS under `/brains/<brain>` until you delete it (step 4's instance), and its data stays in the backups until
they expire.

## Privacy and security notes

- **The state holds the tokens** (as any Terraform-generated secret does). The state bucket is KMS-encrypted,
  versioned, TLS-only and closed to the public; restrict who can read it as you would the tokens. Old state versions
  keep old tokens until `noncurrent_version_retention_days` (90) expire them.
- **Forgetting.** A brain's `forget` reaches the backups only when the last recovery point taken before it expires,
  after `backup_retention_days`.
- **Logs** never contain tokens or bodies, but `neurons.errors` tracebacks can contain request data, and ALB access
  logs (`enable_alb_access_logs`, off by default) contain paths and query strings, such as an episode list filtered by
  `props.<key>=value`.
- **At rest and in transit.** The brain directory is on KMS-encrypted EFS mounted over TLS; consumers reach the load
  balancer over TLS 1.2 or 1.3 only. The ALB to task hop is plain HTTP inside the VPC, restricted by security groups.
- **Least privilege.** Each brain's execution role can pull the one image repository, read its own two secrets and
  write its own log group; its task role can mount the file system through its own access point only. The task has
  no ECS Exec.

## Rough monthly cost

Approximate, us-east-1, on-demand, one brain with the defaults (no NAT gateway, WAF on); check the
[AWS Pricing Calculator](https://calculator.aws/) for your region and traffic.

| Item | About |
|---|---|
| Fargate, 0.25 vCPU and 0.5 GB, always on | $9 per brain |
| Public IPv4 addresses (the task's when NAT is off, plus the ALB's two) | $3.65 per address |
| Application Load Balancer, hourly plus light LCU use | $22 |
| EFS, elastic throughput | $0.30 per GB-month plus I/O |
| AWS Backup of EFS | $0.05 per GB-month |
| WAF: web ACL, two rules, requests | $7 ($5 + $1 per rule + $0.60 per million requests) |
| Secrets Manager | $0.80 per brain |
| KMS keys (state, EFS) | $1 per key |
| Route 53 hosted zone (with a domain) | $0.50 |
| Console brain: two containers in one 0.5 vCPU / 1 GB task (set `cpu = 512, memory = 1024`), plus its public IP | about $24 |
| CloudFront (without a domain; the internal ALB then has no public addresses) | about $0 at POC traffic (free tier: 1 TB and 10 million requests a month) |
| NAT gateway, only with `use_nat_gateway = true` | $33 plus $0.045 per GB |

One brain without a NAT gateway comes to roughly $50-55 a month; each additional brain adds about $14 (Fargate, its
public IP, its secrets).

## Teardown

```sh
terraform -chdir=infra/terraform/root destroy
```

- Without `force_destroy`, delete the images in the ECR repositories first (`aws ecr batch-delete-image`), and the
  recovery points in the backup vault (`aws backup delete-recovery-point`): AWS refuses to delete a non-empty
  repository or vault. The menus bucket must be emptied too.
- Deleting the EFS file system deletes every brain. It can't be undone; restore from a recovery point first if you
  need the data elsewhere.
- The token secrets enter their `secret_recovery_window_days` (7) recovery window before they are gone.
- The state bucket refuses deletion while it holds state: once the main stack is destroyed, empty it by hand, or
  apply the bootstrap stack with `force_destroy = true`, then `terraform -chdir=infra/terraform/bootstrap destroy`.

### Ending the POC

With `force_destroy = true` in both stacks (as in **Deploying the POC**), two commands remove everything:

```sh
terraform -chdir=infra/terraform/root destroy
terraform -chdir=infra/terraform/bootstrap destroy -var aws_region=eu-central-1 -var aws_profile=<profile> \
  -var 'allowed_account_ids=["<account id>"]' -var environment=poc -var force_destroy=true
```

The first removes the brains with their volume, backups, images, menus, secrets (at once), logs, CloudFront
distributions (several minutes each), load balancer and VPC. The second removes the state bucket with every state
version. Both KMS keys are then scheduled for deletion after 7 days (AWS's minimum; a key pending deletion costs
nothing).

Check that nothing is left: every resource carries the `project` and `environment` tags.

```sh
aws resourcegroupstaggingapi get-resources --region eu-central-1 \
  --tag-filters Key=project,Values=neurons Key=environment,Values=poc --query 'ResourceTagMappingList[].ResourceARN'
aws resourcegroupstaggingapi get-resources --region us-east-1 \
  --tag-filters Key=project,Values=neurons Key=environment,Values=poc --query 'ResourceTagMappingList[].ResourceARN'
```

The tagging API can list a deleted resource for a while; anything still listed after an hour, other than the two KMS
keys pending deletion, was left behind. CloudFront is global and shows up under `us-east-1`.

## Sharing the service

The recommended way to share the brain server is **one brain per consumer** (a tenant, a use case, an environment),
each with its own URL and its own tokens, all behind the one load balancer:

- **What a consumer gets.** The base URL `https://<brain>.<domain>` and the brain token. The API path is unchanged:
  `/v1/brains/<brain>/...`. Brains share nothing but the load balancer and the file system, and each task can mount only
  its own access point, so one consumer's brain token opens nothing of another's.
- **Deliver the token out of band.** Put it straight into the consumer's own secret store (their Secrets Manager,
  Vault, a password manager share) or send a one-time link. Never in chat, email, tickets or a repository.
- **The admin token** stays with whoever owns the brain's facts, constraints and signals. Give it to a consumer only
  if that consumer seeds and governs its own brain.
- **Clients.** Node.js backends use [clients/typescript](../clients/typescript/README.md):

  ```ts
  const brain = new BrainClient({ baseUrl: "https://tutor.brains.example.com", brain: "tutor", token: process.env.NEURONS_BRAIN_TOKEN! });
  ```

  Python services call the HTTP API with `urllib.request` (or any HTTP client), as in the example in
  [neurons/README.md](../neurons/README.md#http-server); `neurons` has no Python HTTP client. Installing `neurons` from
  the git tag embeds a brain in-process instead: an alternative to the shared service, not a client of it.
- **Server to server only.** The server sends no CORS headers and the token is a long-lived bearer secret, so a
  browser or mobile app never calls a brain directly: it calls its own backend, which holds the token.
- **Rate limiting.** WAF blocks a client IP above `waf_rate_limit` requests per 5 minutes (default 1000). Raise it for a
  busy consumer behind one NAT address; a blocked request gets a 403 from WAF, not from the server. The AWS common rule
  set runs too, with its 8 KB body rule only counting (the server accepts 64 KB bodies); if it blocks a legitimate
  request, find the rule in the web ACL's sampled requests and add a `rule_action_override` for it in
  `modules/edge/waf.tf`.
- **Allow-listing.** Set `allowed_ingress_cidrs` to the consumers' egress addresses to close the load balancer to
  everyone else.
- **Private sharing.** For consumers inside AWS or on your network, set `internal_alb = true` and
  `use_nat_gateway = true`: the load balancer has no public address and is reached over VPC peering, Transit Gateway or
  a VPN. The host names still resolve publicly to private addresses, and the certificate still validates.
- **Revoking.** Rotate the brain's token (above); every consumer of that brain needs the new one.
