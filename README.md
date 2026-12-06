# polish-law-toolkit

**A tool for downloading and extracting structured data on Polish law.**
*(Polish original: Program do pobierania i ekstrakcji danych o polskim prawie.)*

It downloads acts from the official [ELI API of the Sejm](https://api.sejm.gov.pl/eli_pl.html),
extracts their text and structure (article, paragraph, point, letter), stores them in a
PostgreSQL database and exports them for further processing. It also has an interface for
reading the result and checking it.

```
source (ELI API, PDF)  →  download  →  extraction  →  PostgreSQL  →  export
                                        (editorial     (search,       (HTML, JSONL,
                                         units,         checks,        Markdown for
                                         checks)        reading)       programs and AI)
```

> **No official force.** This is a tool for reading and processing, not a source of
> law. The texts it works on are the **current consolidated texts (*tekst ujednolicony*)
> prepared by the Chancellery of the Sejm — unofficial**: they are a convenience, not the
> official consolidated text (*tekst jednolity*) announced by the competent authority. The
> program reads each text from its PDF and may be wrong. Only the texts published in the
> Journal of Laws (Dziennik Ustaw) and the Monitor Polski are binding. The program checks its
> own reading, but whether the result is faithful is for a person to decide by comparing it
> with the PDF.

## Ready-made texts

If you only want the texts, not the software: the repository
[**polish-law**](https://github.com/MikolajKondej/polish-law) holds Polish legal acts
already downloaded and read by this toolkit (the current, unofficial consolidated texts — *teksty ujednolicone* prepared by the Chancellery of the Sejm — are under `unified/`),
refreshed daily by GitHub Actions. This repository, `polish-law-toolkit`, is the software
that produces them; bugs in the reading of a text belong here, and the texts and their
refresh belong there.

## What it is for

For people who want Polish law as data rather than as PDFs: researchers, developers,
authors of legal tools and of language-model applications.

The Chancellery of the Sejm prepares and publishes the consolidated text of an act
(*tekst ujednolicony*: the current wording with all amendments; unofficial, not to be
confused with the official *tekst jednolity*) only as a PDF, which is hard to quote,
search and process. `polish_law_toolkit`:

* downloads an act and its consolidated text from the ELI API,
* reads the PDF and splits the text into editorial units following the rules of Polish
  legislative drafting (part, book, title, division, chapter, section, article,
  paragraph, point, letter, indent),
* checks whether the reading is faithful: it shows every difference from the PDF next to
  the original and hides nothing,
* every few hours asks the source whether the Chancellery has published a newer text,
  and archives every PDF it downloads,
* serves a page for reading an act, searching the provisions and reviewing what needs
  attention.

The citation of every unit is complete and unambiguous, e.g. `art. 1 ust. 3 pkt 1a lit. b`.

## Quick start

You need Python 3.11 or newer and PostgreSQL (database and role: below).

```bash
pip install .                                 # or: pip install -r requirements.txt
cp .env.example .env                          # fill in the database address
python -m polish_law_toolkit migrate          # creates the database schema
python -m polish_law_toolkit import "Dz.U. 1992 nr 21 poz. 86"   # the CIT act
python -m polish_law_toolkit serve            # http://127.0.0.1:8000
```

The interface is in **English by default**; the language switch in the page header
selects Polish. The text of an act is never translated, only the interface around it.
To start in Polish set `POLISH_LAW_TOOLKIT_LANGUAGE=pl` in `.env`. Messages printed by
the command line are still in Polish.

### Database

Once, by hand, create a role allowed to create databases (the tests create their own) and
two databases. The `C` collation gives a stable `ORDER BY`, while the character settings decide
how `lower()` folds Polish letters and how search splits words, so give a Polish one
(`pl_PL.UTF-8` on Linux, `Polish_Poland.1250` on Windows):

```sql
CREATE ROLE sejm LOGIN CREATEDB PASSWORD '...';
CREATE DATABASE sejm      OWNER sejm TEMPLATE template0 ENCODING 'UTF8'
    LC_COLLATE 'C' LC_CTYPE 'pl_PL.UTF-8';
CREATE DATABASE sejm_test OWNER sejm TEMPLATE template0 ENCODING 'UTF8'
    LC_COLLATE 'C' LC_CTYPE 'pl_PL.UTF-8';
```

The addresses go into the `.env` file (ignored by git):

```
POLISH_LAW_TOOLKIT_DATABASE_URL=postgresql+psycopg://sejm:PASSWORD@127.0.0.1:5432/sejm
POLISH_LAW_TOOLKIT_TEST_DATABASE_URL=postgresql+psycopg://sejm:PASSWORD@127.0.0.1:5432/sejm_test
```

**SQLite is not supported as a working database**: the program needs PostgreSQL (full-text
search, concurrent jobs and the migrations all rely on it). A database from an early version
that lived in a SQLite file can be moved into PostgreSQL once with
`python -m polish_law_toolkit transfer-sqlite FILE.sqlite3` (`przenies`).

When a command ends with "Nie można połączyć się z bazą" (cannot connect to the database),
the PostgreSQL server is usually not running; the address is rarely wrong.

## Common commands

```bash
python -m polish_law_toolkit find "podatek"                  # search acts in the ELI API
python -m polish_law_toolkit import "Dz.U. 1992 nr 21 poz. 86"   # download and process an act
python -m polish_law_toolkit list                            # what is in the database
python -m polish_law_toolkit search "stawka podatku"         # search the provisions
python -m polish_law_toolkit show "Dz.U. 1992 nr 21 poz. 86" # an act or one of its branches
python -m polish_law_toolkit verify                          # check the reading again
python -m polish_law_toolkit consolidated check              # is there a newer text at the source
python -m polish_law_toolkit export DU/1992/86 --zip         # an act as static HTML
python -m polish_law_toolkit backup                          # database backup (pg_dump)
python -m polish_law_toolkit --help                          # all commands
```

Some commands have Polish names (`kopia`, `ujednolicone sprawdz`, `moduly zainstaluj`).
Each has an English equivalent (`backup`, `consolidated check`, `modules install`); both
work, and `python -m polish_law_toolkit --help` ends with the full table.

Every command, the import stages and how the PDF is read are described in the
[technical reference](docs-public/referencja.md) (in English). How the program reads an
act, what it checks and what it corrects by itself is in [a separate document](docs-public/teksty-ujednolicone.md)
(in Polish).

## Interface

`python -m polish_law_toolkit serve` starts a site at `http://127.0.0.1:8000`:

* **Consolidated texts** — the current text of every act and the list of PDF files the
  source has published,
* **an act on one page** with a table of contents and links to its units,
* **State and actions** — what the program holds of an act, what is missing, and one
  button that downloads or rebuilds a given part,
* **To review** — queues of things that need a person,
* **Check** — every difference from the PDF next to the original, with the option to
  approve and to correct the reading,
* **search** over the provisions and the **job queue** of downloads,
* **Settings** — modules, database backups, memory.

## Export

* `export` writes an act together with its check as static HTML, to browse without a
  server.
* `ai-export write` (`eksport ai`, module `eksport`) writes the consolidated texts as JSONL, Markdown and a
  manifest: an editorial unit is one record with its full citation and its parent unit,
  ready for machine processing or for pasting into a language model
  ([format description](docs-public/eksport-dla-ai.md), in Polish).
* `/api` (module `api`) offers acts, search and export to other programs over HTTP; the
  list of routes is at `/api` ([description](docs-public/api.md), in Polish).

## Modules

The program is a core and modules. The core reads the PDF into editorial units, stores
them, checks them and serves them. A module adds a function of its own: tables, pages,
commands and import stages, and lives in one directory under `polish_law_toolkit/modules/`.
The core does not know the modules by name: it asks a registry what is in the directory,
so an installation without a module simply does not have it, with no error and no empty
pages.

The default installation has the modules **unified** (the consolidated text as the source
serves it: checked on a schedule and archived), **eksport** (export for AI), **api** and
**harvest** (bulk download). They are installed on a fresh database by `migrate`. Other
modules, if you add any, are installed deliberately:

```bash
python -m polish_law_toolkit modules list
python -m polish_law_toolkit modules install <name>
python -m polish_law_toolkit modules enable <name>
python -m polish_law_toolkit modules disable <name>    # schema and data stay
```

The panel under Settings → Modules does the same. A backup of the database precedes every
schema change. How to write your own module is in the [guide](docs-public/pisanie-modulow.md) (in Polish).

## Known limitations

* **Annexes are not broken up.** They are mostly tables, not prose; each "Załącznik nr N"
  (annex no. N) is one unit with its line breaks kept.
* **Margin notes are approximate.** The Chancellery prints notes about amendments that
  have not entered into force yet in a narrow column. The program reads them, but the
  order of lines can be inexact when two columns lie side by side.
* **Codes produce thousands of routine differences**, mostly because of superscripts
  (`[1]` in the PDF, `¹` in the database). They are approved by kind, not one by one.
* **One line break in a thousand can be ambiguous**, especially a hyphen at the end of a
  line (`po-uczeniem`).
* **The typesetting of the source is sometimes wrong**, e.g. a missing space after a
  paragraph number. The parser tolerates it, but such flaws are found by reading the result.
* **The HTML of older acts is rejected, not imported silently**, because it carries the
  original text, not the one in force.

## Tests

```bash
python -m pytest                  # the whole suite
python -m pytest -m "not slow"    # without the tests that start child processes
```

The suite does not use the internet but needs a local PostgreSQL:
`POLISH_LAW_TOOLKIT_TEST_DATABASE_URL` points at the server, and every run creates its own
database on it and removes it afterwards. A missing address is an error, not a skip.
Expectations about structure are checked on the real wording of three acts built very
differently: the CIT act, the VAT act and the Code of Civil Procedure. Excerpts of their
PDFs are in `tests/fixtures/`.

## Licences and the source of the data

The licence belongs to a **module**, not to the whole repository (see [COPYRIGHTS.md](COPYRIGHTS.md)):

| part | licence |
| --- | --- |
| core | [Apache 2.0](LICENSE) |
| `unified`, consolidated texts | [Apache 2.0](LICENSE) |
| `eksport`, export for AI | [Apache 2.0](LICENSE) |
| `api`, list of API services | [Apache 2.0](LICENSE) |
| `harvest`, bulk download | [Apache 2.0](LICENSE) |

The attribution notice that Apache 2.0 requires you to keep is in [NOTICE](NOTICE). Modules
that are not in this repository, if someone adds them to the program, have licences of their
own. The licences cover the code. They do not cover the texts of legal acts that the
program downloads or that lie in `tests/fixtures/` as excerpts: acts of law and other
official documents are not subject to copyright (art. 4 point 2 of the Polish Act on
Copyright and Related Rights). The data comes from the ELI API of the Sejm of the Republic
of Poland and is subject to the terms of that service.
