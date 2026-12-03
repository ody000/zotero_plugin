# Zotero Paper-Reading Plugin — Design Report

*CSCI 1377 final project (Ziqi Shen, Jean Yoo). Written 2026-11-14 after reviewing the proposal and a design-review ("grill-me") session. Presentation: Dec 15.*

This is the reference for **what we decided and why**, **what has to be built**, and **what is still open**. No work is assigned here on purpose.

---

## 1. Scope in one paragraph

A Zotero plugin that **highlights the important sentences in a paper automatically the first time its PDF is opened**, color-coded by *what kind* of sentence it is (Contribution / Method / Result), in the style of Scim (Fok et al., IUI 2023). A thin JS plugin handles Zotero; a local Python server does the work: parsing the PDF, ranking sentences with Scim's rules (fully local, no external API), and computing highlight rectangles. Glossary (Goal 2) is the first stretch goal. Cornell notes (Goal 3) is the second stretch goal, and its minimal fallback is Zotero's existing notes pane.

---

## 2. Feasibility verdict

| Question | Answer |
|---|---|
| Can we do "JS wrapper + Python backend"? | **Yes.** The plugin is a thin TypeScript layer (similar tooling to our A4 Obsidian plugin: esbuild/TS). It sends the PDF's file path to a local Python HTTP server and turns the JSON it gets back into **native Zotero highlight annotations**. We never render highlights ourselves: they show up in the reader, sync, filter, and export like normal annotations. |
| Why does Python need to exist? | **PDF text extraction with coordinates.** PyMuPDF gives each word's bounding box in a few lines. Doing this in JS means working with pdf.js internals, which is the JS-heavy work we want to avoid. |
| How much compute for surprisal (original idea)? | Small. A paper is about 10–15k tokens, and one forward pass of a small LM costs about 2 × params × tokens FLOPs. On our Intel i9 CPU: ~10–30 s (GPT-2 small) to ~3–5 min (1.5B model) per paper, done once and cached. **We are no longer using surprisal** (see §3, Q1). |
| Do we need OSCAR / a GPU cluster? | **No.** Nothing in the final design needs a GPU. OSCAR's SLURM queue would make a live plugin harder, not easier. |
| Do we need an API? | **No.** Decided 2026-12-01: the pipeline runs entirely on the local machine; no external LLM API. |
| Note on closed APIs and surprisal | Commercial APIs (Anthropic, OpenAI chat) don't return per-token log-probabilities for the text you send in, so true surprisal can't come from them. This was one reason to switch approach. |
| Machine caveat | Ziqi's Mac is **Intel** (i9-9880H, 16 GB). PyTorch stopped shipping Intel-Mac builds after 2.2.2. The current design needs **no torch**. Keep it that way, or pin carefully if local ML is ever added. Same problem with **PyMuPDF 2.x** (it depends on `onnxruntime`, which has no Intel-Mac builds), so the server pins `pymupdf>=1.28,<2` (1.28.2 installed). |
| Zotero version | Installed: **Zotero 10.0.9**. Checked on 2026-11-14: `windingwind/zotero-plugin-template`'s manifest declares `strict_min_version 8.0` and `strict_max_version 11.*`, so 10.x is supported. Still smoke-test on day one. |

---

## 3. Decision log

| # | Question | Decision | Why |
|---|---|---|---|
| Q1 | What's the "importance" signal? Is surprisal right? | **Drop surprisal.** Raw surprisal rewards noise (equations, citations, numbers, extraction junk) and gives *low* scores to formulaic key sentences ("we show that…"). | Surprising ≠ important in scientific prose. |
| Q2 | Which method? | **Scim-style faceted highlighting:** each sentence is labeled by facet, and the top ones are highlighted with one color per facet and a cap per section. | Published HCI prior work with its own user study; the colors tell the reader *why* a sentence is highlighted. |
| Q3 | How are sentences chosen? | **Local rules, no LLM.** Tier 1 = Scim's released runtime rules (author-voice gate, cue words, section bonus, paragraph discount); tier 2 = extra local rules (reported findings, topic sentences) ranked below Scim's. Scim's MiniLM may be added later as a local facet labeller. | Runs fully locally. Scim's own released code scores mainly with rules; its public MiniLM weights add at most +0.09 per sentence. |
| Q3a | Baseline / fallback? | **TextRank** (not built yet): a comparison baseline, and a fallback for papers where no rule fires (e.g. an introduction with no "we"). | Model-free and local. |
| Q4 | How does the Python backend run? | **Revised 2026-12-01: the plugin starts it** (`plugin/src/modules/server.ts`, macOS + Linux). It reuses a server that already answers `/health` (e.g. one started by hand with `--reload`), otherwise runs `server/.venv/bin/python -m uvicorn app:app`, creating `.venv` with `uv sync` on first run, and stops it when Zotero quits. Originally: start by hand. | No terminal needed for normal use; manual start still works for server development. |
| — | (Clarification) Did the A4 Obsidian plugin launch a server? | No. It was pure TS calling CourtListener's **remote** API through their SDK. Our server is different: we write it, and it runs on our own laptop. | — |
| Q5 | Trigger and lifecycle | **Auto-run on first open** of a PDF, plus a right-click **"Highlight this paper"** item and an **auto-run on/off** setting. "Only once" = skip if the attachment already has annotations tagged `auto-highlight`; the server also caches per PDF hash. **"Remove auto-highlights"** deletes them all (needed for tuning and re-runs). A "Highlighting…" notice shows while it runs. | No custom database needed: the annotations themselves are the record. |
| Q5a | How many colors? | **3 colors, 4 labels.** Contribution (Objective + Novelty) = purple, Method = blue, Result = green. The finer label is kept in the annotation comment (e.g. "Contribution · novelty"). Use **Zotero's built-in palette colors** (not yellow, which Zotero uses by default for manual highlights). | Fewer colors = less to decode while skimming. Objective and Novelty answer the same question ("what is this paper claiming to contribute?"). Zotero's sidebar filters by color/tag, which gives facet toggles for free. Verify in the Scim paper how it presented its four facets before citing it. |
| Q6 | PDF parsing | **PyMuPDF** with our own heuristics. GROBID (Docker) is Plan B if section or sentence detection is poor. Test papers: a **mix of one- and two-column**. | Pure Python, fast, fits the single-server setup. |
| Q7 | Highlight density | **Revised 2026-11-30:** every sentence any rule fires on is ranked; the plugin's density setting (dropdown 5/10/15/20%, **default 15%**) takes the top share. Spread rules: a section holds at most 1.2 × density × its own sentence count, and each pick in a paragraph lowers the rest of that paragraph by 1.0 (Scim paper §5.3). **Abstract is skipped.** Originally: equal per-section caps of 1.2 / #sections, which starved long sections. | Density only re-slices one ranking; long sections aren't starved; more paragraphs get covered. |
| Q8 | Goals 2 vs 3 priority | **Glossary (Goal 2) before Cornell notes (Goal 3).** Glossary reuses the server, and its UI is a read-only list. Definitions come from the paper itself (the sentence where each term is defined), extracted locally. Goal 3 = all-new editable JS UI, and overlaps with Zotero notes. Goal 3's minimal fallback = **use Zotero's native notes pane** (zero work). | Same research story ("AI-assisted skimming and comprehension"). Related work: ScholarPhi (Head et al., CHI 2021). |
| Q9 | Evaluation | **Our own user study is on hold.** If needed, do a **qualitative analysis**: e.g. side-by-side Scim-rule vs TextRank highlights on a few papers, plus a design walkthrough against Scim. Cite Scim's user study as **motivation** for the design, not as evidence that *our* implementation works. | Two-person team, short timeline; the plugin is the main deliverable. |
| Q10 | How many files? | **7 hand-written files**: 6 flat Python files in `server/` + 1 TypeScript file (`plugin/src/modules/highlighter.ts`) on top of the plugin template. Split a file only when it grows past ~400 lines. See §10. | A first scaffold had 33 hand-written files, which is unmanageable for two people in four weeks. Files follow what gets debugged together. |
| Q11 | Who writes the JS? | **Done (v1, 2026-11-14): Claude wrote `highlighter.ts` (~340 lines) and a minimal stub `app.py`.** Type-checked and the server tested with curl, but **not yet run inside Zotero**. Originally proposed as: Claude writes the JS layer (~250–330 lines incl. template edits; +80–120 for the glossary pane), *after* the JSON contract is fixed, developed against stub mode; we run `npm start` to verify. **Pending:** check CSCI 1377's AI-code policy and disclose it in the presentation. | The JS is Zotero-API glue, not the research contribution (that's `pdf.py`, `scoring.py`, `pipeline.py`). |

---

## 4. Architecture

```
Zotero 10 (JS plugin, thin)                    Python server (localhost, started by the plugin)
─────────────────────────────                  ──────────────────────────────────────────────
Reader tab opens (or "Highlight this paper")
  ├─ already has `auto-highlight` annots? → stop
  └─ POST /highlight {pdf_path, density} ───→  1. Parse PDF (PyMuPDF): words + bounding boxes
                                               2. Sections, skip abstract, cut References,
                                                  drop headers/footers/captions/equations,
                                                  rejoin hyphenated words, two-column reading order
                                               3. Split into sentences (e.g. pysbd)
                                               4. score_sentences() → ranking of all sentences
                                                    • tier 1: Scim's rules • tier 2: extra local rules
                                               5. Top density share (budget = density × #sentences);
                                                  proportional section cap, paragraph penalty
                                               6. Sentence → words → one rect per line;
                                                  flip y to bottom-left origin; sortIndex
                                               7. (not yet) cache by PDF hash
  ← JSON list of highlights ←─────────────────
Save each as a Zotero highlight annotation
(color by facet, comment = facet · why, tag `auto-highlight`)
```

**Shared contract (fix this in week 2 before splitting up):** request = PDF path + density. Each highlight in the response carries: page index, list of rectangles (PDF points, bottom-left origin), sentence text, facet, fine label, short reason, sort index. Once this is fixed, both sides can be built and tested independently (JS against a stub that returns fixed JSON; Python with `curl`).

### 4.1 Data flow and formats between files

![Data flow between files](dataflow.svg)

*(Source: `docs/dataflow.svg`. Numbers match the steps below. Solid arrows = the main request path; dashed = side paths.)*

| # | From → To | How | What flows (fields) |
|---|---|---|---|
| 1→2 | `highlighter.ts` → `app.py` | HTTP `POST /highlight`, JSON | **HighlightRequest** `{ pdf_path: str, density: float (0.05–0.20), force: bool }`. `force=true` only from the "Highlight this paper" menu (skips cache, replaces old auto-highlights). |
| — | `highlighter.ts` ↔ `app.py` | HTTP `GET /health` | `{ status: "ok", scorer: "scim-rules" }`; on startup the plugin starts the server if nothing answers. |
| 2 ↔ cache | `app.py` / `pipeline.py` ↔ `server/.cache/` | JSON file on disk | Key = `sha256(pdf bytes) + density + scorer`. A hit returns the stored **HighlightResponse** and skips steps 3–6. |
| 2→3 | `app.py` → `pipeline.run()` → `pdf.extract()` | Python call | `pdf_path`, `density`, `force` |
| 3→4 | `pdf.py` → `scoring.py` | Python objects | **Document** `{ pages: [{index, width, height}], sections: [{ title, is_abstract, sentences: [{ id, text, words }] }] }`. **Word** `{ page, x0, y0, x1, y1, line }` in PyMuPDF coords (**top-left origin**). The scorer only receives the body (no abstract) as `[{ title, sentences: [(id, text)] }]` plus a target count N. |
| 4→5 | `scoring.py` → `pipeline.select()` | Python objects | Ranked **candidates: [Selection]**. **Selection** `{ sentence_id, facet: contribution\|method\|result, label: objective\|novelty\|method\|result, why: str, rank: int }`. Ask the scorer for ~1.5 × N so the caps don't run it dry. |
| 5→6 | `pipeline.select()` → `pdf.geometry()` | Python objects | **chosen: [Selection]**: a subset, ≤ density × #body sentences, ≤ 1.2 / #sections per top-level section, abstract skipped, no backfill. |
| 6→send | `pdf.geometry()` → `app.py` | Python objects → JSON | **[Highlight]**, each `{ sentence_id, page_index, rects: [[x1, y1, x2, y2]], sort_index: "PPPPP\|OOOOOO\|TTTTT", text, facet, label, why }`. Rects are in PDF points, **bottom-left origin** (y flipped here). A sentence that crosses a page break becomes **two** Highlights, because a Zotero annotation lives on one page. |
| send→7 | `app.py` → `highlighter.ts` | HTTP response, JSON | **HighlightResponse** `{ highlights: [Highlight], scorer, cached: bool, stats: { n_sentences, n_selected, ms } }` |
| 7→DB | `highlighter.ts` → Zotero | Zotero JS API | One **Zotero annotation** per Highlight: `{ type: "highlight", color: facet color, text, comment: "Result — why…", position: { pageIndex, rects }, sortIndex, tags: ["auto-highlight"] }` |

**Conventions that keep the halves in sync**

- **Sentence `id`** is a single integer counter across the whole paper, assigned in `pdf.extract()`. Everything downstream (Selection, Highlight) refers to sentences only by this id.
- **Coordinates:** top-left origin *inside* `pdf.py` (PyMuPDF), bottom-left origin *everywhere outside it* (flip in `geometry()`). Units are PDF points throughout.
- **Facet vs label:** `facet` (3 values) drives the color, and `label` (4 values) is the finer tag kept in the comment. The server never sends colors; `highlighter.ts` maps facet → color.
- **The JSON shapes (request, response, Highlight) are the contract.** They are defined twice, as Pydantic models in `server/app.py` and TypeScript types in `highlighter.ts`; keep both in sync. The Document and Selection objects are internal to Python and can change freely.

---

## 5. Work to be done (unassigned)

### Plugin / JS side (Goal 1) — all in `plugin/src/modules/highlighter.ts` + template edits
*v1 written by Claude (Q11); still to verify inside Zotero. Course AI-code policy check pending.*
- [ ] Scaffold from `windingwind/zotero-plugin-template`; confirm it loads on **Zotero 10.0.9** (`strict_max_version`); set up hot reload.
- [ ] On startup: `/health` check → Zotero notice if the backend is down.
- [ ] Hook for when a reader opens → find the PDF attachment item and its file path.
- [ ] Skip if the attachment already has `auto-highlight` annotations.
- [ ] POST to `/highlight` with path + density; handle timeout and error; show a "Highlighting…" notice.
- [ ] Turn each result into a Zotero highlight annotation: position (page + rects), text, color, comment, tag, **sort index** (Zotero needs a specific string format, roughly `page|char-offset|top`; check against Zotero source/docs).
- [ ] Menu items: **"Highlight this paper"**, **"Remove auto-highlights"**.
- [ ] Settings pane: density (dropdown → slider later), auto-run toggle, server URL.
- [ ] Build and install the `.xpi` on the demo machine.

### Server / Python side (Goal 1)
- [ ] `uv` project + FastAPI app: `/health`, `/highlight`, stub mode. → `app.py`
- [ ] PyMuPDF extraction: words + boxes, two-column reading order, top-level section detection, abstract detection, References cutoff, header/footer/caption/equation filtering, rejoining hyphenated words. → `pdf.py`
- [ ] Sentence splitting + mapping sentence text back to word boxes → one rect per line. → `pdf.py`
- [ ] Coordinate conversion (y' = page_height − y) and sort-index values. **Day-one test:** one hard-coded rectangle shows up in the right place in Zotero. → `pdf.py` (+ `app.py` stub)
- [ ] Selection logic: density budget, per-section cap (1.2 / n), abstract skip, no backfill. → `pipeline.py`
- [ ] Placeholder scorer (TextRank via `sumy`, or first sentence per paragraph). → `scoring.py`
- [ ] Cache by PDF hash + density. → `pipeline.py`
- [ ] Test set: ~5–10 papers, mix of one- and two-column (include the Assignment 2 Nature paper). → `papers/`
- [ ] Tests for geometry and selection rules. → `test_core.py`

### Tuning (after integration)
- [ ] Tune the rules and density on the test set; compare against TextRank.

### Stretch 1 — Glossary (Goal 2)
- [ ] `/glossary` endpoint: extract key terms + their defining sentences from the paper, locally. → `scoring.py` + `app.py`
- [ ] A reader side-panel section that renders the list; clicking a term jumps to its sentence (optional). → `highlighter.ts`

### Stretch 2 — Cornell notes (Goal 3)
- [ ] Minimal: use Zotero's native notes pane (nothing to build).
- [ ] Full: custom sidebar + bulk export (only if far ahead).

### Wrap-up
- [ ] Qualitative analysis (if needed): Scim-rule vs TextRank highlights on 2–3 papers, design comparison with Scim.
- [ ] Presentation and live demo (server started beforehand on the demo laptop).

---

## 6. Suggested phase plan (no owners)

| Dates | Milestone |
|---|---|
| Nov 14–15 | Placeholder plugin shell loads on Zotero 10; empty FastAPI `/health`; agree on the JSON contract. |
| Nov 16–22 | End to end with the **placeholder scorer**: open PDF → TextRank highlights appear as Zotero annotations. Coordinate flip and sort index verified. Remove/re-run menu items working. |
| Nov 23–29 | Thanksgiving (buffer). |
| Nov 30–Dec 6 | Scim rules + tier-2 rules in; facets and colors; density setting; caps; tuning on the test set. |
| Dec 7–14 | Polish; stretch glossary if Goal 1 is solid; qualitative analysis; slides. |
| Dec 15 | Presentation. |

---

## 7. Risks and mitigations

| Risk | Mitigation |
|---|---|
| Two-column reading order / extraction junk ruins sentences | Debug-PDF script; check visually on mixed test papers; GROBID as Plan B. |
| Highlights mirrored or offset on the page | Day-one single-rectangle test; y-flip; watch for rotated pages and crop boxes. |
| Sort index format wrong → annotations listed out of order or rejected | Copy the format from Zotero source; Python computes it. |
| Rules miss important sentences (e.g. findings without "we") | Tier-2 rules; candidate rules from the literature review; compare with TextRank. |
| Template incompatible with Zotero 10 | Low: the template declares 8.0–11.*. Smoke-test on day one anyway. |
| Non-paper or huge PDFs (books), scanned PDFs with no text layer | Skip with a notice above a page limit (e.g. 50 pages) or when no text is extracted. |
| Auto-highlights mixed with your own | Distinct tag + palette colors; "Remove auto-highlights". Be careful in **group libraries**: auto-annotations sync to other members. |

---

## 8. Open questions (still pending)

- Exact JSON field names for the contract (decide together in week 2).
- Density control: dropdown only, or real slider?
- How to present facets in the comment (e.g. "Contribution · novelty — main claim") and whether to include the rules' reason.
- Whether to highlight the conclusion section, or treat it like the abstract.
- Whether Related Work should get any highlights at all (let the rules decide, or exclude).
- Our own user study: **on hold**; only revisit if time and participants appear.
- Who writes the JS layer (Q11): confirm CSCI 1377's policy on AI-written code first.
- Verify from the Scim paper: its facet set, colors, and density control, before citing them in the presentation.

---

## 9. References / pointers

- **Scim:** Fok et al., *Scim: Intelligent Skimming Support for Scientific Papers*, IUI 2023 (Allen AI Semantic Reader). Facet highlighting, density control, user study.
- **ScholarPhi:** Head et al., *Augmenting Scientific Papers with Just-in-Time, Position-Sensitive Definitions of Terms and Symbols*, CHI 2021 (prior work for the glossary).
- **CSAbstruct:** Cohan et al., 2019, sequential sentence classification (Background / Objective / Method / Result / Other); useful if a local classifier is ever revisited.
- **TextRank:** Mihalcea & Tarau, 2004; Python `sumy` package (placeholder + baseline).
- **GROBID:** PDF → structured TEI with sentence coordinates (Plan B parser).
- **Zotero plugin template:** `windingwind/zotero-plugin-template` (+ `zotero-plugin-toolkit`).

---

---

## 10. Repository scaffold (slim version)

**Rule: a file holds what gets debugged together.** There are **7 files we (or Claude) write by hand**. Everything else is generated (plugin template, `uv`) or is docs. Split a file only once it passes ~400 lines.

**Legend:** ✏️ = hand-written, placeholder already in the repo (one-line comment only). **[T]** = copied from the Zotero plugin template, don't hand-write. **[T✎]** = template file with small edits. **[uv]** = generated by `uv`.

```
zotero_plugin/
├── README.md                    project pointer → this report
├── .gitignore                   .env, .venv, node_modules, build output, papers/*.pdf
├── docs/
│   └── design-report.md         this file
├── papers/                      test PDFs (git-ignored)
│
├── plugin/                      ── Zotero plugin (TypeScript) ────────────────────────────
│   ├── README.md
│   ├── (template files)         [T]  package.json, tsconfig, addon/bootstrap.js, manifest.json, utils/ …
│   ├── zotero-plugin.config.ts  [T✎] plugin name / id / prefs prefix
│   ├── addon/prefs.js           [T✎] defaults: density, autoRun, serverUrl
│   ├── addon/content/preferences.xhtml  [T✎] settings pane: density dropdown, auto-run toggle, server URL
│   ├── addon/locale/en-US/*.ftl [T✎] menu / notice / pref labels
│   ├── src/hooks.ts             [T✎] on startup: health check + register hook & menus; on shutdown: clean up
│   └── src/modules/
│       └── highlighter.ts       ✏️ THE ONLY JS FILE: contract types, server client, reader-open hook,
│                                    create/remove annotations, facet colors, menus, notices (+ glossary pane later)
│
└── server/                      ── Python backend (FastAPI), flat — no package ───────────
    ├── README.md
    ├── pyproject.toml           [uv]
    ├── app.py                   ✏️ routes (/health, /highlight), settings from .env, contract models, stub mode   ~100 lines
    ├── pdf.py                   ✏️ words+boxes, reading order, sections/abstract/References, cleanup,
    │                                sentence split, rect per line, y-flip, sortIndex                              ~300
    ├── scoring.py               ✏️ ranking: Scim's rules (tier 1) + extra local rules (tier 2)                   ~150
    ├── pipeline.py              ✏️ end-to-end run + density budget, per-section cap, abstract skip, cache        ~120
    └── test_core.py             ✏️ tests: geometry (rects, y-flip, sortIndex) + selection rules                  ~80
```

**Size:** about **830 lines of Python** (ours) and about **250–330 lines of TS/XHTML** (one file plus template edits; see Q11 for who writes it).

### Data flow through the files

See **§4.1** (diagram + table of what flows between each pair of files).

### Setup steps

1. **Plugin base:** done. The template is in `plugin/` with demo code removed. `plugin/.env` points at a separate dev profile and a separate dev library (`~/Zotero-dev`), so testing never touches the real library in `~/Zotero`. Quit the normal Zotero, then `npm start`.
2. **Server base:** already set up (`uv init --bare` + `fastapi`, `uvicorn`). PyMuPDF (pinned below 2.0) and pysbd are added; pytest is a dev dependency. Normally the plugin starts the server; by hand: `uv run uvicorn app:app --port 8765 --reload`. Tests: `uv run pytest`.
3. **First end-to-end milestone:** stub mode in `app.py` returns one hard-coded highlight → `highlighter.ts` draws it in the right place in Zotero. This tests the y-flip, sort index, and annotation saving before any parsing exists.

### Current state of the code (2026-11-14)

| File | State |
|---|---|
| `plugin/` (template + `highlighter.ts`) | **Set up and building.** Template copied in (demo code removed), plugin named *Paper Highlighter* (`paper-highlighter@csci1377.example`), `hooks.ts` wired to `highlighter.ts`, settings pane with density / auto-run / server URL. `npm run build` and the type check pass, producing `.scaffold/build/paper-highlighter.xpi`. **Not yet run inside Zotero.** `.env` is ready (dev profile + dev library), so next is `npm start`. |
| `server/app.py` | **Minimal stub working.** `GET /health`; `POST /highlight` validates the request (404 if the PDF is missing, 422 if density is outside 0.05–0.20), **appends it to `server/.cache/requests.jsonl`**, and returns one hard-coded highlight near the top of page 1. |
| `pdf.py`, `scoring.py`, `pipeline.py`, `test_core.py` | Placeholders. |

**First Zotero test:** start the server, open any US-Letter PDF. A green "Result" highlight should appear near the **top** of page 1, and the request should appear in `requests.jsonl`. If the box is at the bottom, the y-flip is wrong. If saving fails, check the sort index (look in Zotero's Help → Debug Output).

### Why this layout

- **The contract is the only coupling** (models in `app.py` ↔ types in `highlighter.ts`). The server can be tested with `curl` alone.
- **Scorers are swappable** inside `scoring.py` (Scim rules now; TextRank or a local model later), and TextRank stays available as the baseline.
- **Colors live only in the plugin.** The server returns facet labels, so presentation tweaks never touch Python.
- **`pdf.py` is the biggest risk and the biggest file.** If it outgrows ~400 lines, the natural split is `pdf_extract.py` (words, order, sections, cleanup) vs `pdf_geometry.py` (rects, y-flip, sortIndex).

---

## 11. Findings: PyMuPDF extraction experiment (2026-11-16)

Test: pages 1–2 of Ganguly et al. 2009 (J. Neurosci., two-column, symbol fonts, an equation), extracted with PyMuPDF 1.28.2 as plain text (`get_text("text")`) and as nested block → line → word JSON (built from `get_text("words")`). Raw outputs: `papers/out/extraction-experiment/` (git-ignored).

**Works**
- **Reading order is correct with the default order.** Title → authors → affiliations → abstract → left column top to bottom → right column top to bottom → footnotes. Two-column layout is handled.
- **Plain text and the word list contain exactly the same tokens** on page 1, so they're two views of the same data. Use the word list for geometry and join it for text.
- **Sentences continue across pages cleanly**: page 1's body ends "(Rickert et", page 2's first block starts "al., 2005; …".
- **Fonts tell headings apart.** "Materials and Methods" = bold 12 pt, "Monkeys" = italic 9.5 pt, "Surgery." = italic 8.5 pt run-in heading, body = regular 8.5 pt. Section detection can use font size and bold from `get_text("dict")`.
- No ligature characters (ﬁ/ﬂ) on these pages, and existing highlights in the PDF don't affect extraction.

**Problems to handle in `pdf.py`**
1. **Never use `sort=True`.** It sorts lines top-to-bottom across the whole page and **interleaves the two columns line by line**.
2. **The running header comes last** on each page ("12948 • The Journal of Neuroscience…"), and footnotes come after the right column. Drop blocks in the top/bottom page margins and small-font footnote blocks before splitting sentences, or they get glued onto the next page's first sentence.
3. **Symbol-font characters become control characters.** `35 µm` → `35 \x01m`, `8 × 8` → `8 \x01 8`, `∼10 trials` → `\x0210 trials`. The `words` output silently drops them (`µm` → `m`). The fonts (`MathematicalPi-One`, `Universal-GreekwithMathP`) have no Unicode mapping. Handling: strip control characters, and maybe map the most common ones per font. Don't expect perfect text for symbols.
4. **Equations come out as garbage** (`Y \x03 t \x04 \x02 b …`, pieces out of order). Drop blocks made mostly of control characters or symbol fonts.
5. **Line-break hyphens are kept** ("mo-" / "tor", "rep-" / "resents"), mixed with real compound words that break at their hyphen ("closed-loop", "time-to-target", "false-positive"). PyMuPDF's `TEXT_DEHYPHENATE` flag changed nothing in `text` mode here. We need our own rule. This only affects the sentence *text* used by the rules and shown in the annotation, not the highlight rectangles.
6. **Headings are glued to the paragraph in one block** ("Materials and Methods Monkeys Surgery. Two adult male…"), so sentence splitting must happen at the span/font level, not per block.
7. Superscript affiliation markers stick to names in plain text ("Ganguly,1,2,6*"). This doesn't matter, since the title/author area is skipped anyway.

