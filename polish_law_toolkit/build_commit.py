"""The commit of `main` this copy of the code was built on, written into the source.

It is a constant on purpose and not a `git` call at runtime: the program is deployed
to other environments (copies without a `.git`, checkouts whose commits are named
differently), and a header that asked git there would show nothing or, worse, a
commit that is not the one the code came from.  `scripts/zapisz-commit.py` rewrites
the line below, and `.githooks/pre-commit` runs it, so the value follows the code
wherever it is copied.  Do not edit it by hand.
"""

COMMIT = "0e7cde7"
