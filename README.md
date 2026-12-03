# Zotero Paper Highlighter

Brown CSCI 1377 final project by Ziqi Shen and Jean Yoo. 

A Zotero plugin that pre-highlights a paper's key sentences the first time its PDF is opened, colored by facet (Contribution / Method / Result), to support skimming and quick reading. The selection rules primarily follow Scim (Fok et al., 2023), but with extra rules and weight adjustments specified later.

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

## Installation

Needs Zotero 8–11 (macOS/Linux), [Node.js](https://nodejs.org/) and [uv](https://docs.astral.sh/uv/).

1. Clone the repo and build the plugin: `cd zotero_plugin/plugin && npm install && npm run build`.
2. In Zotero: *Tools → Plugins* → gear icon → *Install Plugin From File…* → `plugin/.scaffold/build/paper-highlighter.xpi`. Restart Zotero; it starts the Python server itself.
3. Right-click a paper with a PDF and choose **Highlight this paper**. (PDFs are also highlighted automatically when first opened; turn this off in *Settings → Paper Highlighter*.)

Highlight density (share of sentences highlighted, 5–20%, default 15%) is set in *Zotero Settings → Paper Highlighter*; re-run *Highlight this paper* to apply a new value.

Keep the repo folder in place: the plugin runs the server from `server/`.

## How sentences are chosen

We propose a list of words or phrases that are commonly used in information-dense or important sentences in scientific papers, which we call cues (e.g. "we propose", "significant", "reduce", "demonstrate", etc.), following Edmundson (1969) and Teufel & Moens (2002). We also penalize certain cues that are non-indicative of important content, such as citation-heavy sentences that are often associated with background information. Sentences containing these cues are considered as scored candidates and the top 15% (adjustable) are highlighted, spread across sections and paragraphs. 

We provide weights for each cue based on their effectiveness in identifying key sentences, learned from labelled examples as in Kupiec et al. (1995). The cues' weights are determined by analyzing their performance on a small dataset of our own creation: 81 arXiv papers from 21 fields, highlighted/labelled by LLM annotators. Using these weights to rank important sentences is better than Scim's original rules, evaluated via cross-validation on held-out papers (34.8% vs 28.6% precision at 15%, precision calculated by "True Positives / (True Positives + False Positives)").

## References

H. P. Edmundson. 1969. New Methods in Automatic Extracting. *Journal of the ACM* 16(2), 264–285. https://doi.org/10.1145/321510.321519

Raymond Fok, Hita Kambhamettu, Luca Soldaini, Jonathan Bragg, Kyle Lo, Marti Hearst, Andrew Head, and Daniel S. Weld. 2023. Scim: Intelligent Skimming Support for Scientific Papers. In *Proceedings of IUI '23*, 476–490. https://doi.org/10.1145/3581641.3584034

Julian Kupiec, Jan Pedersen, and Francine Chen. 1995. A Trainable Document Summarizer. In *Proceedings of SIGIR '95*, 68–73. https://doi.org/10.1145/215206.215333

Simone Teufel and Marc Moens. 2002. Summarizing Scientific Articles: Experiments with Relevance and Rhetorical Status. *Computational Linguistics* 28(4), 409–445. https://doi.org/10.1162/089120102762671936
