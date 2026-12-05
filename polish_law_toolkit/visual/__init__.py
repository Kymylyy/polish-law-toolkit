"""A check on an import that looks at the page instead of at the parser (BETA).

Every other check compares the database with `doc.lines`, which is what
pdfplumber read - so a defect born in the PDF's text layer (a wrong ToUnicode
map, a line the classifier dropped, text drawn as a picture, a scan) is on both
sides of every comparison and invisible to all of them.  This package renders
each page to pixels and asks two questions that do not depend on that reading:

* layer 1 (`ink`): once every line the parser kept and every shape it saw is
  painted over, is there ink left on the page?  Where, and how much?
* layer 2 (`ocr`, `compare`): does a second reader - Tesseract - find words and
  numbers on the page that the stored text lacks?

Both layers are soft: the result is stored in `page_visual`, drawn beside the
other checks with a BETA mark, and moves no badge, queue or verdict.  The
thresholds below are a first guess, to be set from real acts.
"""

#: Stamped on every stored page, so a row written by a reader whose thresholds
#: have since moved can be told from one written by today's.
#: 0.5.0: each finding carries the OCR block it was read in (`align.attach_blocks`).
VISUAL_VERSION = "0.5.0"

#: Resolution pages are rendered at for the ink comparison.  100 dpi keeps a
#: 200-page act in seconds and still resolves 9-pt type as dark strokes.
DPI = 100

#: A pixel darker than this (0 black - 255 white) is ink.
INK_LEVEL = 160

#: How far beyond a line's own box, in points, the painted-over area reaches:
#: antialiasing and descenders spill past the glyph metrics pdfplumber reports.
LINE_MARGIN_PT = 2.0

#: The same allowance around a drawn shape (a rule, a frame, a picture).
GRAPHIC_MARGIN_PT = 1.5

#: The rule printed under the running head of a consolidated text ("(c)Kancelaria
#: Sejmu" and the page counter) is a bar this thin, this wide and this high on
#: the page: painted out like a drawn shape, because the parser discards it but
#: it is no part of the text.  Measured on the whole library (K18.5): it was
#: all the ink left on 1,093 of 1,136 pages with any, ~98.5% of the alarms past
#: `MAX_UNREAD_INK`.  Thin and wide is what a rule is; a formula drawn as a
#: picture is taller, because its numerator and denominator are joined to the bar.
RULE_MAX_HEIGHT_PT = 3.5
RULE_MIN_WIDTH_PT = 80.0

#: ...and only in this share of the page height from the top, where the head is.
#: A bar of the same shape in the body (the fraction bar of a formula) is exactly
#: the thing this layer exists to find.
RULE_BAND = 0.12

#: Residual ink smaller than this, in pixels at `DPI`, is noise: a speck of
#: antialiasing on the edge of a painted box, not a missing word.
MIN_BLOB_AREA = 14

#: Residual specks this close together sideways, in pixels, are one blob - the
#: words of a single unread line must not be reported as nine findings.
BLOB_JOIN_PX = 9

#: A page whose unread share of ink exceeds this is worth a person's look.
#: 0.5 %, chosen once the running-head rule was painted over (K18.5): at 1 % the
#: corpus kept 3 pages, all of them images of formulae, and at 0.5 % it keeps 4 -
#: the same kind, plus one more formula the stricter cut no longer lets through.
MAX_UNREAD_INK = 0.005

#: Words OCR found that the stored text lacks, per page, past which a page is
#: worth a look - the rule for a page compared as a whole (`ocr_method`
#: `strona`) and for rows written before lines were compared one by one.
#: Absolute rather than a share: measured on the four excerpts (30 pages),
#: Tesseract invents at most two such words a page, and a share of ~300 words
#: would tolerate a whole dropped line.
MAX_OCR_MISSING_WORDS = 4

#: Resolution Tesseract reads at.  Measured on a 10-page excerpt: 150 dpi read
#: the running head and body as well as 200 and cost the same ~1.4 s a page, so
#: the higher setting buys nothing here.
OCR_DPI = 150

#: An OCR word below this confidence is not believed enough to be reported as
#: missing from the text: Tesseract is least sure exactly where it is wrong.
OCR_MIN_CONFIDENCE = 60

#: How much of a word has to match a word of the stored page for the two to be
#: the same word misread (`difflib` ratio).  Below this, it is a different word.
OCR_WORD_SIMILARITY = 0.8

#: Who reads a page's words with Tesseract, and when.  `OCR_NOW`: this process,
#: before the call returns - the command and the job that finishes the queue.
#: `OCR_QUEUE`: nobody yet - the import measures the ink, which takes a few
#: hundredths of a second a page, and leaves the page `w_kolejce` for a
#: `wizualna` job; an import of a 400-page code would otherwise hold the lock
#: that keeps two imports of one act apart for ten minutes.  `OCR_OFF`: the
#: layer was not asked for.
OCR_NOW, OCR_QUEUE, OCR_OFF = "teraz", "kolejka", "nie"

# ---------------------------------------------------------------- stored lines
#
# From here on, the thresholds of the comparison with the *stored* lines
# (`align`).  A first approximation, to be set from real acts - see
# `docs/pomiary.md`.

#: An OCR word at least this sure is believed enough to be called a finding of
#: the first rank (`mocne`); between `OCR_MIN_CONFIDENCE` and this it is a hint.
OCR_STRONG_CONFIDENCE = 85

#: How far outside a stored line's box, in points, an OCR word's centre may fall
#: and still be that line's: Tesseract's box hugs the glyphs and the stored box
#: is the line's extent.  Wider sideways than up and down, for the same reason
#: `ink.BLOB_JOIN_PX` is: two lines are two lines.
ALIGN_MARGIN_X_PT = 3.0
ALIGN_MARGIN_Y_PT = 1.5

#: The share of a line's stored words OCR must have found for the line to count
#: as read: below it the line is so garbled (or so differently cut) that the
#: words around the mismatch say nothing about it.
LINE_READ_MIN = 0.6

#: Below this share of a page's OCR words falling inside any stored line's box
#: the page is not aligned with the stored text (a rotated page, a shifted
#: crop box) and is compared as a whole, as before.  Only judged from this many
#: words: a page with a caption on it proves nothing.
PAGE_ALIGNED_MIN = 0.5
PAGE_ALIGN_MIN_WORDS = 30

#: A running head belongs in the top or bottom band of the page - this share of
#: its height; one found anywhere else is body text filed as page furniture.
EDGE_BAND = 0.12

#: A stored line of at least this many words with no OCR word at all is worth
#: reporting: either text the page does not show or text OCR could not read.
UNCOVERED_MIN_WORDS = 3

#: A share of dark pixels inside a box at or below this is "no ink": the stored
#: line is drawn in white, hidden or duplicated rather than merely unread.
NO_INK_SHARE = 0.002

#: A page with no stored line at all that OCR nevertheless reads this many
#: confident words on is a page the import lost entirely (a scan with no text
#: layer, a page the reader skipped), however the picture is drawn.
UNRECORDED_PAGE_MIN_WORDS = 10

#: A page keeps at most this many findings, worst first.
MAX_FINDINGS_PER_PAGE = 40

#: A character the text layer decodes wrongly shows up as a character OCR keeps
#: reading as another: reported when the text has the character at least
#: `CHAR_EVIDENCE` times, one other character is what OCR saw in more than
#: `CHAR_DISAGREEMENT` of them, and that happened on `CHAR_MIN_PAGES` pages -
#: a single misread proves nothing and a single page may be one bad scan.
CHAR_EVIDENCE = 20
CHAR_DISAGREEMENT = 0.5
CHAR_MIN_PAGES = 3

#: The levels of confidence a finding carries, strongest first.  `potwierdzone`
#: is never stored: `vote` raises a finding to it at read time, from the
#: differences PDFium found (a second reader agreeing is not a property of the
#: page but of the latest verification).  `wyjasnione` is not a degree of
#: belief but a different thing: something the OCR showed and the program
#: accounts for itself (a `1` read as an `l`, two words read without the gap).
#: It is stored so that a person can look at what the program explained away on
#: the OCR's word alone (K18.1) instead of it vanishing without a trace.
LEVELS = ("potwierdzone", "mocne", "wskazowka", "wyjasnione", "poprawione", "informacja")
