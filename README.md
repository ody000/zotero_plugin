# Zotero Paper Highlighter

Brown CSCI 1377 final project by Ziqi Shen and Jean Yoo. 

A Zotero plugin that pre-highlights a paper's key sentences the first time its PDF is opened, colored by facet (Contribution / Method / Result), to support skimming and quick reading. The selection rules follow Scim (Fok et al., 2023).

A PDF is parsed into sections, paragraphs, and sentences which are ranked by selection rules. The top-ranked sentences are sent to the Zotero plugin, which draws highlights on the PDF and saves them as Zotero annotations.

## Major files

| File | Role |
|---|---|
| `plugin/src/modules/highlighter.ts` | Zotero side: on PDF open, asks the server for highlights and saves them as Zotero annotations; menu items and settings. |
| `server/app.py` | Local FastAPI server (`/health`, `/highlight`) the plugin talks to. |
| `server/pdf_parsing/pdf.py` | PDF → sections, paragraphs, lines and word boxes (PyMuPDF). |
| `server/pipeline.py` | Splits sentences, takes the top density share of the ranking, turns sentences into page rectangles. |
| `server/scoring.py` | Ranks sentences by weighted rules (Scim's cue words plus our own). |
| `docs/design-report.md` | Design decisions, data flow, and work plan. |

Run: `cd plugin && npm start` (development), or install `plugin/.scaffold/build/paper-highlighter.xpi` in Zotero. The plugin starts the Python server itself (macOS/Linux; needs [uv](https://docs.astral.sh/uv/) on first run). While editing server code, start it by hand instead and the plugin reuses it: `cd server && uv run uvicorn app:app --port 8765 --reload`.

## How sentences are chosen

Each rule (e.g. a "we propose…" novelty cue, overlap with the abstract, a reported statistic) adds a weight; the top 15% (adjustable) are highlighted, spread across sections and paragraphs. The weights were measured, not hand-set: on 81 arXiv papers from 21 fields, labelled by LLM annotators, they rank important sentences better than Scim's original rules on held-out fields (30.9% vs 28.6% precision at 15%). Details: `docs/design-report.md` §4–5.

## Reference

Raymond Fok, Hita Kambhamettu, Luca Soldaini, Jonathan Bragg, Kyle Lo, Marti Hearst, Andrew Head, and Daniel S. Weld. 2023. Scim: Intelligent Skimming Support for Scientific Papers. In *Proceedings of IUI '23*, 476–490. https://doi.org/10.1145/3581641.3584034
