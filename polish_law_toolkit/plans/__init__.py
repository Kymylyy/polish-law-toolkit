"""Plans: what runs on its own, what waits for a click, and what a person asked to repeat.

A *plan* is a line on the schedule page (`/harmonogram`): a kind of work, how it
starts (by itself, by hand, as the aftermath of another job) and where it
stands.  Modules declare theirs (`Module.schedules`); the core keeps one
thread that asks them (`scheduler`) and the repetitions a person added to the
ones that may be repeated (`store`, `cron`).  See `spec` for what a plan is.
"""
