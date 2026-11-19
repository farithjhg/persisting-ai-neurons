-- P1 round: is "tickets come back" a real number or smoke? For Athena (Trino SQL).
-- See docs/PROBLEM_CANDIDATES.md section 5 for the decision rules, which are fixed
-- before any of these queries is run.
--
-- Run each query once and paste back the result grid. Every query returns counts,
-- averages or column names only, except R4, which returns ticket ids for the owner to
-- open in Zendesk: do NOT paste R4's ids anywhere, paste only the tally.
--
-- Same table, filters and column names as docs/queries/final_round.sql (Q1), which ran.
-- If a query fails on a column name or a type, paste the error text only.
--
-- Definitions used below (fixed in PROBLEM_CANDIDATES.md section 5):
--   matched    the old Q1 follow-up: same requester email, same subject (RE:/FW: removed,
--              not blank), a new ticket within 14 days
--   generic    subject shorter than 5 characters, or used by 20 or more distinct requesters
--   shared     requester email with 60 or more tickets in the pool, or a role address
--              (support@, info@, contact@, sav@, ...)
--   duplicate  the next ticket was created less than 24 hours after the first
--   clean      matched, and not generic, not shared, not duplicate

-- ---------------------------------------------------------------------------
-- R0. Does Zendesk already link a follow-up to the ticket it came from?
--     Column names only. Information: if such a column exists, say so; the
--     "invisible" half of P1 is then checked against it in a later step.
-- ---------------------------------------------------------------------------
SELECT column_name, data_type
FROM information_schema.columns
WHERE table_schema = 'nxl_zendesk_gold_dev'
  AND table_name = 'gold_support_zendesk_ticket_summary'
  AND (column_name LIKE '%via%' OR column_name LIKE '%follow%'
       OR column_name LIKE '%source%' OR column_name LIKE '%channel%'
       OR column_name LIKE '%solved%' OR column_name LIKE '%resolution%')
ORDER BY column_name;

-- ---------------------------------------------------------------------------
-- R1. Are the matched follow-ups mostly generic subjects or same-day duplicates?
--     Rule S1: generic >= 50 percent of matched means the 20.9 percent was mostly smoke.
-- ---------------------------------------------------------------------------
WITH t AS (
  SELECT * FROM (
    SELECT s.*, row_number() OVER (PARTITION BY ticket_id ORDER BY snapshot_date DESC) AS rn
    FROM gold_support_zendesk_ticket_summary s
  ) WHERE rn = 1
),
pool AS (
  SELECT ticket_id, status,
         CAST(created_at AS timestamp) AS created_ts,
         nullif(lower(trim(requester_email)), '') AS requester,
         regexp_replace(lower(trim(coalesce(subject, ''))), '^((re|tr|fw|fwd|aw):\s*)+', '') AS subj
  FROM t
  WHERE CAST(created_at AS timestamp) >= TIMESTAMP '2026-05-29 00:00:00'
    AND strpos(coalesce(tags, ''), 'closed_by_merge') = 0
),
subj_stats AS (
  SELECT subj, count(DISTINCT requester) AS subj_requesters FROM pool GROUP BY subj
),
f AS (
  SELECT p.*, s.subj_requesters,
         lead(p.created_ts) OVER (PARTITION BY p.requester, p.subj ORDER BY p.created_ts, p.ticket_id) AS next_ts
  FROM pool p LEFT JOIN subj_stats s ON s.subj = p.subj
),
m AS (
  SELECT * FROM f
  WHERE created_ts < TIMESTAMP '2026-10-29 00:00:00'
    AND lower(status) IN ('solved', 'closed')
    AND requester IS NOT NULL AND subj <> ''
    AND next_ts <= created_ts + INTERVAL '14' DAY
)
SELECT
  count(*)                                                          AS matched,
  sum(CASE WHEN length(subj) < 5 THEN 1 ELSE 0 END)                 AS subject_under_5_chars,
  sum(CASE WHEN subj_requesters >= 5 THEN 1 ELSE 0 END)             AS subject_used_by_5plus_requesters,
  sum(CASE WHEN subj_requesters >= 20 THEN 1 ELSE 0 END)            AS subject_used_by_20plus_requesters,
  sum(CASE WHEN subj_requesters >= 100 THEN 1 ELSE 0 END)           AS subject_used_by_100plus_requesters,
  sum(CASE WHEN length(subj) < 5 OR subj_requesters >= 20 THEN 1 ELSE 0 END) AS generic,
  sum(CASE WHEN next_ts < created_ts + INTERVAL '1' DAY THEN 1 ELSE 0 END)   AS next_within_24h,
  sum(CASE WHEN next_ts < created_ts + INTERVAL '1' HOUR THEN 1 ELSE 0 END)  AS next_within_1h
FROM m;

-- Optional, for the owner's eyes only (do NOT paste the subjects): the 20 most common
-- subjects among matched follow-ups. Report back only how many of the 20 are templates
-- or generic wording. Replace the final SELECT of R1 with:
--   SELECT subj, count(*) AS n, max(subj_requesters) AS requesters
--   FROM m GROUP BY subj ORDER BY n DESC LIMIT 20;

-- ---------------------------------------------------------------------------
-- R2. Do a few shared mailboxes produce most of the matches?
--     Rule S2: shared >= 50 percent of matched means the 20.9 percent was mostly smoke.
-- ---------------------------------------------------------------------------
WITH t AS (
  SELECT * FROM (
    SELECT s.*, row_number() OVER (PARTITION BY ticket_id ORDER BY snapshot_date DESC) AS rn
    FROM gold_support_zendesk_ticket_summary s
  ) WHERE rn = 1
),
pool AS (
  SELECT ticket_id, status,
         CAST(created_at AS timestamp) AS created_ts,
         nullif(lower(trim(requester_email)), '') AS requester,
         regexp_replace(lower(trim(coalesce(subject, ''))), '^((re|tr|fw|fwd|aw):\s*)+', '') AS subj
  FROM t
  WHERE CAST(created_at AS timestamp) >= TIMESTAMP '2026-05-29 00:00:00'
    AND strpos(coalesce(tags, ''), 'closed_by_merge') = 0
),
req_stats AS (
  SELECT requester, count(*) AS req_tickets,
         CASE WHEN regexp_like(split_part(requester, '@', 1),
              '^(support|info|infos|contact|sav|admin|service|services|accueil|atelier|compta|comptabilite|noreply|no-reply|no_reply|helpdesk|it|informatique|direction|secretariat|commercial|garage|pieces|magasin)([._-].*)?$')
              THEN 1 ELSE 0 END AS role_address
  FROM pool WHERE requester IS NOT NULL GROUP BY requester
),
f AS (
  SELECT p.*, r.req_tickets, r.role_address,
         lead(p.created_ts) OVER (PARTITION BY p.requester, p.subj ORDER BY p.created_ts, p.ticket_id) AS next_ts
  FROM pool p LEFT JOIN req_stats r ON r.requester = p.requester
),
m AS (
  SELECT * FROM f
  WHERE created_ts < TIMESTAMP '2026-10-29 00:00:00'
    AND lower(status) IN ('solved', 'closed')
    AND requester IS NOT NULL AND subj <> ''
    AND next_ts <= created_ts + INTERVAL '14' DAY
),
per_req AS (
  SELECT requester, count(*) AS n,
         row_number() OVER (ORDER BY count(*) DESC, requester) AS rk
  FROM m GROUP BY requester
)
SELECT
  (SELECT count(*) FROM m)                                              AS matched,
  (SELECT count(*) FROM per_req)                                        AS requesters_with_a_match,
  (SELECT count(*) FROM req_stats)                                      AS requesters_in_pool,
  (SELECT sum(CASE WHEN req_tickets >= 20 THEN 1 ELSE 0 END) FROM m)    AS from_requesters_20plus_tickets,
  (SELECT sum(CASE WHEN req_tickets >= 60 THEN 1 ELSE 0 END) FROM m)    AS from_requesters_60plus_tickets,
  (SELECT sum(CASE WHEN req_tickets >= 150 THEN 1 ELSE 0 END) FROM m)   AS from_requesters_150plus_tickets,
  (SELECT sum(role_address) FROM m)                                     AS from_role_addresses,
  (SELECT sum(CASE WHEN req_tickets >= 60 OR role_address = 1 THEN 1 ELSE 0 END) FROM m) AS shared,
  (SELECT sum(n) FROM per_req WHERE rk <= (SELECT greatest(1, count(*) / 100) FROM per_req)) AS from_top_1pct_requesters;

-- ---------------------------------------------------------------------------
-- R3. The clean rerun of Q1: what is left without generic subjects, shared mailboxes
--     and same-day duplicates? Deciding rows: the row with who = 'all'.
--     Rule P1-A: clean come-back rate (reopened OR clean) at least 15 percent.
--     Rule P1-B: invisible share (clean and not reopened, over reopened OR clean)
--                at least 33 percent.
-- ---------------------------------------------------------------------------
WITH t AS (
  SELECT * FROM (
    SELECT s.*, row_number() OVER (PARTITION BY ticket_id ORDER BY snapshot_date DESC) AS rn
    FROM gold_support_zendesk_ticket_summary s
  ) WHERE rn = 1
),
pool AS (
  SELECT t.*,
         CAST(created_at AS timestamp) AS created_ts,
         nullif(lower(trim(requester_email)), '') AS requester,
         regexp_replace(lower(trim(coalesce(subject, ''))), '^((re|tr|fw|fwd|aw):\s*)+', '') AS subj
  FROM t
  WHERE CAST(created_at AS timestamp) >= TIMESTAMP '2026-05-29 00:00:00'
    AND strpos(coalesce(tags, ''), 'closed_by_merge') = 0
),
subj_stats AS (
  SELECT subj, count(DISTINCT requester) AS subj_requesters FROM pool GROUP BY subj
),
req_stats AS (
  SELECT requester, count(*) AS req_tickets,
         CASE WHEN regexp_like(split_part(requester, '@', 1),
              '^(support|info|infos|contact|sav|admin|service|services|accueil|atelier|compta|comptabilite|noreply|no-reply|no_reply|helpdesk|it|informatique|direction|secretariat|commercial|garage|pieces|magasin)([._-].*)?$')
              THEN 1 ELSE 0 END AS role_address
  FROM pool WHERE requester IS NOT NULL GROUP BY requester
),
f AS (
  SELECT p.*, s.subj_requesters, r.req_tickets, r.role_address,
         lead(p.created_ts) OVER (PARTITION BY p.requester, p.subj ORDER BY p.created_ts, p.ticket_id) AS next_ts
  FROM pool p
  LEFT JOIN subj_stats s ON s.subj = p.subj
  LEFT JOIN req_stats r ON r.requester = p.requester
),
conv AS (
  SELECT CAST(platform_conversation_id AS varchar) AS tid,
         max(CASE WHEN lower(CAST(is_automated_resolution AS varchar)) = 'true' THEN 1 ELSE 0 END) AS resolved
  FROM gold_support_zendesk_ai_agent_summary
  WHERE lower(CAST(test_mode AS varchar)) <> 'true'
  GROUP BY 1
),
x AS (
  SELECT
    CASE WHEN c.resolved = 1 THEN '1 agent_resolved'
         WHEN c.tid IS NOT NULL THEN '2 agent_handed_over'
         ELSE '3 no_agent' END                                        AS who,
    CASE WHEN f.reopens > 0 THEN 1 ELSE 0 END                         AS reopened,
    CASE WHEN f.requester IS NOT NULL AND f.subj <> ''
              AND f.next_ts <= f.created_ts + INTERVAL '14' DAY THEN 1 ELSE 0 END AS matched,
    CASE WHEN length(f.subj) < 5 OR f.subj_requesters >= 20 THEN 1 ELSE 0 END    AS generic,
    CASE WHEN f.req_tickets >= 60 OR f.role_address = 1 THEN 1 ELSE 0 END       AS shared,
    CASE WHEN f.next_ts < f.created_ts + INTERVAL '1' DAY THEN 1 ELSE 0 END      AS duplicate,
    CASE WHEN f.next_ts <= f.created_ts + INTERVAL '7' DAY THEN 1 ELSE 0 END     AS within_7d
  FROM f
  LEFT JOIN conv c ON CAST(f.ticket_id AS varchar) = c.tid
  WHERE f.created_ts < TIMESTAMP '2026-10-29 00:00:00'
    AND lower(f.status) IN ('solved', 'closed')
),
y AS (
  SELECT x.*,
         CASE WHEN matched = 1 AND generic = 0 AND shared = 0 AND duplicate = 0 THEN 1 ELSE 0 END AS clean
  FROM x
)
SELECT coalesce(who, 'all')                                               AS who,
       count(*)                                                           AS tickets,
       sum(reopened)                                                      AS reopened,
       sum(matched)                                                       AS matched_old_q1,
       sum(CASE WHEN reopened = 1 OR matched = 1 THEN 1 ELSE 0 END)       AS came_back_old_q1,
       sum(clean)                                                         AS clean_followup,
       sum(CASE WHEN reopened = 1 OR clean = 1 THEN 1 ELSE 0 END)         AS came_back_clean,
       sum(CASE WHEN reopened = 0 AND clean = 1 THEN 1 ELSE 0 END)        AS invisible_clean,
       sum(CASE WHEN reopened = 1 OR (clean = 1 AND within_7d = 1) THEN 1 ELSE 0 END) AS came_back_clean_7d
FROM y
GROUP BY GROUPING SETS ((who), ())
ORDER BY 1;

-- ---------------------------------------------------------------------------
-- R4. The 50-pair reading. Returns 50 clean pairs (first ticket, follow-up), picked
--     by a fixed hash so the same 50 come back on a rerun. Ids only.
--     The owner opens each pair in Zendesk and puts it in ONE bucket:
--       same    the same issue came back (the first answer did not hold)
--       related a new issue on the same topic
--       other   unrelated, or cannot tell
--     Paste back only the three counts. Rule P1-C: same >= 30 of 50.
-- ---------------------------------------------------------------------------
WITH t AS (
  SELECT * FROM (
    SELECT s.*, row_number() OVER (PARTITION BY ticket_id ORDER BY snapshot_date DESC) AS rn
    FROM gold_support_zendesk_ticket_summary s
  ) WHERE rn = 1
),
pool AS (
  SELECT ticket_id, status,
         CAST(created_at AS timestamp) AS created_ts,
         nullif(lower(trim(requester_email)), '') AS requester,
         regexp_replace(lower(trim(coalesce(subject, ''))), '^((re|tr|fw|fwd|aw):\s*)+', '') AS subj
  FROM t
  WHERE CAST(created_at AS timestamp) >= TIMESTAMP '2026-05-29 00:00:00'
    AND strpos(coalesce(tags, ''), 'closed_by_merge') = 0
),
subj_stats AS (
  SELECT subj, count(DISTINCT requester) AS subj_requesters FROM pool GROUP BY subj
),
req_stats AS (
  SELECT requester, count(*) AS req_tickets,
         CASE WHEN regexp_like(split_part(requester, '@', 1),
              '^(support|info|infos|contact|sav|admin|service|services|accueil|atelier|compta|comptabilite|noreply|no-reply|no_reply|helpdesk|it|informatique|direction|secretariat|commercial|garage|pieces|magasin)([._-].*)?$')
              THEN 1 ELSE 0 END AS role_address
  FROM pool WHERE requester IS NOT NULL GROUP BY requester
),
f AS (
  SELECT p.*, s.subj_requesters, r.req_tickets, r.role_address,
         lead(p.created_ts) OVER (PARTITION BY p.requester, p.subj ORDER BY p.created_ts, p.ticket_id) AS next_ts,
         lead(p.ticket_id)  OVER (PARTITION BY p.requester, p.subj ORDER BY p.created_ts, p.ticket_id) AS next_id
  FROM pool p
  LEFT JOIN subj_stats s ON s.subj = p.subj
  LEFT JOIN req_stats r ON r.requester = p.requester
)
SELECT ticket_id AS first_ticket, next_id AS follow_up_ticket
FROM f
WHERE created_ts < TIMESTAMP '2026-10-29 00:00:00'
  AND lower(status) IN ('solved', 'closed')
  AND requester IS NOT NULL AND subj <> ''
  AND next_ts <= created_ts + INTERVAL '14' DAY
  AND next_ts >= created_ts + INTERVAL '1' DAY
  AND length(subj) >= 5 AND subj_requesters < 20
  AND req_tickets < 60 AND role_address = 0
ORDER BY xxhash64(to_utf8(CAST(ticket_id AS varchar)))
LIMIT 50;

-- ---------------------------------------------------------------------------
-- R5. What does a come-back cost? Human replies on the follow-up ticket of a clean
--     pair, against all tickets in the population. Information, no rule.
-- ---------------------------------------------------------------------------
WITH t AS (
  SELECT * FROM (
    SELECT s.*, row_number() OVER (PARTITION BY ticket_id ORDER BY snapshot_date DESC) AS rn
    FROM gold_support_zendesk_ticket_summary s
  ) WHERE rn = 1
),
pool AS (
  SELECT ticket_id, status, replies,
         CAST(created_at AS timestamp) AS created_ts,
         nullif(lower(trim(requester_email)), '') AS requester,
         regexp_replace(lower(trim(coalesce(subject, ''))), '^((re|tr|fw|fwd|aw):\s*)+', '') AS subj
  FROM t
  WHERE CAST(created_at AS timestamp) >= TIMESTAMP '2026-05-29 00:00:00'
    AND strpos(coalesce(tags, ''), 'closed_by_merge') = 0
),
subj_stats AS (
  SELECT subj, count(DISTINCT requester) AS subj_requesters FROM pool GROUP BY subj
),
req_stats AS (
  SELECT requester, count(*) AS req_tickets,
         CASE WHEN regexp_like(split_part(requester, '@', 1),
              '^(support|info|infos|contact|sav|admin|service|services|accueil|atelier|compta|comptabilite|noreply|no-reply|no_reply|helpdesk|it|informatique|direction|secretariat|commercial|garage|pieces|magasin)([._-].*)?$')
              THEN 1 ELSE 0 END AS role_address
  FROM pool WHERE requester IS NOT NULL GROUP BY requester
),
f AS (
  SELECT p.*, s.subj_requesters, r.req_tickets, r.role_address,
         lead(p.created_ts) OVER (PARTITION BY p.requester, p.subj ORDER BY p.created_ts, p.ticket_id) AS next_ts,
         lead(p.replies)    OVER (PARTITION BY p.requester, p.subj ORDER BY p.created_ts, p.ticket_id) AS next_replies
  FROM pool p
  LEFT JOIN subj_stats s ON s.subj = p.subj
  LEFT JOIN req_stats r ON r.requester = p.requester
),
pop AS (
  SELECT f.*,
         CASE WHEN requester IS NOT NULL AND subj <> ''
                   AND next_ts <= created_ts + INTERVAL '14' DAY
                   AND next_ts >= created_ts + INTERVAL '1' DAY
                   AND length(subj) >= 5 AND subj_requesters < 20
                   AND req_tickets < 60 AND role_address = 0 THEN 1 ELSE 0 END AS clean
  FROM f
  WHERE created_ts < TIMESTAMP '2026-10-29 00:00:00'
    AND lower(status) IN ('solved', 'closed')
)
SELECT
  count(*)                                                       AS tickets,
  round(avg(replies), 2)                                         AS avg_replies_all,
  sum(clean)                                                     AS clean_pairs,
  round(avg(CASE WHEN clean = 1 THEN replies END), 2)            AS avg_replies_first_ticket,
  round(avg(CASE WHEN clean = 1 THEN next_replies END), 2)       AS avg_replies_follow_up,
  sum(CASE WHEN clean = 1 THEN coalesce(next_replies, 0) END)    AS total_replies_on_follow_ups,
  sum(replies)                                                   AS total_replies_all
FROM pop;
