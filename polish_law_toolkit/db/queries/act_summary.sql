-- Everything the act list and the act page need about one act, in one
-- statement.  It is long because it is one query rather than fifteen: a
-- page that shows twelve acts would otherwise make a hundred and eighty
-- round trips, and the counts would be taken at twelve slightly different
-- moments.
--
-- Lived as a 183-line string inside `read.py`, where no editor would
-- highlight it and no reader would find it.
--
-- Only the core's tables.  A module adds its own columns to the select list
-- (`Module.summary_columns`),
-- and `ReadQueries._act_summary_sql` closes the statement with `FROM acts a`
-- after them.  Callers append their own WHERE, ORDER BY and LIMIT - see
-- `ReadQueries.list_acts` and `act_summary`.

SELECT a.*,
                        -- `unit_count`, `version_count` and `primary_label` are
                        -- no longer rendered: the first sums units across every
                        -- rendition (355 088 for the CIT, a figure about nothing),
                        -- and the second adds official texts to ones we derived
                        -- ourselves.  They stay in the select list because
                        -- `/api/acts` serialises these rows verbatim, and quietly
                        -- dropping keys from a public endpoint is a separate,
                        -- unasked-for break.
                        (SELECT COUNT(*) FROM units u WHERE u.act_id = a.id) AS unit_count,
                        (SELECT t.text_type_label FROM act_texts t
                          WHERE t.act_id = a.id AND t.is_primary = 1) AS primary_label,
                        (SELECT COUNT(*) FROM act_texts t
                          WHERE t.act_id = a.id AND t.valid_from IS NOT NULL)
                          AS version_count,
                        (SELECT t.valid_from FROM act_texts t
                          WHERE t.act_id = a.id AND t.is_primary = 1) AS in_force_from,
                        (SELECT COUNT(*) FROM act_texts t
                          WHERE t.act_id = a.id AND t.incomplete = 1
                            AND t.kind IS DISTINCT FROM 'unified_archive') AS versions_incomplete,
                        (SELECT COUNT(*) FROM import_checks c
                           JOIN act_texts t ON t.id = c.text_id
                          WHERE t.act_id = a.id AND t.kind IS DISTINCT FROM 'unified_archive') AS checks_total,
                        (SELECT COUNT(*) FROM import_checks c
                           JOIN act_texts t ON t.id = c.text_id
                          WHERE t.act_id = a.id AND c.passed = 0
                            AND c.applicable = 1 AND t.kind IS DISTINCT FROM 'unified_archive') AS checks_failed,
                        (SELECT COUNT(*) FROM import_diffs d
                           JOIN act_texts t ON t.id = d.text_id
                           LEFT JOIN diff_approvals ap
                                  ON ap.act_id = d.act_id
                                 AND ap.fingerprint = d.fingerprint
                          WHERE t.act_id = a.id AND t.kind IS DISTINCT FROM 'unified_archive'
                            AND ap.id IS NULL) AS diffs_pending,
                        -- The latest successful import/update run touching this
                        -- act, if any - a plain re-import (`kind='single'`)
                        -- never gets linked to the act it produced, so this
                        -- falls back to `imported_at` in the template instead
                        -- of showing nothing for an act nobody has updated since.
                        (SELECT MAX(finished_at) FROM import_runs r
                          WHERE r.act_id = a.id AND r.status = 'ok') AS last_run_at,

                        -- The artefacts an act is assembled from, counted
                        -- apart.  They complete independently, so a single
                        -- "Tekst" column could only ever describe one of them.

                        -- The tekst ujednolicony: the `U` rendition no placement
                        -- has claimed (`kind IS NULL`), as opposed to one a
                        -- module placed among the dated versions.  Not
                        -- `is_primary`, which answers the different question of
                        -- which version the act opens at.  `text_type = 'U'`
                        -- only - see `Database.unified_text`.
                        (SELECT t.id FROM act_texts t
                          WHERE t.act_id = a.id AND t.kind IS NULL
                            AND t.text_type = 'U'
                          ORDER BY t.parsed_at DESC NULLS LAST LIMIT 1) AS unified_text_id,
                        (SELECT t.parsed_at FROM act_texts t
                          WHERE t.act_id = a.id AND t.kind IS NULL
                            AND t.text_type = 'U'
                          ORDER BY t.parsed_at DESC NULLS LAST LIMIT 1) AS unified_parsed_at,
                        (SELECT COUNT(*) FROM units u
                          WHERE u.text_id = (SELECT t.id FROM act_texts t
                                              WHERE t.act_id = a.id
                                                AND t.kind IS NULL
                                                AND t.text_type = 'U'
                                              ORDER BY t.parsed_at DESC NULLS LAST
                                              LIMIT 1)) AS unified_units,

                        -- The text that opens the dated versions: the act as it
                        -- entered into force, where one is held.
                        (SELECT t.id FROM act_texts t
                          WHERE t.act_id = a.id AND t.kind = 'original'
                          ORDER BY t.valid_from NULLS FIRST LIMIT 1) AS original_text_id,
                        (SELECT t.valid_from FROM act_texts t
                          WHERE t.act_id = a.id AND t.kind = 'original'
                          ORDER BY t.valid_from NULLS FIRST LIMIT 1) AS original_valid_from,
                        (SELECT COUNT(*) FROM units u
                          WHERE u.text_id = (SELECT t.id FROM act_texts t
                                              WHERE t.act_id = a.id AND t.kind = 'original'
                                              ORDER BY t.valid_from NULLS FIRST LIMIT 1))
                          AS original_units,

                        (SELECT COUNT(*) FROM act_texts t
                          WHERE t.act_id = a.id AND t.kind = 'official')
                          AS official_have,
                        (SELECT MAX(t.valid_from) FROM act_texts t
                          WHERE t.act_id = a.id AND t.kind = 'official')
                          AS official_latest,
                        (SELECT COUNT(*) FROM act_texts t
                          WHERE t.act_id = a.id AND t.kind = 'derived')
                          AS derived_have,

                        -- A job already under way, so the row can offer a link
                        -- to it instead of buttons that would queue a second.
                        -- Oldest first: with a queue, the one worth naming is
                        -- the one that will finish next, not the last clicked.
                        (SELECT r.id FROM import_runs r
                          WHERE r.act_id = a.id AND r.status = 'running'
                          ORDER BY r.id LIMIT 1) AS running_run_id,
                        -- And which job it is, so the row can say what is
                        -- happening rather than only that something is.
                        (SELECT r.job FROM import_runs r
                          WHERE r.act_id = a.id AND r.status = 'running'
                          ORDER BY r.id LIMIT 1) AS running_job,
                        (SELECT r.working_since FROM import_runs r
                          WHERE r.act_id = a.id AND r.status = 'running'
                          ORDER BY r.id LIMIT 1) AS running_since,

                        -- When we last read the act's own current text, for
                        -- `a.change_date` to be compared against.  The proper
                        -- anchor is `unified_parsed_at` above - the `U` at the
                        -- act's own address is republished after every
                        -- change - but an act can hold none, and then the
                        -- newest thing we parsed is the best we can say.
                        (SELECT MAX(t.parsed_at) FROM act_texts t
                          WHERE t.act_id = a.id AND t.kind IS DISTINCT FROM 'unified_archive') AS latest_parsed_at,

                        -- What `verify --refresh` found under these files'
                        -- addresses, and when.  Carried even when nothing
                        -- differs, because "looked again, identical" and
                        -- "nobody has looked since the import" are not the
                        -- same answer and only one of them is reassuring.
                        (SELECT MAX(t.remote_checked_at) FROM act_texts t
                          WHERE t.act_id = a.id AND t.kind IS DISTINCT FROM 'unified_archive') AS remote_checked_at,
                        (SELECT COUNT(*) FROM act_texts t
                          WHERE t.act_id = a.id AND t.remote_sha256 IS NOT NULL
                            AND t.remote_sha256 <> t.sha256
                            AND t.kind IS DISTINCT FROM 'unified_archive') AS texts_republished,
                        -- Split by what the file is, because the button that
                        -- fixes it differs: the tekst ujednolicony is re-fetched
                        -- by the `ujednolicony` job, the other texts by their
                        -- module's own - the plain run skips a version already
                        -- on file and would be a button that does nothing.
                        (SELECT COUNT(*) FROM act_texts t
                          WHERE t.act_id = a.id AND t.remote_sha256 IS NOT NULL
                            AND t.remote_sha256 <> t.sha256
                            AND t.kind IS NULL
                            AND t.text_type = 'U') AS republished_unified
