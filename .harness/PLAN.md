# Plan

Task type: **document / research** (see the protocol's table). Every verdict must be backed by code that the
reviewer can open; a claim without a `path:line` is not evidence.

## Step 1: Skeleton and method
- What: create `docs/DESIGN_AUDIT.md` with the five required sections, the verdict definitions, the method
  (how each requirement was checked: read the code path, run the relevant test or a probe), and an empty
  requirement table with rows R01–R33.
- Files: `docs/DESIGN_AUDIT.md`
- Verify: `bash .harness/dod.sh` gets past the "file exists" and "headings" checks (still red on verdicts).

## Step 2: Audit R01–R16 (memory, flow, facts vs experience, graph engine)
- What: for each requirement, read the code that implements it, give a verdict, and cite `path:line`
  evidence. Where behaviour is in doubt, run a short probe (e.g. ordering dessert first for R11, checking for
  a COFFEE stage for R10) and record the observed result.
- Files: `docs/DESIGN_AUDIT.md`
- Verify: `grep -cE '^\| R(0[1-9]|1[0-6]) \|' docs/DESIGN_AUDIT.md` = 16; reviewer opens the cited lines.

## Step 3: Audit R17–R33 (persistence, backend parts, AI-NEURON lessons, vision, open questions)
- What: same as step 2. Includes probes for R18 (can the brain be replayed to an earlier time?), R26 (what
  customer text is sent to the LLM and written to disk, e.g. a card number), R27 (anything that stops
  runaway LLM calls or proactive loops) and R30 (which modules import anything outside the standard library).
- Files: `docs/DESIGN_AUDIT.md`
- Verify: `grep -cE '^\| R(1[7-9]|2[0-9]|3[0-3]) \|' docs/DESIGN_AUDIT.md` = 17; reviewer opens the cited lines.

## Step 4: Changes needed, intentional divergences, summary
- What: for every PARTIAL, DIVERGES or MISSING requirement, a proposed code change with files, effort
  (S/M/L) and risk, ordered by priority (safety and privacy first). Record intentional divergences (decisions
  taken in the session, such as the virtual-waiter use case and the optional Anthropic SDK) separately from
  gaps. Write the summary: counts per verdict and the top changes.
- Files: `docs/DESIGN_AUDIT.md`
- Verify: `bash .harness/dod.sh` green except the link check.

## Step 5: Link the audit
- What: link `docs/DESIGN_AUDIT.md` from `README.md` and `docs/DESIGN_VALIDATION.md`.
- Files: `README.md`, `docs/DESIGN_VALIDATION.md`
- Verify: `bash .harness/dod.sh` fully green.

## Final
Reviewer on the full diff against Base: re-checks at least five cited code locations and that each verdict
matches the code; `bash .harness/dod.sh` green.
