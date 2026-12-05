"""Test data and builders, in one place instead of inside another test module.

The suite grew by borrowing: `test_db` ended up holding the act every other
file imports, `test_web_versions` the three-version act, `test_web_zmiana` the
six instructions.  Nineteen files imported `META` and `store` from `test_db`
alone.  That works, but it makes the reading order of the suite a hidden graph:
renaming a constant in one test file breaks twenty others, and pytest sees none
of it as fixtures - only as module imports that happen to succeed.

So the shared material lives here, and a test module that wants an act calls a
builder rather than importing another module's fixture.  Fixtures stay in the
file that uses them: `client`, `settings` and `db` mean different things in
different files, and a global one of each would be a trap rather than a
convenience.

* `pdf` - hand-written PDF lines and the tree builder over them.  Re-exported
  from `conftest`, so `from conftest import build, line` keeps working.
* `acts` - the act every file starts from (`META`), and `store` to put it in a
  database.
* `postgres` - the databases of a run: made from a migrated template, emptied
  after each test.
* `sqlite_mirror`, `visual` - the old file-based database for the transfer
  tests, and renderings for the visual checks.
"""
