# Zotero Paper Highlighter — Design Report

*CSCI 1377 final project (Ziqi Shen, Jean Yoo). Updated 2026-12-02. Presentation: Dec 15.*

## 1. Scope

A Zotero plugin that **highlights a paper's important sentences on request** (right-click → *Highlight this paper*; opening a PDF does nothing), colored by facet — Contribution (purple), Method (blue), Result (green) — in the style of Scim (Fok et al., IUI 2023). Everything runs **locally**: no external API, no GPU. A thin TypeScript plugin handles Zotero; a local Python server parses the PDF, ranks sentences, and returns highlight rectangles, which the plugin saves as **native Zotero annotations** (tagged `auto-highlight`, so they sync, filter by color, and can be removed in one click).

Stretch goals: a glossary pane (Goal 2), then Cornell-style notes (Goal 3; fallback: Zotero's own notes pane).

## 2. Architecture

![Data flow between files](dataflow.svg)

```
Zotero (plugin)                                  Python server (127.0.0.1:8765, started by the plugin)
right-click "Highlight this paper"
  └─ POST /highlight {pdf_path, density,  ───→   pdf.py       PDF → sections → paragraphs → lines → word boxes
                      title, abstract}           pipeline.py  paragraphs → sentences (pysbd), each linked to its words
                                                 scoring.py   weighted rules → ranking of all sentences
                                                 pipeline.py  select(): top density share, spread across sections/paragraphs
                                                              → one rectangle per text line, flipped to PDF coordinates
  ← {highlights: [{page_index, rects, sort_index, text, facet, label, why}], stats}
save each as a Zotero highlight annotation (color = facet, comment = facet · rules that fired)
```

| File | Lines | Role |
|---|---|---|
| `plugin/src/modules/highlighter.ts` | 351 | Reader-open hook, server calls, create/remove annotations, menus, notices |
| `plugin/src/modules/server.ts` | 148 | Starts/stops the Python server from Zotero (macOS, Linux) |
| `plugin/src/hooks.ts`, `addon/prefs.js`, `preferences.xhtml` | ~140 | Lifecycle wiring; settings: density (5–20%, default 15%), server URL/folder, auto-start |
| `server/app.py` | 106 | FastAPI: `GET /health`, `POST /highlight`; JSON contract (Pydantic) |
| `server/pdf_parsing/pdf.py` (Jean) | 520 | Reading order, header/footer/caption/equation removal, sections, paragraphs; Markdown or `--json` with word boxes |
| `server/pipeline.py` | 203 | Sentence split + word mapping, `select()`, rectangles and sort index |
| `server/scoring.py` | 355 | Rule detectors + learned weights |

The JSON contract is defined twice — Pydantic models in `app.py`, TypeScript types in `highlighter.ts` — and must stay in sync. Coordinates are PyMuPDF (top-left origin) inside the server and PDF points (bottom-left) in the response; `page.transformation_matrix` handles crop boxes. A sentence crossing a page break becomes two highlights. The server never sends colors; the plugin maps facet → Zotero palette color.

## 3. Key decisions

| Decision | Why |
|---|---|
| **Local rules, no LLM in the pipeline** | Runs offline at no cost; Scim's own released code scores mostly with rules. |
| **Surprisal dropped** | Surprising ≠ important: it rewards equations, citations and extraction noise. |
| **PyMuPDF, not MMDA/GROBID** | MMDA's tokens are just words with boxes; its layout models pin torch 1.9 (no Python 3.12). Jean's heuristics replace them. |
| **3 colors, 4+ labels** | Objective and Novelty merged into Contribution; the finer label goes in the annotation comment. |
| **Rank everything, take the top density share** | Density re-slices one ranking. Spread: a section holds ≤ 1.2 × density × its sentence count; each earlier pick in a paragraph costs a candidate 1.0 (0.5 in results-type sections, which often hold several findings; Scim §5.3). Abstract never highlighted. |
| **Plugin starts the server** | No terminal in daily use. Reuses a server already answering `/health` (e.g. one started by hand with `--reload`); otherwise runs `server/.venv/bin/python -m uvicorn app:app`, creating `.venv` with `uv sync` on first run; stops it on quit. |
| **Title and abstract come from Zotero's metadata** | `pdf.py`'s title is unreliable and it drops the abstract; Zotero already stores both. |
| **Intel-Mac pins** | PyMuPDF < 2 (2.x needs `onnxruntime`, no Intel-Mac wheels); no torch (stops at 2.2.2). |

## 4. Sentence selection

Each rule that fires adds its weight; sentences with a positive total are ranked (`scoring.py`).

| Rule | Weight | Source |
|---|---|---|
| Summary phrase ("in summary", "overall", "taken together"; "here we" in the introduction) | +1.32 | ours |
| First paragraph of Discussion / Conclusion | +1.15 | Teufel & Moens 2002 |
| Novelty cue ("propose", "novel", "first", … in the authors' voice, front sections) | +1.13 | Scim |
| Objective cue ("aim", "goal", …) | +1.10 | Scim |
| Contribution cue ("contribution", "contribute") | +1.04 | Scim |
| Reporting words in results-type sections ("higher", "lower", "significantly", "correlated", ±, p <) | +0.95 | Brett 1994; Kanoksilapatham 2005 |
| Contrast cue ("in contrast to", "unlike previous") | +0.93 | Teufel & Moens 2002 |
| Result cue ("show", "find", "outperform", … in the authors' voice, outside Methods) | +0.86 | Scim |
| Abstract overlap (≥ 50% of the sentence's content words in the abstract) | +0.79 | Collins et al. 2017 |
| Title overlap (≥ 30% of the title's content words) | +0.78 | Edmundson 1969 |
| Commenting in results-type sections ("suggests", "indicates", "consistent with") | +0.78 | Williams 1999 |
| Limitation ("limitation", "future work", "caveat") | +0.82 | ours |
| Last paragraph of the introduction | +0.80 | Swales 1990 |
| Key terms (≥ 3 of the paper's 10 most frequent content words) | +0.68 | Luhn 1958 |
| Reported finding (statistics / result words without "we", results-type sections) | +0.72 | ours |
| Gap cue ("remains unclear", "little is known") | +0.52 | Swales 1990 |
| Author voice ("we", "our", "this paper") | +0.48 | Scim |
| In introduction / in results section | +0.33 / +0.31 | Scim (Scim gave +2 for the introduction) |
| Citation-heavy (≥ 3 citations, or 2 filling ≥ 30%) | −0.70 | ours |
| In Related Work / Background | −0.76 | ours |

Facet follows Scim's label priority (objective → contribution → result → novelty), then gap/contrast; otherwise by section. Cue words are matched as regex word families (no tokenizer); overlap rules ignore NLTK's 179 English stop words. Dropped after measurement: Scim's paragraph discount, a stigma-phrase penalty (weight ≈ 0), a topic-sentence bonus (below base rate), penalties for Results "preparatory" sentences and paragraph openers, and a Methods-section penalty (no held-out gain).

**Results sections.** Results paragraphs usually restate the procedure ("We next examined…"), then report the finding, then comment on it (genre analyses: Brett 1994; Williams 1999; Kanoksilapatham 2005). On our labels, Results paragraph openers were important only 13.5% of the time, while sentences with reporting words were 42%. The reporting/commenting rules plus the lighter paragraph penalty cut the share of Results picks that open a paragraph from 40% to 31% and raised precision within results-type sections from 38.7% to 43.2% (held out by field).

## 5. How the weights were measured

- **Data.** 81 arXiv papers from 21 fields: round 1 = 42 papers, 11 fields, June 2024; round 2 = 39 papers, 10 different fields, 2019–2022. Parsed by our own pipeline (21,812 sentences).
- **Labels.** 4 Claude Haiku annotators per round marked the 15–20% of sentences a skimming researcher should not miss. Agreement on double-labelled papers: Cohen's κ 0.62 (round 1) and 0.70 (round 2), F1 0.69 / 0.76 — comparable to Scim's human annotators (F1 0.725).
- **Weight.** ln of each rule's lift over the 16.7% base rate, shrunk toward 0 for rules with few hits (pseudo-count 10). Precision, not rarity: rare cue words ("formalize", "posit") were *below* base rate.
- **Held-out test** (precision / recall at 15% density, leave-one-field-out over 21 fields):

| Ranking | Precision | Recall |
|---|---|---|
| First sentence of each paragraph | ~14% | ~13% |
| Scim's rules alone | 28.6% | 21.5% |
| Scim + our rules, hand-set weights | 29.9% | 25.8% |
| Learned weights | 30.9% | 27.1% |
| + Results reporting/commenting rules | 31.8% | 27.6% |
| **+ position, summary, limitation, key-term and Related Work rules (adopted)** | **34.8%** | **30.6%** |

Most of the last gain comes from key terms (without them: 32.3% / 28.0%). Earlier gains are about one standard error (±0.8 pt) but consistent across leave-one-field-out and 5-fold splits. Annotators agree at F1 ≈ 0.7 while rules reach ~31% precision: cue words capture only part of importance. Scripts and data: `experiments/` (git-ignored).

## 6. Running and testing

- **Use:** `npm run build` in `plugin/`, then Zotero → Tools → Plugins → Install from file → `plugin/.scaffold/build/paper-highlighter.xpi`. Needs `uv` installed once; the build records the path of `server/` (change it under Settings → Paper Highlighter on another machine).
- **Develop:** `npm start` opens a separate dev profile and library (`plugin/.env`; never leave `ZOTERO_PLUGIN_DATA_DIR` empty, or it opens the real library). Server by hand: `cd server && uv run uvicorn app:app --port 8765 --reload`.
- **Tests:** `cd server && uv run pytest` (`pdf_parsing/test_pdf.py`, `test_core.py`).
- **Speed:** ~4.6 s per 9-page paper, 3.4 s of it table detection in `pdf.py`; runs once per paper.

## 7. Known limitations and open work

- **Parser:** on 83 test papers, 1 gave no sentences, 1 exceeded 50 pages, 3 kept their reference lists, 4 had no headings detected, and some words run together. Symbol fonts lose µ/×/∼; equations and hyphen joins are imperfect.
- **Facet colors are not evaluated** (labels were binary); Contribution is rare.
- **Windows** is not supported by the server launcher. A crashed Zotero can leave an old server running, which is then reused.
- **Next quality step (optional):** a local sentence classifier (Scim's public MiniLM weights or a SciBERT model) as an extra weighted rule.
- **Disclosure:** the Zotero glue code and parts of the server were written with Claude Code; check CSCI 1377's AI-code policy.

## 8. References

- Fok et al. 2023. *Scim: Intelligent Skimming Support for Scientific Papers.* IUI '23. https://doi.org/10.1145/3581641.3584034
- Teufel & Moens 2002. *Summarizing Scientific Articles: Experiments with Relevance and Rhetorical Status.* Computational Linguistics 28(4). https://aclanthology.org/J02-4002/
- Swales 1990. *Genre Analysis.* Cambridge University Press.
- Edmundson 1969. *New Methods in Automatic Extracting.* JACM 16(2). https://doi.org/10.1145/321510.321519
- Collins, Augenstein & Riedel 2017. *A Supervised Approach to Extractive Summarisation of Scientific Papers.* CoNLL. https://aclanthology.org/K17-1021/
- Luhn 1958. *The Automatic Creation of Literature Abstracts.* IBM Journal 2(2). https://doi.org/10.1147/rd.22.0159
- Kupiec, Pedersen & Chen 1995. *A Trainable Document Summarizer.* SIGIR. https://doi.org/10.1145/215206.215333
- Brett 1994. *A genre analysis of the results section of sociology articles.* English for Specific Purposes 13(1).
- Williams 1999. *Results sections of medical research articles.* English for Specific Purposes 18(4).
- Kanoksilapatham 2005. *Rhetorical structure of biochemistry research articles.* English for Specific Purposes 24(3).
- Head et al. 2021. *ScholarPhi.* CHI (glossary prior work).
