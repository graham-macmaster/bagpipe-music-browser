# Phase 1: Extraction Core Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A command-line tool that turns local PDFs/photos of pipe music into per-tune PDFs plus a JSON index, with measured accuracy on real pages.

**Architecture:** A pure pipeline package (`bagpipe.extraction`): ingest, normalize, analyze (Claude vision), group into books, assemble tunes, split. It reads and writes a local work directory and knows nothing about databases, web servers or cloud storage, so later phases call the same functions from a job queue.

**Tech Stack:** Python 3.13 (managed by uv), Pydantic 2, Anthropic Python SDK, pypdfium2, Pillow, pillow-heif, OpenCV (headless), natsort, pytest, ruff, mypy.

**Spec:** `docs/superpowers/specs/2026-12-03-bagpipe-music-browser-design.md`

## Phase roadmap

| Phase | Delivers | Plan |
| --- | --- | --- |
| 1 | Extraction core, CLI, accuracy eval | this document |
| 2 | Postgres data model, tune identities, search API | written after Phase 1 |
| 3 | Google sign-in, Drive + Picker, job queue, Message Batches, Docker Compose | later |
| 4 | Web UI: add music, search, library, tune view, stand mode | later |
| 5 | Review UI: boxes, metadata, attribution, identity merge/split | later |

Phase 1 comes first because extraction accuracy on real pages is the biggest risk, and it needs no Google setup.

Deferred from the pipeline in the spec: matching against books you already have and tune identity linking (Phase 2); Message Batches pricing (Phase 3); cross-checking titles against printed index pages (Phase 2, informed by the eval results).

## Global Constraints

- Python `>=3.13,<3.14`. All code under `backend/`; run commands from `backend/`.
- PDF rendering uses `pypdfium2`, NOT PyMuPDF as the spec says: PyMuPDF is AGPL, which would constrain a future public service. Task 1 updates the spec.
- Models: first pass `claude-sonnet-5-5`, escalation `claude-opus-5-5`; both configurable. Prices per 1M tokens (input, output): (2.00, 10.00) and (4.00, 20.00).
- Page images sent to the model are at most 2576 px on the long edge.
- A budget cap is enforced; a cost estimate is shown and confirmed before any API call.
- Tune types: `march`, `retreat_march`, `strathspey`, `reel`, `jig`, `hornpipe`, `slow_air`, `piobaireachd`, `waltz`, `polka`, `other`.
- Piobaireachd `parts` = ground + variations.
- A page is attributed to `book`, `loose` or `unknown`. A book is never required.
- Never commit scans, page images or anything derived from them (copyright). Never commit API keys.
- Automated tests never call the live API.
- Conventional Commits, subject at most 50 chars, no agent co-author trailer. ASCII only in text.
- Work on branch `gmacmast/phase-1-extraction-core`.

## Review Focus

1. Phone photo stored sideways with an EXIF orientation tag: page comes out upright (Task 2).
2. Files named `IMG_9.jpg`, `IMG_10.jpg`: pages keep numeric order, so continuations stitch correctly (Task 2).
3. Flat scan with no visible page edge, or a photo where edge detection is unsure: nothing is cropped away (Task 3).
4. Model returns a box that is inverted, out of bounds or empty: clamped or dropped, and the page is flagged, never a crash (Task 4).
5. Two tunes with the same title, or titles containing `/`, `:` or accents: no file is overwritten or written outside the output directory (Task 7).

## File Structure

```text
backend/
  pyproject.toml
  src/bagpipe/
    cli.py                  # argparse entry point `bagpipe`
    extraction/
      types.py              # all shared models
      ingest.py             # source files -> page images
      normalize.py          # deskew, perspective, contrast
      analyze.py            # Claude page analysis, escalation
      cost.py               # pricing, estimate, budget
      books.py              # per-page book attribution
      assemble.py           # regions -> tunes
      split.py              # tune PDFs and index.json
      pipeline.py           # orchestration and resume cache
  eval/
    score.py                # golden-set scoring
    README.md               # how to label pages
    golden/                 # gitignored
  tests/                    # mirrors the modules; conftest.py draws synthetic pages
.github/workflows/ci.yml
```

---

### Task 1: Project scaffold and shared types

**Files:**

- Create: `backend/pyproject.toml`, `backend/src/bagpipe/__init__.py`, `backend/src/bagpipe/extraction/__init__.py`, `backend/src/bagpipe/extraction/types.py`, `.gitignore`, `.github/workflows/ci.yml`
- Modify: `docs/superpowers/specs/2026-12-03-bagpipe-music-browser-design.md` (PyMuPDF -> pypdfium2, with the license reason)
- Test: `backend/tests/test_types.py`

**Interfaces:**

- Produces (Pydantic models and StrEnums in `types.py`, all with `extra="forbid"`):

```python
class TuneType(StrEnum): ...        # values from Global Constraints
class PageKind(StrEnum): COVER, TITLE, INDEX, MUSIC, OTHER
class Attribution(StrEnum): BOOK, LOOSE, UNKNOWN
class Confidence(StrEnum): HIGH, MEDIUM, LOW

class Box: x0: float; y0: float; x1: float; y1: float   # fractions 0..1 of the page
class TuneRegion:
    box: Box; title: str | None; composer: str | None; arranger: str | None
    tune_type: TuneType | None; time_signature: str | None; parts: int | None
    continues_from_previous: bool; continues_on_next: bool
    confidence: Confidence
class BookHint: title: str | None; editor: str | None; volume: str | None
class PageAnalysis:
    kind: PageKind; printed_page_number: str | None; book_hint: BookHint | None
    tunes: list[TuneRegion]; flags: list[str] = []
class Page: seq: int; source_name: str; source_page: int; image_path: Path
class Book: key: str; title: str; editor: str | None; volume: str | None; is_partial: bool
class PageResult: page: Page; analysis: PageAnalysis | None; error: str | None
                  attribution: Attribution; book_key: str | None
class Segment: page_seq: int; box: Box
class Tune:
    id: str; segments: list[Segment]; title: str; composer: str | None; arranger: str | None
    tune_type: TuneType | None; time_signature: str | None; parts: int | None
    confidence: Confidence; attribution: Attribution; book_key: str | None
    printed_page_number: str | None; flags: list[str]; file: str | None = None
class Index: books: list[Book]; pages: list[PageResult]; tunes: list[Tune]; cost_usd: float
```

- [ ] **Step 1: Branch and install tooling**

Run: `git checkout -b gmacmast/phase-1-extraction-core && brew install uv && uv python install 3.13` Expected: `uv --version` prints a version.

- [ ] **Step 2: Create `pyproject.toml`** with `requires-python = ">=3.13,<3.14"`, src layout, script `bagpipe = "bagpipe.cli:main"`, the Tech Stack dependencies, dev group (`pytest`, `ruff`, `mypy`), `mypy --strict`. Create `.gitignore` covering `.venv/`, `__pycache__/`, `.env`, `.claude/settings.local.json`, `backend/work/`, `backend/eval/golden/`.

- [ ] **Step 3: Write the failing test**

```python
def test_tune_types_match_spec():
    assert [t.value for t in TuneType] == [
        "march", "retreat_march", "strathspey", "reel", "jig", "hornpipe",
        "slow_air", "piobaireachd", "waltz", "polka", "other"]

def test_models_reject_unknown_fields():
    with pytest.raises(ValidationError):
        Box(x0=0, y0=0, x1=1, y1=1, z=1)
```

- [ ] **Step 4:** Run `uv run pytest -q`. Expected: FAIL (import error).
- [ ] **Step 5:** Implement `types.py`.
- [ ] **Step 6:** Add CI running `uv run ruff check`, `uv run ruff format --check`, `uv run mypy src`, `uv run pytest -q` in `backend/`. Run the same four locally. Expected: all pass.
- [ ] **Step 7:** Update the spec line, then commit: `chore: scaffold backend and extraction types`

---

### Task 2: Ingest sources into page images

**Files:**

- Create: `backend/src/bagpipe/extraction/ingest.py`
- Test: `backend/tests/test_ingest.py`, `backend/tests/conftest.py`

**Interfaces:**

- Produces:
  - `class IngestError(Exception)`
  - `count_pages(sources: list[Path]) -> int`
  - `ingest(sources: list[Path], out_dir: Path) -> list[Page]` writes `out_dir/0001.png`, ... (RGB). A directory in `sources` expands to its supported files.
- Supported: `.pdf .jpg .jpeg .png .heic`, case-insensitive. PDFs render at 300 dpi.
- Order: sources in the order given; files within a directory in natural order.

- [ ] **Step 1: Write the failing tests** (fixtures draw all files with Pillow into `tmp_path`)

```python
def test_pdf_pages_become_numbered_images(two_page_pdf, tmp_path):
    pages = ingest([two_page_pdf], tmp_path / "out")
    assert [(p.seq, p.source_page, p.image_path.name) for p in pages] == [
        (1, 1, "0001.png"), (2, 2, "0002.png")]
    assert count_pages([two_page_pdf]) == 2

def test_exif_orientation_is_applied(sideways_jpeg, tmp_path):  # 200x100, orientation=6
    [page] = ingest([sideways_jpeg], tmp_path / "out")
    assert Image.open(page.image_path).size == (100, 200)

def test_directory_uses_natural_order(tmp_path):  # IMG_10.jpg, IMG_9.jpg
    ...
    assert [p.source_name for p in pages] == ["IMG_9.jpg", "IMG_10.jpg"]

def test_heic_is_decoded(heic_file, tmp_path):
    assert len(ingest([heic_file], tmp_path / "out")) == 1

@pytest.mark.parametrize("name,data", [("bad.pdf", b"nope"), ("bad.jpg", b""), ("a.docx", b"x")])
def test_unreadable_or_unsupported_input_names_the_file(tmp_path, name, data):
    (tmp_path / name).write_bytes(data)
    with pytest.raises(IngestError, match=name):
        ingest([tmp_path / name], tmp_path / "out")
```

- [ ] **Step 2:** Run `uv run pytest tests/test_ingest.py -q`. Expected: FAIL.
- [ ] **Step 3:** Implement with `pypdfium2`, `PIL.ImageOps.exif_transpose`, `pillow_heif.register_heif_opener()`, `natsort`. A password-protected PDF also raises `IngestError`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(extraction): ingest PDFs and images`

---

### Task 3: Normalize pages

**Files:**

- Create: `backend/src/bagpipe/extraction/normalize.py`
- Test: `backend/tests/test_normalize.py`

**Interfaces:**

- Produces: `normalize(image: Image.Image) -> Image.Image` and `normalize_page(page: Page, out_dir: Path) -> Page` (same `seq`, new `image_path`, saved as JPEG quality 92).
- Behavior, in order:
  1. Perspective-correct only if a convex 4-corner contour covers at least 50% of the frame AND its inside is clearly lighter than outside. Otherwise leave geometry alone.
  2. Deskew by the median angle of long near-horizontal lines (staves), only for angles within +/-10 degrees and above 0.2.
  3. Flatten uneven lighting (divide by a large-kernel background estimate).
- No margin cropping beyond step 1.

- [ ] **Step 1: Write the failing tests** (`staff_page()` fixture draws staves and a title on white)

```python
def test_rotated_page_is_deskewed():
    out = normalize(staff_page().rotate(4, expand=True, fillcolor="white"))
    assert abs(estimate_skew(out)) < 0.5

def test_photographed_page_is_cropped_to_the_paper():
    out = normalize(on_dark_table(staff_page(size=(1000, 1400))))  # warped onto dark bg
    assert abs(out.width / out.height - 1000 / 1400) < 0.05

def test_flat_scan_with_boxed_content_is_not_cropped():
    page = staff_page(size=(1000, 1400), border_box=True)
    assert normalize(page).size == page.size

def test_blank_page_survives():
    blank = Image.new("RGB", (800, 1000), "white")
    assert normalize(blank).size == (800, 1000)
```

`estimate_skew(image: Image.Image) -> float` is public in `normalize.py`.

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement with `cv2` (`findContours`/`approxPolyDP`/`warpPerspective`, `HoughLinesP`, `divide`).
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(extraction): normalize scanned pages`

---

### Task 4: Analyze a page with Claude

**Files:**

- Create: `backend/src/bagpipe/extraction/analyze.py`, `backend/src/bagpipe/extraction/cost.py`
- Test: `backend/tests/test_analyze.py`, `backend/tests/test_cost.py`

**Interfaces:**

- `cost.py`:
  - `PRICES: dict[str, tuple[float, float]]` from Global Constraints
  - `usage_cost(model: str, input_tokens: int, output_tokens: int) -> float`
  - `estimate_cost(page_count: int) -> float` = per page: first pass (7000 in, 3000 out) plus 20% escalation of the same size. This gives $0.0528 per page.
- `analyze.py`:
  - `class AnalysisError(Exception)` with attribute `cost_usd: float`
  - `class PageAnalyzer: __init__(self, client: anthropic.Anthropic, model: str = "claude-sonnet-5-5", escalation_model: str = "claude-opus-5-5")`
  - `PageAnalyzer.analyze(self, image_path: Path) -> tuple[PageAnalysis, float]` (analysis, USD spent)
- Request: `client.beta.messages.create` with `max_tokens=16000`, `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`, `thinking={"type": "adaptive"}`, `output_config={"effort": "medium", "format": {"type": "json_schema", "schema": ...}}`, content = base64 JPEG image block then the instruction text. Do not use forced `tool_choice` (400 on these models).
- The schema is derived from a wire model equal to `PageAnalysis` minus `flags`, except that boxes are **pixel coordinates of the sent image**; every object has `additionalProperties: false` and all properties required (nullable where optional). Verify the installed SDK's `anthropic.transform_schema` produces this before relying on it.
- Convert pixel boxes to fractions, clamp to 0..1. Drop a region narrower or shorter than 2% and add flag `invalid_box`.
- Escalate (once) when the first pass has any `LOW` region, any dropped box, `MUSIC` kind with no tunes, `stop_reason` of `max_tokens` or `refusal`, or unparseable output. Cost includes both calls (price by `response.model` when it is in `PRICES`, else the requested model). If escalation also fails, raise `AnalysisError`. If escalation succeeds but is still `LOW`, keep it and add flag `needs_review`.
- API errors (`anthropic.APIError`) propagate as `AnalysisError`; rely on SDK retries.
- The instruction text must state: this is Highland bagpipe music; what each field means; tune type vocabulary; parts definition including piobaireachd; one region per tune covering title through last staff; continuation flags for tunes cut by the page edge, with a null title on a continuation lacking one; report only what is printed or evident, null otherwise; `book_hint` only from visible evidence (cover, title page, running header/footer), null for loose or handwritten sheets.

- [ ] **Step 1: Write the failing tests** using a `FakeClient` whose `beta.messages.create` returns queued responses and records kwargs

```python
def test_cost():
    assert usage_cost("claude-sonnet-5-5", 1_000_000, 1_000_000) == 12.0
    assert estimate_cost(100) == pytest.approx(5.28)

def test_pixel_boxes_become_fractions(page_jpeg):          # 1000x2000
    client = FakeClient([reply(box=(100, 200, 900, 1000))])
    analysis, spent = PageAnalyzer(client).analyze(page_jpeg)
    assert analysis.tunes[0].box == Box(x0=0.1, y0=0.1, x1=0.9, y1=0.5)
    assert len(client.calls) == 1 and spent > 0

def test_large_image_is_downscaled(tmp_path): ...          # long edge sent == 2576, boxes still correct
def test_low_confidence_escalates(page_jpeg): ...          # calls[1]["model"] == "claude-opus-5-5"
def test_still_low_after_escalation_is_flagged(page_jpeg): ...   # "needs_review" in flags
def test_bad_boxes_are_clamped_or_dropped(page_jpeg):
    client = FakeClient([reply(box=(-50, 0, 5000, 1000))])
    assert PageAnalyzer(client).analyze(page_jpeg)[0].tunes[0].box.x1 == 1.0
    inverted = reply(box=(900, 900, 100, 100))
    analysis, _ = PageAnalyzer(FakeClient([inverted, inverted])).analyze(page_jpeg)
    assert analysis.tunes == [] and "invalid_box" in analysis.flags

@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_unusable_reply_twice_raises_with_cost(page_jpeg, stop):
    with pytest.raises(AnalysisError) as e:
        PageAnalyzer(FakeClient([bad(stop), bad(stop)])).analyze(page_jpeg)
    assert e.value.cost_usd > 0
```

Fill each `...` body with the assertion named in its comment.

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. Read the JSON from the first `text` block (thinking blocks may precede it) only after checking `stop_reason`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(extraction): analyze pages with Claude`

---

### Task 5: Attribute books and assemble tunes

**Files:**

- Create: `backend/src/bagpipe/extraction/books.py`, `backend/src/bagpipe/extraction/assemble.py`
- Test: `backend/tests/test_books.py`, `backend/tests/test_assemble.py`

**Interfaces:**

- `class SourceHint(StrEnum): AUTO, BOOK, PAGES, LOOSE`
- `attribute_books(results: list[PageResult], hint: SourceHint = SourceHint.AUTO, book_title: str | None = None) -> tuple[list[PageResult], list[Book]]`
- `assemble_tunes(results: list[PageResult]) -> list[Tune]`

Attribution rules:

- `book_title` given: every page is that book.
- `LOOSE`: every page is `loose`.
- Otherwise pages are grouped by normalized hint title + volume (casefold, strip punctuation).
- A page with no hint inherits a book only if it is from the same PDF source as hinted pages that all agree, or hint is `BOOK` and the import has exactly one book. Separate photos never inherit from neighbours: they become `unknown`.
- `is_partial` is true when hint is `PAGES`, or the numeric printed page numbers of the book have gaps or start above 5.

Assembly rules:

- A region with `continues_from_previous` joins the open tune from the page with `seq - 1` when both pages have the same attribution and book_key and the titles do not conflict (one is null, or equal when normalized).
- An orphan continuation becomes its own tune with flag `orphan_continuation`.
- `continues_on_next` with no match adds flag `incomplete`.
- Metadata: first non-null across segments; confidence: lowest. A missing title becomes `Untitled (page N)` (N = seq) with flag `untitled`.
- Tune id: `t0001`, ... in page then top-to-bottom order.

- [ ] **Step 1: Write the failing tests** (helpers `page(seq, source="a.pdf", hint=None, printed=None, tunes=[])` and `region(...)` in the test file)

```python
def test_same_pdf_pages_inherit_the_book(): ...         # cover hint + 2 bare pages -> 1 book, all BOOK
def test_bare_photo_is_unknown_not_guessed(): ...       # IMG_2.jpg without hint -> UNKNOWN
def test_one_import_can_hold_two_books_and_loose(): ... # hint=LOOSE separately -> all LOOSE
def test_gap_in_page_numbers_marks_partial(): ...       # printed 34, 36 -> is_partial
def test_tune_spanning_two_pages_is_one_tune():
    tunes = assemble_tunes([page(1, tunes=[region("Lament", on_next=True)]),
                            page(2, tunes=[region(None, from_prev=True)])])
    assert [(t.title, [s.page_seq for s in t.segments]) for t in tunes] == [("Lament", [1, 2])]
def test_orphan_continuation_is_flagged(): ...
def test_failed_page_between_breaks_the_chain(): ...    # error page at seq 2 -> "incomplete"
```

Write each `...` body asserting the outcome in its comment or name.

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement both modules.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(extraction): group books and assemble tunes`

---

### Task 6: Pipeline with resume and budget

**Files:**

- Create: `backend/src/bagpipe/extraction/pipeline.py`
- Test: `backend/tests/test_pipeline.py`

**Interfaces:**

- `class BudgetExceeded(Exception)`
- `run_pipeline(sources: list[Path], work_dir: Path, analyzer: PageAnalyzer, *, hint: SourceHint = SourceHint.AUTO, book_title: str | None = None, budget_usd: float = 10.0) -> Index`
- Layout: `work_dir/raw/`, `work_dir/pages/`, `work_dir/cache/<sha256 of the normalized image>.json` (analysis + cost).
- A cached page is not re-analyzed. `AnalysisError` records `PageResult.error` and continues; it is not cached.
- Stop before a new call once spent plus `estimate_cost(1)` would exceed `budget_usd` (raise `BudgetExceeded`; cache is kept, so a rerun with a higher budget resumes). `Index.cost_usd` counts all spend, including cached pages and failures.

- [ ] **Step 1: Write the failing tests** with a fake analyzer that counts calls

```python
def test_rerun_uses_cache(two_page_pdf, tmp_path): ...      # second run: 0 calls, same tunes
def test_one_bad_page_does_not_stop_the_rest(...): ...      # page 1 raises -> error set, page 2 analyzed
def test_budget_stops_and_rerun_resumes(...): ...           # budget=0.06, $0.05 each: 1 call then raises; higher budget: 1 more call
```

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit: `feat(extraction): resumable pipeline with budget`

---

### Task 7: Split tunes and add the CLI

**Files:**

- Create: `backend/src/bagpipe/extraction/split.py`, `backend/src/bagpipe/cli.py`, `backend/README.md`
- Test: `backend/tests/test_split.py`, `backend/tests/test_cli.py`

**Interfaces:**

- `safe_name(text: str) -> str`: NFC, replace `/ \ : * ? " < > |` and control characters with `-`, strip leading dots and spaces, max 80 chars, `untitled` if empty. Accents are kept.
- `write_outputs(index: Index, out_dir: Path) -> Index`: one PDF per tune (one PDF page per segment, cropped with 1% padding) and `out_dir/index.json`; returns the index with `Tune.file` set (relative path).
- Paths: `Books/<book title>/tunes/<id> - <title>.pdf`; `Loose Sheets/tunes/...`; `Unknown/tunes/...`. The id prefix keeps names unique.
- CLI: `bagpipe extract SOURCES... --out DIR [--hint auto|book|pages|loose] [--book-title T] [--budget 10] [--yes]`; `main(argv: list[str] | None = None) -> int`. Prints page count and estimate, asks `Proceed? [y/N]` unless `--yes`. Declined: exit 1, no API call. `IngestError`/`BudgetExceeded`/missing credentials: one-line message, exit 2. Ends with tunes found, pages failed, cost. Exit 3 if any page failed.

- [ ] **Step 1: Write the failing tests**

```python
def test_hostile_and_duplicate_titles(tmp_path):
    index = make_index(tmp_path, titles=["../../etc: A/B", "Màiri", "Màiri"])
    out = write_outputs(index, tmp_path / "out")
    files = [(tmp_path / "out" / t.file).resolve() for t in out.tunes]
    assert len(set(files)) == 3
    assert all(f.is_relative_to((tmp_path / "out").resolve()) and f.exists() for f in files)

def test_multi_page_tune_gives_multi_page_pdf(tmp_path): ...    # len(PdfDocument(f)) == 2
def test_declining_makes_no_api_calls(monkeypatch, two_page_pdf, tmp_path): ...
```

Book titles go through `safe_name` too; cover that in the first test with a book titled `..`.

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement; write PDFs with Pillow (`save_all=True`, `resolution=300`). README: install, `ant auth login` (or `ANTHROPIC_API_KEY`), usage, that output contains copyrighted material and stays local.
- [ ] **Step 4:** Run the full suite plus ruff and mypy. Expected: PASS.
- [ ] **Step 5: End-to-end run on real pages.** Ask Graham for about 10 representative files (clean scans, phone photos, a multi-tune page, a multi-page tune, a loose sheet) and approval to spend (about $0.50). Run `uv run bagpipe extract <files> --out work/e2e`. Open every output PDF and compare with the source; fix cropping or ordering defects, adding a regression test for each.
- [ ] **Step 6:** Commit: `feat(cli): split tunes into files with an index`

---

### Task 8: Golden-set accuracy eval

**Files:**

- Create: `backend/eval/score.py`, `backend/eval/README.md`
- Test: `backend/tests/test_score.py`

**Interfaces:**

- Golden case: `eval/golden/<case>/source/*` plus `expected.json` = `{"tunes": [{"title", "tune_type", "time_signature", "parts", "pages": [seq]}]}`.
- `score(expected: list[dict], actual: list[Tune]) -> dict[str, float]` with keys `recall`, `precision`, `title`, `tune_type`, `time_signature`, `parts`, `pages`. Tunes match one-to-one on `difflib` ratio >= 0.8 of casefolded, accent-stripped titles; the field scores are the share of matched tunes that agree exactly (title: casefolded equality).
- `uv run python -m eval.score [--model M]` runs every case, prints a table and total cost, and asks before spending.

- [ ] **Step 1: Write the failing tests**

```python
def test_perfect_match_scores_one(): ...
def test_missed_and_invented_tunes():     # 2 expected; 1 found + 1 invented
    result = score(expected, actual)
    assert (result["recall"], result["precision"]) == (0.5, 0.5)
def test_empty_actual_does_not_divide_by_zero(): ...
```

- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `score.py` and document labelling in `eval/README.md`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** With Graham, label at least 20 pages and run the eval for both models (with approval to spend). Report recall, precision, per-field accuracy and cost per page. Use this to decide whether the model defaults stand and whether estimate_cost needs correcting; record the numbers in `eval/README.md`.
- [ ] **Step 6:** Commit: `test: add golden-set accuracy eval`
