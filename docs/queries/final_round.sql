-- Final validation round, for Athena (Trino SQL). See docs/VALIDATION_PLAN.md section 9.
-- Run each query once and paste back the result grid. Every query returns counts only:
-- no subject, name, email or organisation leaves the warehouse.
--
-- BEFORE RUNNING, check these names against the real tables and replace them everywhere
-- if they differ (they are guesses; everything else comes from the worksheet):
--   created_at     ticket creation time               (ticket table)
--   status         'solved' / 'closed' / ...          (ticket table)
--   requester_email  the person who wrote in, used only inside the query (ticket table)
-- Also select the right database in the Athena console, or prefix the table names.
-- If a query fails on a column name or a type, paste the error text only.

-- ---------------------------------------------------------------------------
-- Q0. Sanity: sizes and the join match rate. Expect about 48,609 ids and close to
--     100 percent matched. If not, stop: the other queries are not trustworthy.
-- ---------------------------------------------------------------------------
WITH t AS (
  SELECT * FROM (
    SELECT s.*, row_number() OVER (PARTITION BY ticket_id ORDER BY snapshot_date DESC) AS rn
    FROM gold_support_zendesk_ticket_summary s
  ) WHERE rn = 1
),
conv AS (
  SELECT CAST(platform_conversation_id AS varchar) AS tid, count(*) AS n
  FROM gold_support_zendesk_ai_agent_summary
  WHERE lower(CAST(test_mode AS varchar)) <> 'true'
  GROUP BY 1
)
SELECT
  (SELECT count(*) FROM gold_support_zendesk_ticket_summary)            AS ticket_rows,
  (SELECT count(*) FROM t)                                              AS distinct_tickets,
  (SELECT sum(n) FROM conv)                                             AS non_test_conversations,
  (SELECT count(*) FROM conv)                                           AS conversation_ticket_ids,
  (SELECT count(*) FROM conv c JOIN t ON CAST(t.ticket_id AS varchar) = c.tid) AS ids_matched_to_a_ticket;

-- ---------------------------------------------------------------------------
-- Q1. Rule A4 on the full population, properly joined.
--     Tickets created 2026-05-29 to 2026-10-28, solved or closed, not merged.
--     Deciding row (fixed in the fourth pass): reopened OR same-subject follow-up
--     (same requester, same normalised subject, a new ticket within 14 days).
-- ---------------------------------------------------------------------------
WITH t AS (
  SELECT * FROM (
    SELECT s.*, row_number() OVER (PARTITION BY ticket_id ORDER BY snapshot_date DESC) AS rn
    FROM gold_support_zendesk_ticket_summary s
  ) WHERE rn = 1
),
pool AS (  -- every non-merged ticket since the agent started; follow-ups are looked for here
  SELECT t.*,
         CAST(created_at AS timestamp) AS created_ts,
         nullif(lower(trim(requester_email)), '') AS requester,
         regexp_replace(lower(trim(coalesce(subject, ''))), '^((re|tr|fw|fwd|aw):\s*)+', '') AS subj
  FROM t
  WHERE CAST(created_at AS timestamp) >= TIMESTAMP '2026-05-29 00:00:00'
    AND strpos(coalesce(tags, ''), 'closed_by_merge') = 0
),
f AS (
  SELECT p.*,
         lead(created_ts) OVER (PARTITION BY requester, subj ORDER BY created_ts, ticket_id) AS next_same
  FROM pool p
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
         ELSE '3 no_agent' END                                              AS who,
    CASE WHEN f.type = 'question' THEN 'question' ELSE 'other' END          AS kind,
    CASE WHEN f.reopens > 0 THEN 1 ELSE 0 END                               AS reopened,
    CASE WHEN f.replies > 0 THEN 1 ELSE 0 END                               AS human_replied,
    CASE WHEN f.requester IS NOT NULL AND f.subj <> ''
              AND f.next_same <= f.created_ts + INTERVAL '14' DAY THEN 1 ELSE 0 END AS followup,
    CASE WHEN f.satisfaction_rating_score IN ('good', 'bad') THEN 1 ELSE 0 END AS rated,
    CASE WHEN f.satisfaction_rating_score = 'bad' THEN 1 ELSE 0 END         AS rated_bad
  FROM f
  LEFT JOIN conv c ON CAST(f.ticket_id AS varchar) = c.tid
  WHERE f.created_ts < TIMESTAMP '2026-10-29 00:00:00'
    AND lower(f.status) IN ('solved', 'closed')
)
SELECT who, kind,
       count(*)                                              AS tickets,
       sum(reopened)                                         AS reopened,
       sum(followup)                                         AS same_subject_followup,
       sum(CASE WHEN reopened = 1 OR followup = 1 THEN 1 ELSE 0 END) AS reopened_or_followup,
       sum(human_replied)                                    AS human_replied,
       sum(rated)                                            AS rated,
       sum(rated_bad)                                        AS rated_bad
FROM x
GROUP BY GROUPING SETS ((who, kind), (who))
ORDER BY who, kind;

-- ---------------------------------------------------------------------------
-- Q2. Rule A2: does the cross-customer repeat survive without generic subjects?
--     Question tickets of the last 12 months, not merged. One row of counts.
-- ---------------------------------------------------------------------------
WITH t AS (
  SELECT * FROM (
    SELECT s.*, row_number() OVER (PARTITION BY ticket_id ORDER BY snapshot_date DESC) AS rn
    FROM gold_support_zendesk_ticket_summary s
  ) WHERE rn = 1
),
q AS (
  SELECT ticket_id, organization_id,
         regexp_replace(lower(trim(coalesce(subject, ''))), '^((re|tr|fw|fwd|aw):\s*)+', '') AS subj
  FROM t
  WHERE type = 'question'
    AND strpos(coalesce(tags, ''), 'closed_by_merge') = 0
    AND CAST(created_at AS timestamp) >= date_add('month', -12, current_timestamp)
),
g AS (
  SELECT subj, count(*) AS n, count(DISTINCT organization_id) AS orgs
  FROM q GROUP BY subj
),
r AS (
  SELECT g.*, row_number() OVER (ORDER BY n DESC, subj) AS rk
  FROM g WHERE orgs >= 2
)
SELECT
  (SELECT count(*) FROM q)                                  AS a_question_tickets,
  sum(n)                                                    AS c_cross_org_tickets,
  count(*)                                                  AS d_cross_org_subjects,
  sum(CASE WHEN length(subj) < 5 THEN n ELSE 0 END)         AS c_in_blank_or_under_5_chars,
  sum(CASE WHEN rk <= 10 THEN n ELSE 0 END)                 AS c_in_top_10_subjects,
  sum(CASE WHEN rk <= 50 THEN n ELSE 0 END)                 AS c_in_top_50_subjects,
  sum(CASE WHEN rk > 10 AND length(subj) >= 5 THEN n ELSE 0 END) AS c_without_top_10_and_blank,
  sum(CASE WHEN rk > 50 AND length(subj) >= 5 THEN n ELSE 0 END) AS c_without_top_50_and_blank
FROM r;

-- ---------------------------------------------------------------------------
-- Q3. How concentrated is the agent's knowledge? (The part that failed before.)
--     Assumes knowledge_sources is a JSON array of objects with an article_url key.
--     If it errors, paste the error and the SHAPE of one value with the text replaced
--     by x (for example [{"article_url":"x","title":"x"}]), not a real value.
-- ---------------------------------------------------------------------------
WITH c AS (
  SELECT conversation_id, knowledge_sources
  FROM gold_support_zendesk_ai_agent_summary
  WHERE lower(CAST(test_mode AS varchar)) <> 'true'
    AND knowledge_sources IS NOT NULL
    AND trim(CAST(knowledge_sources AS varchar)) NOT IN ('', '[]', 'null')
),
a AS (
  SELECT DISTINCT c.conversation_id, json_extract_scalar(e, '$.article_url') AS url
  FROM c
  CROSS JOIN UNNEST(CAST(json_parse(CAST(c.knowledge_sources AS varchar)) AS array(json))) AS u(e)
  WHERE json_extract_scalar(e, '$.article_url') IS NOT NULL
),
r AS (
  SELECT url, count(*) AS n, row_number() OVER (ORDER BY count(*) DESC, url) AS rk
  FROM a GROUP BY url
)
SELECT
  (SELECT count(DISTINCT conversation_id) FROM a)                                   AS a_conversations_with_article,
  (SELECT count(*) FROM r)                                                          AS b_distinct_articles,
  (SELECT count(DISTINCT a.conversation_id) FROM a JOIN r ON a.url = r.url WHERE r.rk <= 10)  AS c_covered_by_top_10,
  (SELECT count(DISTINCT a.conversation_id) FROM a JOIN r ON a.url = r.url WHERE r.rk <= 50)  AS d_covered_by_top_50,
  (SELECT count(DISTINCT a.conversation_id) FROM a JOIN r ON a.url = r.url WHERE r.rk <= 200) AS e_covered_by_top_200;

-- ---------------------------------------------------------------------------
-- Q4. Where the agent found no article: did a person's answer hold, and does the
--     question repeat? This sizes the "articles that are missing" list.
--     Same ticket population and definitions as Q1.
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
f AS (
  SELECT p.*,
         lead(created_ts) OVER (PARTITION BY requester, subj ORDER BY created_ts, ticket_id) AS next_same,
         count(*) OVER (PARTITION BY subj)                                                     AS subj_tickets,
         min(organization_id) OVER (PARTITION BY subj) AS org_lo,
         max(organization_id) OVER (PARTITION BY subj) AS org_hi
  FROM pool p
),
conv AS (
  SELECT CAST(platform_conversation_id AS varchar) AS tid,
         max(CASE WHEN primary_escalation_reason LIKE '4.%' THEN 1 ELSE 0 END) AS no_article
  FROM gold_support_zendesk_ai_agent_summary
  WHERE lower(CAST(test_mode AS varchar)) <> 'true'
  GROUP BY 1
),
x AS (
  SELECT f.subj,
         CASE WHEN c.no_article = 1 THEN '1 agent_found_no_article'
              WHEN c.tid IS NOT NULL THEN '2 other_agent_conversation'
              ELSE '3 no_agent' END                                       AS grp,
         CASE WHEN f.replies > 0 THEN 1 ELSE 0 END                        AS human_replied,
         CASE WHEN f.reopens > 0
                OR (f.requester IS NOT NULL AND f.subj <> ''
                    AND f.next_same <= f.created_ts + INTERVAL '14' DAY)
              THEN 1 ELSE 0 END                                           AS came_back,
         CASE WHEN length(f.subj) >= 5 AND f.org_lo <> f.org_hi THEN 1 ELSE 0 END AS cross_org_subject
  FROM f
  LEFT JOIN conv c ON CAST(f.ticket_id AS varchar) = c.tid
  WHERE f.created_ts < TIMESTAMP '2026-10-29 00:00:00'
    AND lower(f.status) IN ('solved', 'closed')
)
SELECT grp,
       count(*)                                                                      AS tickets,
       sum(human_replied)                                                            AS human_replied,
       sum(came_back)                                                                AS came_back,
       sum(cross_org_subject)                                                        AS cross_org_subject,
       sum(CASE WHEN cross_org_subject = 1 THEN came_back ELSE 0 END)                AS came_back_among_cross_org,
       sum(CASE WHEN human_replied = 1 AND came_back = 0 THEN 1 ELSE 0 END)          AS person_answered_and_held,
       sum(CASE WHEN human_replied = 1 AND came_back = 0 AND cross_org_subject = 1 THEN 1 ELSE 0 END)
                                                                                     AS held_and_cross_org,
       count(DISTINCT CASE WHEN human_replied = 1 AND came_back = 0 AND cross_org_subject = 1 THEN subj END)
                                                                                     AS distinct_subjects_held_and_cross_org
FROM x
GROUP BY grp
ORDER BY grp;
