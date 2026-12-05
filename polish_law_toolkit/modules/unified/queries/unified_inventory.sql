-- One row per act: its tekst ujednolicony, if it holds one, and the three
-- verdicts the import checks on THAT ROW carry.
--
-- The counters are per `text_id`, deliberately, and this is the whole reason
-- the query exists.  `act_summary.sql` counts every check of every rendition
-- of the act - for an act with a hundred and forty-eight derived versions
-- that is thousands of rows, and it answers a question nobody asked here.
--
-- A LEFT JOIN rather than an inner one: an act we hold no tekst ujednolicony
-- for is part of the answer, not absent from it.  Every column below `u.` is
-- then NULL, and the page has to say "nie pobrano" rather than nothing.
--
-- Callers append their own WHERE and ORDER BY - see
-- `ReadQueries.list_unified_texts`.

WITH unified AS (
    -- The same text `Database.unified_text` returns, written out per act:
    -- a `U` rendition that no placement has claimed (`kind IS NULL`) rather
    -- than one a module placed among the dated versions.  It
    -- has to be the same one, because the export link this page offers is
    -- `?wydanie=ujednolicony`, and a page listing one text beside a link
    -- that fetches another would be worse than no page.
    SELECT t.* FROM act_texts t
     WHERE t.kind IS NULL AND t.text_type = 'U'
       AND t.id = (SELECT t2.id FROM act_texts t2
                    WHERE t2.act_id = t.act_id
                      AND t2.kind IS NULL AND t2.text_type = 'U'
                    ORDER BY t2.parsed_at DESC NULLS LAST LIMIT 1)
)
SELECT a.id AS act_id, a.eli, a.publisher, a.year, a.position,
       a.display_address, a.title, a.change_date,

       EXISTS (SELECT 1 FROM unified_favorites f WHERE f.eli = a.eli) AS favorite,

       a.status, a.in_force,

       u.id AS text_id, u.parsed_at, u.file_name, u.page_count,
       u.sha256, u.remote_sha256, u.remote_checked_at,
       u.incomplete, u.incomplete_note, u.parser_version,
       -- Where the file was fetched from, for the list's link to the original.
       u.source_url,

       -- The file under this address is no longer the file we parsed.  The
       -- same fact `act_summary.republished_unified` reports, read off the
       -- row itself rather than recounted across the act.
       (CASE WHEN u.remote_sha256 IS NOT NULL AND u.remote_sha256 <> u.sha256
             THEN 1 ELSE 0 END) AS republished,

       (SELECT COUNT(*) FROM units un WHERE un.text_id = u.id) AS units,

       -- What the register (`unified_publications`) knows of the act: how many
       -- distinct PDFs the source has served, the last look at the source and
       -- what it found, and how many archived files nobody has read yet.
       (SELECT COUNT(*) FROM unified_publications p WHERE p.act_id = a.id) AS versions,
       (SELECT c.checked_at FROM unified_checks c WHERE c.act_id = a.id
         ORDER BY c.checked_at DESC, c.id DESC LIMIT 1) AS last_checked_at,
       (SELECT c.outcome FROM unified_checks c WHERE c.act_id = a.id
         ORDER BY c.checked_at DESC, c.id DESC LIMIT 1) AS last_outcome,
       (SELECT c.error FROM unified_checks c WHERE c.act_id = a.id
         ORDER BY c.checked_at DESC, c.id DESC LIMIT 1) AS last_error,
       (SELECT COUNT(*) FROM unified_publications p
         WHERE p.act_id = a.id AND p.archive_path IS NOT NULL
           AND p.text_id IS NULL) AS waiting,

       -- The three numbers.  Their conditions are mutually exclusive and
       -- together they are exactly `applicable = 1`, which is what "how many
       -- checks does this text answer to" means.  An approval is
       -- `(act_id, fingerprint)` with no foreign key, so it survives a
       -- re-import - this is the join `outstanding_checks` makes, split in
       -- three rather than collapsed into one.
       (SELECT COUNT(*) FROM import_checks c
         WHERE c.text_id = u.id AND c.applicable = 1 AND c.passed = 1)
         AS checks_passed,
       (SELECT COUNT(*) FROM import_checks c
          LEFT JOIN check_approvals ap
                 ON ap.act_id = c.act_id AND ap.fingerprint = c.fingerprint
         WHERE c.text_id = u.id AND c.applicable = 1 AND c.passed = 0
           AND ap.id IS NOT NULL) AS checks_seen,
       (SELECT COUNT(*) FROM import_checks c
          LEFT JOIN check_approvals ap
                 ON ap.act_id = c.act_id AND ap.fingerprint = c.fingerprint
         WHERE c.text_id = u.id AND c.applicable = 1 AND c.passed = 0
           AND ap.id IS NULL) AS checks_open,

       -- Outside the three, and kept outside on purpose: a check that could
       -- not be asked of this version at all.  Counting it as passed is the
       -- one mistake this whole vocabulary exists to prevent.
       (SELECT COUNT(*) FROM import_checks c
         WHERE c.text_id = u.id AND c.applicable = 0) AS checks_skipped,

       -- A job already under way, so the row can report work in progress
       -- instead of figures something is in the middle of rewriting.  Oldest
       -- first, as in `act_summary.sql`: with a queue, the run worth naming
       -- is the one that will finish next.
       (SELECT r.id FROM import_runs r
         WHERE r.act_id = a.id AND r.status = 'running'
         ORDER BY r.id LIMIT 1) AS running_run_id,
       (SELECT r.job FROM import_runs r
         WHERE r.act_id = a.id AND r.status = 'running'
         ORDER BY r.id LIMIT 1) AS running_job
  FROM acts a
  LEFT JOIN unified u ON u.act_id = a.id
