# polish-law-toolkit: referencja techniczna (po angielsku)

Szczegółowy opis poleceń, odczytu PDF-a i kontroli. Wprowadzenie po polsku jest w
[README](../README.md).

Imports acts from the Sejm's [ELI API](https://api.sejm.gov.pl/eli_pl.html) into
PostgreSQL (see [Database](#database) for setting it up, its copies and its
memory), splits their **consolidated text** (*tekst ujednolicony*) into the
editorial units Polish drafting rules define, and serves a small web interface
for reading and searching them.

```bash
pip install -r requirements.txt

python -m polish_law_toolkit import "Dz.U. 1992 nr 21 poz. 86"   # CIT
python -m polish_law_toolkit serve                               # http://127.0.0.1:8000
```

The package is a **core and modules**.  The core reads a PDF into editorial
units, stores and checks them, and serves them; a module adds a body of work of
its own on top — its tables, pages, commands and import stages — and lives in
one directory under `polish_law_toolkit/modules/`.  The general installation is the core
with one module: **unified** (the tekst ujednolicony as the source serves it,
checked on a schedule and archived).  See [Modules](#modules) for how they are
found, installed and switched; each module's own `README.md`, in its directory
under `polish_law_toolkit/modules/`, describes it in full.

## What gets stored

The ELI API also publishes an HTML rendition, but for older acts that HTML is the
text **as originally promulgated**, not the act in force today. The consolidated
text exists only as a PDF (rendition type `U`), so that is what this importer
reads.

Each act is decomposed into a tree of units:

| level | unit | example |
|---|---|---|
| systematisation | część, księga, tytuł, dział, rozdział, oddział | `Rozdział 1 — Podmiot i przedmiot opodatkowania` |
| basic | artykuł, paragraf (§), ustęp, punkt, litera, tiret, podwójne tiret | `art. 1 ust. 3 pkt 1a lit. b` |

Three columns hold the text, because Polish drafting distinguishes them:

* `intro_text` — *wprowadzenie do wyliczenia*, the words introducing a list;
* `text` — the whole text of a unit that has no children;
* `outro_text` — *część wspólna*, the text after a list, which applies to every
  item in it.

```
art. 1 ust. 3 pkt 1a
  intro : spółek jawnych mających siedzibę ... oraz spółka jawna nie złoży:
    lit. a : przed rozpoczęciem roku obrotowego informacji ...
    lit. b : aktualizacji informacji, o której mowa w lit. a ...
    lit. c : informacji, o której mowa w lit. a ...
  outro : – do naczelnika urzędu skarbowego właściwego ze względu na siedzibę ...
```

Numbers keep their legal form. A unit inserted between two others takes a letter
suffix (`art. 24a`, `ust. 1a`, `pkt 1a`) or a superscript index — the Sejm's PDFs
set `art. 505¹` as `Art. 505[1].` and `art. 505¹ᵃ` as `Art. 505[1a].`, and both
are recovered, ordered correctly (`505 < 505¹ < 505¹ᵃ < 505² < 506`) and given a
URL-safe path (`art_505-1a`).

## Modules

A step-by-step guide to writing one (in Polish) is in [docs-public/pisanie-modulow.md](pisanie-modulow.md).

A module is a directory under `polish_law_toolkit/modules/` with a `module.py` that
defines `MODULE`, its **descriptor**: a name (the directory's), a Polish label,
whether it belongs to the basic installation, which modules it requires or
enhances, the tables it owns, and everything it adds to the core — routes,
`Database` mixins, background jobs, commands, import stages, settings, cards,
tabs, checks — each named as a `"package.module:attribute"` string and imported
only when the core first asks.  Nothing anywhere lists which modules exist:
they are **found by looking at the directory**, and an installation without a
module's directory simply lacks it — no error, no dangling page, no command.
The core never names a module; it asks the registry
(`polish_law_toolkit/modules/__init__.py`) what is there and takes what each offers.

Each module has **its own schema**: an Alembic history of its own in its
`migrations/`, with its own version table, creating only its own tables.
`migrate` brings the core and every installed module to their heads, and gives
a fresh database the basic installation; any other module is installed on
purpose, from the panel or with `moduly zainstaluj`.  Its tests live beside it, in
its `tests/`.

What the database holds of a module, and whether it is switched on, is a
**state**, read from the database (table `app_modules`) because every server
running on the same database shares it:

| state | code here | its schema | what the application does |
|---|---|---|---|
| *do instalacji* | yes | none | its routes answer "not installed"; nothing else of it shows |
| *aktywny* | yes | at the head, switched on | works |
| *wyłączony* | yes | at the head, switched off | as "do instalacji"; its data stays |
| *wymaga aktualizacji* | yes | behind the code | off until updated; the server still starts |
| *osierocony* | no | present | ignored; the panel warns |
| *wyłączony przez środowisko* | yes | either | the environment of this process keeps it off |

Switching takes effect on the next request, with no restart: what is wired in
once (routes, mixins, commands, job bodies) comes from every module *present*,
and what is asked at run time (a stage, a card, a tab, a listener) from every
module *active* now.

The panel is `/ustawienia/moduly`; the same actions from a terminal:

```bash
python -m polish_law_toolkit moduly lista
python -m polish_law_toolkit moduly zainstaluj <nazwa>     # its history to the head, then on
python -m polish_law_toolkit moduly wlacz <nazwa>
python -m polish_law_toolkit moduly wylacz <nazwa>         # schema and data stay
python -m polish_law_toolkit moduly aktualizuj <nazwa>     # its history to the head, on/off untouched
python -m polish_law_toolkit moduly usun-dane <nazwa> --potwierdz <nazwa>
```

Every action that changes the schema takes a copy of the database first
(`--bez-kopii` only for somebody who has just made one) and runs as a claimed
run, so it never runs beside an import or another server's change.
`usun-dane` is offered only for a module switched off, and drops its stored
texts and then its tables.  A module may refuse to be switched off for a reason
of its own, and says which.

`POLISH_LAW_TOOLKIT_MODULY` **narrows** what is found: `POLISH_LAW_TOOLKIT_MODULY=unified` makes
the process behave as though every other module's directory were absent, and
an empty value leaves only the core.  Unset, every directory present counts.
It is read from the process environment and nowhere else, because it decides
how `Database` is composed before any settings exist; it is there for the test
suite and for trying an installation with some module off.

## Database

Everything is stored in PostgreSQL.  Make a role that may create databases (the
tests make databases of their own) and two databases once, by hand; the schema
is made by `python -m polish_law_toolkit migrate`.  A byte-wise collation (`C`) keeps
`ORDER BY` on text stable; the character-type locale decides how `lower()`
folds Polish letters and how search splits words, so give it a Polish one
(`pl_PL.UTF-8` on Linux, `Polish_Poland.1250` on Windows).

```sql
CREATE ROLE sejm LOGIN CREATEDB PASSWORD '...';
CREATE DATABASE sejm      OWNER sejm TEMPLATE template0 ENCODING 'UTF8'
    LC_COLLATE 'C' LC_CTYPE 'pl_PL.UTF-8';
CREATE DATABASE sejm_test OWNER sejm TEMPLATE template0 ENCODING 'UTF8'
    LC_COLLATE 'C' LC_CTYPE 'pl_PL.UTF-8';
```

The addresses go into `.env` (copy `.env.example`; the file is git-ignored).  The
application's is read from the environment first, then from `.env`, and goes into
`Settings`, never into `os.environ`, so that it does not become part of the
environment of the tests and of child processes.

```
POLISH_LAW_TOOLKIT_DATABASE_URL=postgresql+psycopg://sejm:PASSWORD@127.0.0.1:5432/sejm
POLISH_LAW_TOOLKIT_TEST_DATABASE_URL=postgresql+psycopg://sejm:PASSWORD@127.0.0.1:5432/sejm_test
```

When a command stops with "Nie można połączyć się z bazą", the usual cause is a
server that is not running, not a wrong address: start the PostgreSQL service (or
`pg_ctl -D <data directory> start`) and try again.

**Schema.**  The core and each module have a migration history of their own, each
in its own version table; `migrate` brings the core and every installed module to
the revision the code expects.  A schema change is a *new* revision in the history
of the part that owns the table, written by hand with `op.execute`.  The web
server checks at start that the core is where the code expects it and says so
plainly when it is not.

**Copies.**

```bash
python -m polish_law_toolkit kopia                       # pg_dump -Fc into data/kopie/, the last 5 are kept
python -m polish_law_toolkit kopia --przywroc FILE       # drops the database and restores it from the file
```

The dump reads a consistent snapshot, so it can be taken while servers and jobs
run.  Take one before a session that might do harm, and in particular before
`migrate` from a branch that is not merged: a revision the main branch does not
know stops its preflight, and a restore is then the only way back.  One database,
one server running the heavy jobs: an import lock is a lock of a process, not of
the database.

**Memory.**  Every PostgreSQL backend is a process of its own (on Windows ten to
thirty megabytes of private memory), and a machine that runs out of commit charge
takes the whole server down.  `python -m polish_law_toolkit pamiec --sprawdz` takes one
measurement and exits 1 when there is too little for a heavy step; `pamiec --csv
FILE` samples every two seconds.  The long operations (`przenies`, `kopia`) pause
below a threshold of free commit and stop cleanly below a lower one
(`POLISH_LAW_TOOLKIT_MEM_WARN_GB`, `POLISH_LAW_TOOLKIT_MEM_STOP_GB`).  The pools are small on purpose
and settable: `POLISH_LAW_TOOLKIT_POOL_SIZE`, `POLISH_LAW_TOOLKIT_POOL_OVERFLOW`,
`POLISH_LAW_TOOLKIT_POOL_TIMEOUT`.  Measure memory as the private memory of a process; a sum
of working sets counts shared pages many times.

**From SQLite, once.**  `python -m polish_law_toolkit przenies PATH/acts.sqlite3 [--wznow]`
moves a database of the last SQLite version (`user_version` 20) into PostgreSQL,
checks it before the first write, loads table by table with `COPY` and verifies
row counts and a digest of every table on both sides.  Stop the servers first.

## Commands

### Overview

```bash
python -m polish_law_toolkit migrate                                # bring the schema to what the code expects
python -m polish_law_toolkit import "Dz.U. 1992 nr 21 poz. 86"     # import an act
python -m polish_law_toolkit ujednolicone sprawdz                   # has the source a newer tekst ujednolicony?
python -m polish_law_toolkit serve                                  # start web interface at http://127.0.0.1:8000
```

`import` runs every **stage** the modules present offer, in order — the
general installation's is one, the tekst ujednolicony, first so the act is
readable within a minute.  A stage that fails is reported and the rest go on,
whether it returned its failure or raised it.  The import as a whole counts as
done (run status `ok`) only when at least one stage stored a text, and the
command exits 1 when it is not done or when any stage failed.

### All commands

| command | description |
|---------|-------------|
| `migrate` | Bring the database schema to the revision the code expects |
| `moduly` | The modules' states, and installing, switching and removing them |
| `kopia` | Back the database up with `pg_dump` into `data/kopie/`, or restore it |
| `pamiec` | Memory the database server needs; `--sprawdz` before a heavy step |
| `przenies` | One-off move of an old SQLite database into PostgreSQL |
| `find` | Search the ELI API for acts to import |
| `import` | Import an act: every stage the modules present offer |
| `list` | List imported acts |
| `search` | Full-text search across imported provisions |
| `show` | Print an act or one branch of it |
| `verify` | Re-check imported acts against their PDFs |
| `wizualna` | BETA: look at the PDF's pages themselves - unread ink, and what OCR sees line by line that the *stored* text lacks or changes |
| `reparse` | Re-read every stored text's PDF with today's parser, from the disk cache |
| `reprocess` | Redo the stages whose results an older version of a script produced |
| `regresja` | A snapshot of the parser over the download cache, or the difference between two |
| `serve` | Start the web browser interface |
| `export` | Export a text + kontrola as static HTML |
| `ujednolicone` | *(unified)* Check the source's tekst ujednolicony, archive new PDFs and read them; `stan`, `historia` |

A module present adds its own commands to this list; `python -m polish_law_toolkit
--help` shows what this installation has.  The database commands are described
under [Database](#database); the modules' commands in their own READMEs.

### Find acts in the ELI API

```bash
python -m polish_law_toolkit find --title "podatku od towarów"
python -m polish_law_toolkit find --publisher DU --year 2020
python -m polish_law_toolkit find --keyword "podatek"
python -m polish_law_toolkit find --limit 50
```

**Options:**
- `--title` — fragment of the title
- `--publisher` — DU or MP (default: DU)
- `--year` — publication year
- `--type` — act type (e.g. "Ustawa")
- `--keyword` — keywords to search
- `--limit` — number of results (default: 20)

### Import acts

```bash
python -m polish_law_toolkit import "Dz.U. 1992 nr 21 poz. 86"
python -m polish_law_toolkit import DU/2004/535 DU/1992/86
python -m polish_law_toolkit import "Dz.U. 1992 nr 21 poz. 86" -v
```

The stages come from the modules present, in their order, and what became of
each is recorded on the run, so the import page says where it stands rather
than only that it is going, and a stage that failed can be retried on its own.
With the general installation there is one, **tekst ujednolicony** (one PDF,
about a minute).

**Options:**
- `--tylko-tekst` — only one rendition, without any stage after it
- `--text-type` — force a rendition (U=consolidated, T=uniform, O=promulgated, I=original); implies `--tylko-tekst`
- `--max-pages` — only read the first N pages (for smoke tests); implies `--tylko-tekst`
- `--refresh` — re-download even where a cached copy is on disk
- `--bez-ocr` — do not read the pages left for OCR at the end (`wizualna AKT --zalegle` finishes them)
- `-v, --verbose` — report each pipeline stage
- `--data-dir` — where to keep the database and download cache

**Accepted reference formats:** `Dz.U. 1992 nr 21 poz. 86`, `Dz. U. z 2004 r. Nr 54 poz. 535`, `Dz.U. 2020 poz. 1325`, `DU/1964/296`, `WDU19920210086`, `M.P. 2019 poz. 1`

`--text-type` forces a rendition: `U` *ujednolicony* (default), `T` *jednolity*,
`O` *ogłoszony*, `I` *pierwotny*. Anything other than the consolidated text is
imported with a warning, because it does not include later amendments.

### Which acts need refreshing

Signals read off the database — no page asks the network to decide whether it
should warn you.  They are computed in one place (`polish_law_toolkit/completeness.py`,
with each module contributing its own), so the act list and the act's own pages
cannot disagree about the same act.

| signal | what it means | where it comes from |
|---|---|---|
| **rekord ELI zmieniony** | the Sejm edited this act's entry *after* the day we read its current text, so "stan na dziś" may not be | `acts.change_date` (API `changeDate`, recorded by the unified module's check) against the tekst ujednolicony's `parsed_at` |
| **plik inny niż u źródła** | the bytes we imported are not the bytes ELI serves now — every check, difference and citation stored against that text describes a withdrawn file | `act_texts.sha256` against the digest `verify --refresh` last saw |

The first is amber (`nieaktualne`): a `changeDate` moves for an editorial
correction to the record as readily as for a new text, and red is kept for an
answer that may be *wrong*.  The second is red — it is not an inference but a
measured mismatch.  A module that reconciles an act with the API in more depth
adds a signal of its own for a reconciliation grown old.

What none of them ever says is that an act **is** up to date. `change_date` is
only as fresh as the last check at the source, and the digest has been compared
only on the files somebody pointed `verify --refresh` at, so the act list
writes `nie sprawdzano` out loud rather than leaving silence to be read as a
clean bill of health.

```bash
python -m polish_law_toolkit ujednolicone sprawdz         # refresh the first, for every act
python -m polish_law_toolkit verify DU/1992/86 --refresh  # and record the second
```

### List imported acts

```bash
python -m polish_law_toolkit list
python -m polish_law_toolkit list podatek
```

**Options:**
- `query` — filter by title or address (optional)
- `--data-dir` — database location

### Search imported provisions

```bash
python -m polish_law_toolkit search "koszty uzyskania przychodów"
python -m polish_law_toolkit search "podatek" --act DU/1992/86
python -m polish_law_toolkit search "zmiana" --limit 50
```

**Options:**
- `query` — text to search for (required)
- `--act` — restrict to one act (optional)
- `--limit` — number of results (default: 20)
- `--data-dir` — database location

Full-text search, diacritic-insensitive, with snippets.

### Show an act or unit

```bash
python -m polish_law_toolkit show DU/1992/86
python -m polish_law_toolkit show DU/1992/86 --unit art_15/ust_1
python -m polish_law_toolkit show DU/1992/86 --max-depth 2
```

**Options:**
- `act` — act reference (required)
- `--unit` — unit path, e.g. `art_15/ust_1` (optional)
- `--max-depth` — only print units down to this depth (optional)
- `--data-dir` — database location

Prints an act or one branch of it in reading order.

### Verify imported acts

```bash
python -m polish_law_toolkit verify
python -m polish_law_toolkit verify DU/1992/86 DU/2004/535
```

**Options:**
- `act` — acts to check (optional; all imported acts when omitted)
- `--refresh` — fetch each PDF again instead of reading the cached copy, and
  record what the source is serving now
- `--data-dir` — database location

Re-checks stored acts against their PDFs without re-importing them. The importer records which PDF lines produced which unit, so every stored provision can be compared against exactly the lines behind it.

`--refresh` also answers a question nothing else can: the digest of the file
downloaded now is compared with the one we imported from, and **both** the
answer and the date are stored — so the interface can tell a file re-checked
and found identical from one nobody has looked at since. A mismatch is the one
hard proof that a copy is out of date, and it is the third signal under
[Which acts need refreshing](#which-acts-need-refreshing).

### Which script produced this, and doing it again

```bash
python -m polish_law_toolkit reprocess DU/1992/86 --only-stale --dry-run
python -m polish_law_toolkit reprocess DU/1992/86 --only-stale
python -m polish_law_toolkit reprocess --wszystkie --stage kontrola --only-stale
```

**Options:**
- `act` — acts to redo, or `--wszystkie` for every imported one
- `--stage` — one of the stages present (the core's `tekst`, `tozsamosc`, `kontrola`, and any a module adds); repeatable
- `--only-stale` — skip a stage whose artefacts already carry today's version
- `--dry-run` — print what would be redone and change nothing
- `--refresh` — re-download each PDF instead of trusting the disk cache
- `--yes` — required for a stage that can cost a person's verdicts

Every stage records which version of the script produced its result: the PDF
reader (`PARSER_VERSION`), the identity matcher and the checks themselves in
the core, and whatever stages a module adds.  They are separate constants, in
`polish_law_toolkit/provenance.py`, because they move at different rates — one shared
number would mark the whole library stale every time any of them changed,
which is the same as marking nothing.

The point of recording them is to make a defect attributable. A provision that
came out wrong is either a problem in today's code or the residue of code since
fixed, and until this existed there was no way to ask which; the only honest
answer was to rebuild the act and see whether it changed.

**No stamp means unknown.** Not "fine", not "old". Everything written before its
stage began recording a version carries `NULL`, and every place that shows it —
the "Czym to przetworzono" panel on `/kontrola`, the `parser_freshness` check,
this command's own output — says so in words (`nieznana wersja programu`) rather
than leaving a blank or drawing a dash. Any SQL looking for stale artefacts has
to read `version IS NULL OR version != ?`: a plain `!=` drops NULL silently.

The same thing is a button on each act (`/kontrola`) and one on the front page,
which sweeps the whole library for anything an older script produced.

### Start web interface

```bash
python -m polish_law_toolkit serve
python -m polish_law_toolkit serve --port 8000
python -m polish_law_toolkit serve --host 0.0.0.0 --port 3000
```

**Options:**
- `--host` — bind address (default: 127.0.0.1)
- `--port` — port number (default: 8000)
- `--data-dir` — database location

Starts the web browser interface at `http://127.0.0.1:8000` by default.

Everything the interface starts — fetching a text, checking the source for a
new one, re-reading or re-checking what is stored —
runs in the background and is listed at `/zadania`, named by what it does
rather than by the act it does it to. Heavy jobs hold one process-wide lock, so
at most one is working and the rest are queued behind it; the page keeps those
two apart, and so does the strip at the top of every page. Wherever a badge
would otherwise say a question is unanswered — `nie sprawdzono`, `nie
pobrano` — a job already queued to answer it says so instead.

### Export a text as static HTML

```bash
python -m polish_law_toolkit export DU/1992/86
python -m polish_law_toolkit export "Dz.U. 1992 nr 21 poz. 86" --out ./my-export
python -m polish_law_toolkit export DU/1992/86 --wydanie ujednolicony --zip
```

**Options:**
- `act` — act reference (required)
- `--out` — output directory (default: ./export/<publisher>-<year>-<position>)
- `--na` — export the version in force on this date (default: the current text)
- `--wydanie` — a rendition no date reaches: `ujednolicony` for the act's own current text, or a rendition code for a printing that was read and passed over
- `--zip` — also zip the output directory
- `--data-dir` — database location

Exports one text + its kontrola as static HTML for offline review.

## The pipeline

Importing an act is `polish_law_toolkit/full_import.py` — the stages the modules offer
(`Module.import_stages`), run in one order, each recording what it did on the
run (`import_runs.stats_json["etapy"]`) and none of them able to end the import
by failing.  Both the CLI and the web job go through it, so the two cannot
drift apart.  Reading **one text** is the graph below, which every stage that
fetches a PDF calls into.  A fuller map of the whole process — every entry
point, what each stage fetches and writes, the rendition ladders, and the
failures seen in a live database — is kept with the project's working notes,
which are not part of this repository.

`polish_law_toolkit/graph.py` is a LangGraph `StateGraph`:

```
resolve → fetch_metadata → select_rendition → download
        → extract → parse → validate → persist → verify
```

Each node either enriches the state or sets `error`; a conditional edge after
every node short-circuits to the end, so a failure is reported together with the
stage it happened in and nothing is written to the database. `validate` is the
cheap guard that runs before anything is stored; `verify` runs after, reading
the database back and checking it against the PDF. Runs are logged in
`import_runs`. Downloads are cached under `data/cache/`, so re-importing an act
does not re-fetch it. `persist` also records the provenance of every PDF line —
which unit it fed — which is what `verify` then compares against.

## How the PDF is read

`extract_text()` on these files loses exactly the information the structure
depends on, so `polish_law_toolkit/pdf/layout.py` works from the character level:

* **Type size classifies the line.** Body text is 12 pt, footnotes 10 pt, running
  headers and footers 9 pt, superscripts 6.5–8 pt. Annexes are set at 10 pt and
  are almost always tables, so they are stored verbatim rather than being forced
  into a structure they do not have.
* **Superscripts mean two different things.** A raised `[1]` is part of a unit's
  number; a raised `4)` is a footnote reference and is removed from the text and
  recorded against the unit. Footnotes are reassembled across page breaks.
* **Indentation carries the hierarchy.** Each nesting level sits one step further
  right, and a unit's own text always returns to a fixed column — so a line that
  starts *left* of the unit currently open closes it and continues its parent.
  That is precisely how a *część wspólna* is detected.

`polish_law_toolkit/parsing/builder.py` combines the marker at the start of a line with
that indentation. Neither signal suffices alone, and four guards settle the
ambiguous cases:

* a marker is only accepted at the indentation its level implies — this is what
  distinguishes a *tiret* from a sentence that merely begins with a dash;
* enumerations are homogeneous, and no unit nests inside one of its own kind, so
  a wrapped `a) i b) stosuje się` cannot open a litera inside a litera;
* numbering only moves forward, so `a)` after `c)` is running text;
* an ustęp opens a sentence, so a bare number followed by a lowercase word is an
  ordinal the line broke before, not a marker. A Polish ordinal is written
  exactly like an ustęp number — *w terminie do końca 18. miesiąca* — and
  nothing else separates the two: the indentation is a continuation's either
  way, and 18 follows 1 as happily as 2 does. Read as a marker it opens an
  `ust. 18` that then swallows the real ust. 2 to ust. 6, because they no
  longer move the numbering forward.

Line breaks are joined with the hyphen resolved against the act's own vocabulary:
`uzasadnie-` + `nie` becomes *uzasadnienie* because the act uses that word
elsewhere, while `celno-` + `skarbowego` keeps its hyphen because *skarbowego*
stands as a word of its own.

### Two ways of setting the same act

The indentation that carries the hierarchy is not set the same way in every
decade, and getting the convention wrong destroys enumerations silently.

The Sejm's **modern** texts indent the line a unit starts on and return its
continuation flush left, so a line starting further left than the unit currently
open closes it — which is exactly how a *część wspólna* is recognised. The
**older** texts do the reverse: the marker hangs out to the left and the text is
indented beneath it. Read with the wrong assumption, a punkt sits a step deeper
than its ustęp's content column is believed to be, no open unit owns that
column, and the whole list is taken for running text and folded into the
provision that introduced it.

The two are told apart by what follows a marker: under the modern convention
roughly two lines in five return flush left, under the older one almost none
ever do — 39–43% against under 1%, which is a separation rather than a
judgement call. Where markers are outdented, the ladder is also built
differently: clustering every left edge would count the continuation columns as
levels of their own, and the columns are not tidy either — in one older text
punkty begin at both x=79 and x=85 while a *część wspólna* dash sits at x=72
between them. Taking the commonest column *per kind of unit*, in nesting order,
gives one column per level by construction.

One more thing follows from the same asymmetry. Where text is indented from its
marker, a continuation falls *between* its own level's column and the next, so
rounding it to the nearest column decides by a couple of points which level it
lands on: a litera at x=106 wrapping to x=120 is nearer 106 than the next column
at 136 by two points, and its second line was being handed to the punkt above it
as a *część wspólna* — a sentence lost from one provision and invented in
another. Rounding up instead names the level whose content column it actually
is.

Reading the older convention on its own terms more than doubles the units
recovered from a text set that way, and stops the next comparison reporting
provisions as added when they had been there all along.  The modern texts are untouched by any of it, and no difference anywhere is
unexplained.

## Interface

Each module may bring an area of the interface of its own, told apart by an
accent colour and a switch in the header; the front page sends a reader to the
first of them that is on.  In the general installation that is **Teksty
ujednolicone** (`/ujednolicone…`): the Kancelaria's current text of each act,
and which PDFs the source has served of it — described page by page in the
unified module's `README.md`.  Search, the job queue, an act's own pages, the
explanations and the settings are the core's and shared by every area.

* `/act/{publisher}/{year}/{position}` — **the whole act on one page**, with a
  contents sidebar linking to anchors within it; annexes hang off the end behind
  a disclosure, since they are bulky verbatim tables
* `/act/.../stan` ("Stan i działania") — what we hold of the act, what is
  missing and the one button that fetches or rebuilds each part; processing
  again what is on disk is kept apart from fetching from the network
* `/act/.../przeglad` ("Do przejrzenia") — the review queues, each card saying
  which scale its count is at — this version, or the whole act.  The core's
  are kontrola importu and poprawki; a module adds its own
* `/act/.../metadane` (`/act/.../akt` redirects here) — everything about the
  act other than its text: every stored rendition with its own kontrola
  (collapsed behind a disclosure — the verdict and the "Dotyczy wydania" line
  stay visible, the checks themselves are one click away), footnotes, margin
  notes, and references
* `/act/.../kontrola` — every difference from the PDF, side by side against the
  original file, approvable and paged; each check says what it measured, links
  to its own evidence whether it passed or failed, and can be marked **zbadane**
  when it failed and somebody has been through it.  `?kind=orphan` shows the PDF
  lines that reached no unit at all — the finding `orphan_lines` counts and
  could not previously show
* `/act/.../poprawka` — the correction editor: one article's PDF lines in file
  order, each with the provision it reached, and one of them open at a time
  with the parser's own answer already in the box.  Reachable from a
  difference card, from a line that reached no unit at all, and from the
  provision itself in the reading view
* `/act/.../poprawki` — every correction made to this act: what was changed,
  what the parser had read instead, which finding it was an answer to, and how
  that fragment has been read at every parse since
* `/act/.../unit/{path}` — one unit with its subtree, breadcrumbs and
  previous/next navigation (`/act/DU/1964/296/unit/art_505-1a`)
* `/search?q=…&act=…` — full-text search, diacritic-insensitive, with snippets
* `/zadania` — every background job, running or queued, and `/importy/{id}` —
  one run and where each of its stages got to
* `/objasnienia` — what each check compares and what its failure means, and the
  vocabulary each module adds
* `/ustawienia/moduly` — the modules panel (see [Modules](#modules)), beside a
  settings tab for each module that has settings
* `/api/acts`, `/api/acts/{…}`, `/api/acts/{…}/unit/{path}`, `/api/search` — JSON
* `/api/unified/{…}` — the publications of an act's tekst ujednolicony as JSON;
  `/api/unified/{…}/html?wersja=N[&download=1]` — that text (the current one, or
  publication N) as one dependency-free HTML file of nested lists
* `/stan.json` — what the status strip shows, as JSON

Every act page carries a **completeness strip** when the act is missing
something: what is missing, what that costs — the consequence, not a restatement
— and the one action that fills the largest gap.  It renders nothing at all when
the act is complete and freshly reconciled, because a banner that is always
there is furniture rather than a warning.  Three severities, and the difference
between the first two matters: *brak* is something whose absence makes an answer
wrong, *nieaktualne* means nobody has asked the API lately, and those are not the
same thing.

**One act, one downloader.**  Every control that fetches something claims the
act it is fetching before its job is started (`Database.claim_run`), and a
second request for an act already being fetched is sent to watch the run that
is fetching it instead of starting another.  Two runs over one act is that act
downloaded twice: they queue behind the same lock, and the later one re-fetches
and re-parses everything the earlier has just written, over the top of it.  The
claim is held in `import_runs.target` — the act, normalised, so the same
ustawa asked for as `DU/1992/86` and as `Dz.U. 1992 nr 21 poz. 86` is one
claim — and enforced by a unique index rather than by whoever remembers to look
first. 

Every page carries a **status strip** when there is something to say: an import
in progress, or a job waiting its turn.  It refreshes in place
through one inline script, and the reason for it is that the two pages which
used to reload themselves with `<meta http-equiv="refresh">` did so under a
reviewer mid-correction.  Every page is server-rendered and correct without
any of its scripts, and **the static export carries none of them.**

### Settings

Settings follow one rule of precedence: **environment > stored file >
built-in default**.  The settings pages write `data/settings.json`, ignored by
git; a value pinned in the environment is shown as pinned and the form will not
take it, rather than accepting a change the next restart would discard. 

## Is the import correct?

The test suite guards the *parser*; it says nothing about the act you just
imported. That is answered separately, and **provision by provision**.

The importer records which PDF lines produced which unit, so every stored
provision can be compared against exactly the lines behind it. Three checks
follow from that, and together they cover every way text can go wrong:

| check | catches |
|---|---|
| `unit_match` | a provision that does not say what its own lines say |
| `orphan_lines` | a line of the PDF that reached no unit at all |
| `line_order` | text stored under the wrong unit, twice, or out of sequence |

The third is the one a whole-act diff cannot make: misfiled text is still
present, and still matches, so only its position gives it away. Six further
checks — `coverage`, `article_order`, `unit_text`, `footnote_refs`,
`unique_paths`, `page_ranges` — guard the structure around it, `corrections`
reports the hand corrections on this edition that have not been carried into
it or have stopped applying, and
`section_sequence` asks whether an article's ustępy run 1, 2, 3 at all: a gap
there is often a repealed ustęp the consolidated text simply stopped printing,
which is a thing to tick off, and sometimes the hole an ordinal misread as a
marker leaves behind. All run on every
import and on demand with `polish_law_toolkit verify`, and all are recorded, passing ones
included. An act with no stored checks reads as **"nie sprawdzono"**, never as a
pass.

Every one of those asks whether *this* document was read consistently with
itself, and that turns out to be a question a broken reader can pass. The
tekst jednolity of the VAT announced on 2023-07-07 lost 145 articles — every
one from art. 107 to the end of the act — to a `„` on page 266 that never
closed, and `coverage` still read 99.99%, `orphan_lines` found none,
`line_accounting` balanced 14 874 lines of 14 874, and `article_recount`
reported 216 headings of 216, because it folds quotations exactly as the
parser does and so was blind in exactly the same place. The text was all
there; it was under the wrong provisions.

`articles_lost` is the check that does not need the PDF, the geometry, or any
agreement with the parser: it asks the version of the act stored before this
one which articles it had. An article never leaves a Polish statute — it
is repealed, and every consolidated text after that goes on printing its
designation with `(uchylony)` — so a missing designation is never the law
speaking, only our reading of it. A run of provisions the typesetter collapsed
onto one line (`Art. 29-36`) counts as all the articles it spans, so a later
edition printing them apart is not a loss — without that the PIT alone would
report a false one, its 2000 consolidation printing `art. 27c-27e` where the
2010 one prints the three apart.

Over the fifty consolidated texts on file it fires on seven, stays quiet on
forty-two and cannot be asked of one — the earliest, which has nothing before
it. Four of the seven were already known to be misread; the other three are
small and had gone unnoticed, which is the point of a check that needs no
agreement with the parser to find them.

A failing check can be **settled** without being made to pass: `☑ zbadane`
records that somebody looked into it and what they found. The verdict is keyed
to the finding — the check's name, what it measured and everything it found — so
it survives a re-import that finds the same thing and comes back unreviewed the
moment the finding changes, exactly as an approved difference does. Without it,
twenty-one lines could only ever be red or green, a version somebody had worked
through looked identical to one nobody had opened, and a permanently red line is
one a reader learns to skip — along with the twenty that matter.

Every check is explained at `/objasnienia#kontrole`: what it compares, what its
failure means, and where to look. That was the one vocabulary in the interface
with no glossary entry, which made "Rozliczenie wierszy ⚠" a verdict with
nowhere to look it up.

Two further checks ask a different question, and only of a *version* — is this
the same act as the one imported before it? `identity` fails while any pairing
the matcher proposed between this text and its predecessor is neither
confident nor confirmed; `chain` fails when a version was reconciled against a
predecessor it no longer has, which is what an out-of-order or repeated import
leaves behind. Neither can be asked of an act's first version, which has
nothing to reconcile against, or of one that carries its identity forward
from the version it was built from rather than reconciling it — recorded inapplicable rather than passing
silently, the same as the nine PDF checks are for a version with no PDF.

### Differences are labelled, never hidden

Most differences are transformations the importer makes deliberately. Each is
labelled with the rule that explains it, so the ones nothing explains stand out —
a label only sorts and groups, and every difference is stored and shown either
way.

Across the four acts the parser is exercised on, and across every consolidated
text of the Corporate Income Tax Act, **no difference anywhere is unexplained**,
no orphan lines are left, and every PDF's line sequence is reproduced exactly.
Each version is checked against its own PDF, and each resolves to the file it
was parsed from with a matching `sha256`.

### Reviewing and approving

`/act/.../kontrola` puts each difference side by side, the PDF text on the left
and the database on the right, with the whole provision and its neighbours as
context — and, next to it, **the original PDF itself**, opened at the page and
scrolled to the passage.

Both text columns are the importer's reading of the file; the embedded PDF is the
file. It is served from our saved copy rather than re-fetched, so its `sha256`
matches the one recorded at import — provably the bytes that were parsed. The
link carries `#page=` (every viewer), `#zoom=` to scroll to the line (Chrome,
Edge, pdf.js) and `#search=` as a bonus (pdf.js and Acrobat; Chrome ignores it),
and the card prints the phrase so Ctrl+F works regardless. Approving one records a judgement; approving a kind settles all of them
at once. **Until a difference is approved, its provision carries a mark in the
reading view** — so an unreviewed act cannot be mistaken for a checked one.

Approvals are keyed to the content of the difference rather than to row ids, so
they survive a re-import: identical differences stay approved, one whose text
changed comes back unreviewed.

### Correcting the reading, not only judging it

Approving a difference says it is acceptable. It cannot say *this is wrong, and
here is what it should be* — and for the commonest finding of all that is the
only thing worth saying. `reattached` reports that the parser took a line off
the unit its indentation named and filed it under another; the reviewer could
agree, or leave it red, and nothing else.

A **correction** is the fifth kind of thing a person can record here, and the
only one that changes a reading rather than judging one. Four things can be
said, and between them they cover what goes wrong:

| | |
|---|---|
| *Należy do* | the line's words belong to this provision, not the one it reached |
| *Zaczyna przepis* | this line opens this unit — how a provision the parser never saw comes into being |
| *Nie zaczyna przepisu* | it opens nothing — how one the parser invented goes away |
| *Brzmi* | the line reads differently from what the file gave us |

with a fifth, *brzmienie jednostki*, as the escape hatch for what the lines
cannot express.

**Nothing is written into `units`.** A correction is stored beside them, keyed
on the *content* of the line it concerns, and replayed at every parse: the
`correct` stage of the import graph matches each one to its line and hands it
to the tree builder, which consults it at the three points where it decides
anything about a line. Everything downstream then sees one consistent tree —
`source_lines` records the corrected line-to-unit mapping, so the evidence
pane's *trafił do* column tells the truth, and `verify` computes its
differences against the corrected units, so **a correction that fixed a
finding makes the finding go away** rather than needing an approval on top of
it.

Two things follow from replaying rather than overwriting. A correction
survives a re-import, which deletes every unit and every source line of the
text. And the parser's own reading is rebuilt from the file every time, so it
is never lost: a correction sits *beside* it, not over it, and both can always
be shown.

Recording a correction and carrying it into the stored text are kept apart.
Recording is one INSERT and shows its effect at once, because the editor
re-parses the document it is already holding; carrying it in rebuilds the
edition and is a background job. Until it runs, the correction is **zapisana,
nie naniesiona** — a state of its own, because the stored text is not yet what
anybody agreed to, and the `corrections` check says so.

### What the parser read, and what it reads now

A correction that could not be shown against the reading it overrode would be
an unexplained edit. So each carries the parser's reading **frozen at the
moment it was made**, the parser version that produced it, and the finding it
answered — the check's own sentence, copied, because a fingerprint lapses with
its finding and *what was this an answer to* does not.

What the parser says **now** is a separate record: one row per correction per
parse, written by the pipeline whether the correction could be placed or not.
That is what answers *how has this fragment been read over time*, across
versions of the parser, without anybody having kept a note — and it is what
shows the moment the parser caught up, after which the correction is marked
**zbędna** and can be withdrawn.

Nothing is overwritten and nothing is deleted. Changing one's mind writes a new
row pointing at the old one; withdrawing sets a date. The chain of rows over
one line *is* the history of what was decided about it.

A correction that stops matching **lapses out loud**. The line it was anchored
to reads differently now, so it is not applied — and it says so, on the page
and in the check, because somebody's work quietly ceasing to work is the one
outcome this must not produce.

### A look at the page itself (BETA)

Every check above compares the database with the lines the parser read, so none
of them can notice a defect that arose in the PDF's text layer: a wrong
character map, a line the classifier dropped, text drawn as a picture. The
visual check (`polish_law_toolkit/visual/`) renders each page with `pypdfium2` and asks two
things that do not depend on that reading. **Layer 1:** with every line the
parser kept and every shape it saw painted out, is there ink left on the page,
and where? **Layer 2:** does Tesseract find words - above all *numbers*, amounts
and dates - that the stored text lacks? A dropped digit changes what a provision
says while every word around it still matches, which is exactly what a
word-overlap score cannot see.

It is soft and marked BETA everywhere it appears: its result lives in its own
table (`page_visual`), is drawn on `/kontrola` links each
flagged page to a view with the ink boxed on the page image, and moves no
verdict, badge or queue. A stamp or a signature is a false alarm it cannot tell
from a dropped line. Layer 2 needs the `tesseract` binary and the Polish model
(`apt install tesseract-ocr tesseract-ocr-pol`); without them the check says
"OCR niedostępny" instead of passing. On Windows the installer (`winget install UB-Mannheim.TesseractOCR`) ships no Polish model and does not touch `PATH`; the program finds `tesseract.exe` in `Program Files` and looks for `pol.traineddata` in `data/tessdata` first (gitignored, readable by whatever process runs the server), then `TESSDATA_PREFIX`, then `%LOCALAPPDATA%\tessdata`. The import measures the ink at once and leaves
the OCR of every page to a `wizualna` job that queues itself right after it (about 1.5 s a
page), so a long code does not hold the import lock; until it has run the check says
"OCR w kolejce" and is never shown as passed. `polish_law_toolkit import` reads the queued pages itself
at the end (`--bez-ocr` leaves them), and `polish_law_toolkit wizualna <act> [--strony 2-5,9] [--zalegle]`
does it by hand - as does the "Kontrola wizualna" section of an act's *Stan i
działania* page, which shows per stored version whether the check exists, which
script version (`VISUAL_VERSION`) produced it, and starts the same job with or
without OCR and for a page range. 

### Why per-unit, and not a whole-act diff

An earlier version aligned the whole act in one diff. It was slow, it had to
guess afterwards which provision a difference belonged to, and it was *wrong*: it
reported a gap of a hundred-odd words where there is none, the passage being
stored correctly and the whole-act alignment having simply matched those words
elsewhere. Comparing per unit finds no difference there, because there is none.

Per-unit diffs are also faster, each being a few dozen tokens.  Thoroughness
cost nothing.

## Tests

```bash
python -m pytest
```

The suite runs offline - nothing in it reaches the internet - but it needs a local
PostgreSQL: `POLISH_LAW_TOOLKIT_TEST_DATABASE_URL` in `.env` names the server, and each run
makes a database of its own on it (cloned from a template the Alembic migrations
built) and drops it afterwards.  A missing address is an error, not a skip.
Structural expectations are written against the real
wording of provisions in three acts chosen for how differently they are built —
the Corporate Income Tax Act (article → ustęp → punkt → litera → tiret), the VAT
Act (dział → rozdział, five indentation levels, fifteen annexes) and the Code of
Civil Procedure (część → księga → tytuł → dział → rozdział → oddział → artykuł →
paragraf, with superscript-indexed numbering). `tests/fixtures/` holds page
excerpts of those PDFs; the import pipeline is exercised end to end against them
through a stub transport.

The visual check's OCR is cut off the same way (`no_tesseract`), so the suite takes
the same time with or without the binary installed.

Each module's tests live in its own directory (`tests/` under the module in
`polish_law_toolkit/modules/`); the core's are the rest.  `pytest.ini` collects both.  What a module leaves to be checked
by hand is listed in its own `docs/`.

## Known limits

* **Annexes are not decomposed.** They are tables far more often than prose, so
  each `Załącznik nr N` is stored as one unit whose text preserves the original
  line breaks. Inventing an editorial structure for them would be wrong.
* **Margin annotations are approximate.** The Sejm sets notes about amendments
  not yet in force in a narrow margin column; they are captured into
  `margin_notes` and shown as best-effort, and their line order can be imprecise
  where two columns sit side by side. The `Opracowano na podstawie:` note, which
  identifies the exact version imported, is read reliably.
* **A code produces a lot of routine differences.** The Code of Civil Procedure
  reports them in the thousands, almost all the same superscript rendering (`[1]`
  in the PDF, `¹` in the database). They are approvable a kind at a time, and the
  unfiltered review page shows the first 200 with a pointer to filter.
* **One line break in a thousand stays ambiguous.** A hyphen at a line end
  occasionally resolves the wrong way (`po-uczeniem`), where the correct reading
  needs a dictionary rather than the act's own vocabulary.
* **The typesetting is occasionally wrong at the source.** The VAT act prints
  `Art. 96b. 1.Szef ...` with no space after the ustęp number; the parser
  tolerates that, but such glitches are found by reading the output, not by
  reasoning about the format.
* **HTML renditions are refused, not silently imported**, since for older acts
  they carry a different (original) version of the act.
* **`l` and `1` are not always distinguishable.** In one consolidated text an
  ustęp numbered with a lowercase `l`, following `j` and `k`, is set in a face
  where it reads as a `1`, and the parser takes it at face value.
