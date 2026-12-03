"""Ranks sentences by importance with local rules (no model, no external API).

Each rule that fires on a sentence adds its weight; sentences with a positive total are ranked.
  - Cue words and the "we" gate come from Scim's released code (github.com/rayfok/scim,
    model/sse_skimming, Apache-2.0).
  - Gap/contrast cues (Teufel & Moens 2002; Swales 1990), reported findings, a citation penalty,
    title overlap (Edmundson 1969) and abstract overlap (Collins, Augenstein & Riedel 2017) are ours.
  - WEIGHTS were measured, not hand-set: ln(lift) of each rule on 81 arXiv papers from 21 fields
    (21,812 sentences labelled important/not by LLM annotators, 15-20% per paper), shrunk toward 0
    for rare rules. Held-out tests (leave-one-field-out) beat Scim's flat +1/+2 points.
  - Results-section "reporting" and "commenting" moves (genre analysis of Results sections) lift
    findings that have no "we" above the paragraph's opening sentence.
  - Position and paper-level signals: the Discussion's opening and the Introduction's closing
    paragraph, summary phrases, limitations, and the paper's own key terms (Luhn 1958).
The facet (color) still follows Scim's label priority; see _facet().
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from typing import TYPE_CHECKING, Iterable

if TYPE_CHECKING:  # type hints only: pipeline.py will import this module, so no runtime import back
    from pipeline import Sentence

# Learned weight of each rule (experiments/results_cv.py; ln of shrunk lift over the base rate).
WEIGHTS = {
    "novelty cue": 1.13,  # Scim cues: count only in the authors' voice ("we", "this paper")
    "objective cue": 1.10,
    "contribution cue": 1.04,
    "result cue": 0.86,
    "contrast cue": 0.93,  # ours: argumentative-zoning cues, outside Methods
    "gap cue": 0.52,
    "abstract overlap": 0.79,  # ours: >= 50% of the sentence's content words appear in the abstract
    "title overlap": 0.78,  # ours: >= 30% of the title's content words appear in the sentence
    "reported finding": 0.72,  # ours: statistics or result wording without "we", in a results-type section
    # Results-section moves (Brett 1994; Williams 1999; Kanoksilapatham 2005), results-type sections only:
    "reporting words": 0.95,  # the result itself: higher/lower, significant, correlated, ±, p <
    "commenting move": 0.78,  # interpreting it: "suggests", "indicates", "consistent with"
    "author voice": 0.48,  # Scim's gate, now just one more signal
    "in introduction": 0.33,  # Scim gave +2 here; measured, being in the introduction barely matters
    "in results section": 0.31,
    "citation-heavy": -0.70,  # ours: mostly describes other people's work
    # Where a paper states its main points (experiments/patterns_cv.py: +3 pt held-out precision):
    "summary phrase": 1.32,  # "In summary", "Overall", "Taken together"; "Here, we" in the Introduction
    "discussion opening": 1.15,  # first paragraph of a Discussion/Conclusion section: restates the findings
    "limitation": 0.82,  # limitations, caveats, future work
    "introduction closing": 0.80,  # last paragraph of the Introduction: announces the present work (Swales' Move 3)
    "key terms": 0.68,  # >= 3 of the paper's 10 most frequent content words (Luhn 1958); most of the gain
    "related work": -0.76,  # sentences in Related-work / Background sections: other people's work
}
# Tested, not adopted: a Methods-section penalty (no held-out gain, and fewer Method highlights).
# Dropped after measurement: Scim's paragraph discount (pipeline.select() spreads picks instead),
# a stigma-phrase penalty (weight ~0), a paragraph-first "topic sentence" bonus (below base rate), and
# "preparatory move" / "paragraph-first in Results" penalties (no held-out gain over the two rules above).

_MIN_TITLE_SHARE = 0.3  # title overlap counts only from this share up (one shared word is noise)
_MIN_ABSTRACT_SHARE = 0.5  # about the top 15% of sentences on a test paper; below that it's shared jargon
_MIN_CONTENT_WORDS = 6  # abstract overlap needs this many content words (short run-in headings score high by luck)
_MIN_WORDS, _MAX_WORDS = 5, 80  # Scim skips sentences outside this length (run-in headings, run-ons)

# Sections where objective / novelty cues count (substring match, see _in_section).
_FRONT_SECTIONS = ("abstract", "introduction", "related work", "recent work", "conclusion")

# Keyword lists copied from Scim's word_bank.py. Scim matches them against spaCy lemmas;
# we match regex word families instead (_family), so no tokenizer or language model is needed.
_AUTHOR = ("we", "us", "our", "this article", "this paper", "this work", "this study", "this project")
_OBJECTIVE = ("aim", "goal", "purpose", "motivation", "objective")
_CONTRIBUTION = ("contribution", "contribute")
_NOVELTY = (
    "augment", "categorise", "categorize", "contrast", "demonstrate", "develop", "differ",
    "emphasize", "explore", "extend", "first", "formalize", "hypothesize", "investigate",
    "motivate", "new", "novel", "posit", "propose", "rethink", "solve", "speculate", "summarize",
    "uncover",
)
_RESULT = (
    "achieve", "demonstrate", "exceed", "find", "highlight", "observe", "obtain", "outperform",
    "reveal", "show", "surpass", "result", "takeaway", "verify", "sota", "state-of-the-art",
    "improve", "significant",  # from Scim's newer list in weak_label/word_bank.py
)

# Section groups for the tier-2 rules (substring match on the heading).
_RESULT_SECTIONS = ("result", "experiment", "evaluation", "discussion", "conclusion")
_METHOD_SECTIONS = ("method", "approach", "setup")

# Reported statistics: "p < 0.05", "43 ± 5%", "r = 0.8", "12.5%".
_STATISTICS_RE = re.compile(r"\bp\s*[<=>≤]\s*0?\.\d|±|\d\s*%|\b[rR]2?\s*=\s*-?0?\.\d")

# A. Argumentative-zoning cues (not Scim). Gap = Swales' "indicating a gap" move; contrast =
# Teufel & Moens' CONTRAST zone. Both mark why the paper exists, so they map to Contribution.
_GAP_RE = re.compile(
    r"\b(?:remains? (?:unclear|unknown|elusive|controversial|an open question)"
    r"|(?:is|are) (?:still |largely |poorly |not well |not )?(?:unclear|unknown|understood|unexplored|lacking)"
    r"|little is known|few (?:studies|works)|no (?:prior|previous|existing) (?:work|study|studies|method)"
    r"|(?:has|have) (?:not yet|yet to|not) been|it is not known|open (?:question|problem)|lack of)\b"
)
_CONTRAST_RE = re.compile(
    r"\b(?:in contrast(?: to)?|unlike (?:previous|prior|existing|earlier|most|other)|contrary to"
    r"|as opposed to|(?:differs?|different) from (?:previous|prior|existing|earlier))\b"
)

# Citations: "(Smith et al., 2005; Lee, 2010)", "Smith et al. (2005)", "[3, 7-9]".
_CITATION_RE = re.compile(r"\([^()]*\b(?:19|20)\d{2}[a-z]?\b[^()]*\)|\[\s*\d+(?:\s*[,\u2013-]\s*\d+)*\s*\]")
_YEAR_RE = re.compile(r"\b(?:19|20)\d{2}[a-z]?\b")

# Stop words ignored by the title and abstract overlap rules: NLTK's classic English list
# (179 words, derived from the Snowball stemmer project; BSD-licensed), copied verbatim. Entries
# with apostrophes never match (_content_words keeps letters, digits and hyphens) but are kept as-is.
_FUNCTION_WORDS = frozenset("""
    i me my myself we our ours ourselves you you're you've you'll you'd your yours yourself yourselves
    he him his himself she she's her hers herself it it's its itself they them their theirs themselves
    what which who whom this that that'll these those am is are was were be been being have has had
    having do does did doing a an the and but if or because as until while of at by for with about
    against between into through during before after above below to from up down in out on off over
    under again further then once here there when where why how all any both each few more most other
    some such no nor not only own same so than too very s t can will just don don't should should've
    now d ll m o re ve y ain aren aren't couldn couldn't didn didn't doesn doesn't hadn hadn't hasn
    hasn't haven haven't isn isn't ma mightn mightn't mustn mustn't needn needn't shan shan't shouldn
    shouldn't wasn wasn't weren weren't won won't wouldn wouldn't
""".split())

# Results-section moves. A Results paragraph typically restates its procedure, then reports the
# finding, then comments on it; the finding is rarely the paragraph's first sentence, and often has no "we".
_REPORTING_RE = re.compile(
    r"\b(?:higher|lower|greater|smaller|larger|increased?|decreased?|reduced|improved?|outperform\w*"
    r"|correlat\w*|significant\w*|differ(?:ed|ence)s?|exceed\w*)\b|±|\bp\s*[<=]"
)
_SUMMARY_RE = re.compile(r"^(?:in summary|in conclusion|overall|taken together|to summarize|in sum)\b")
_HERE_WE_RE = re.compile(r"\bhere,? we\b")
_LIMITATION_RE = re.compile(r"\blimitation|\bfuture work|\bcaveat|\bshortcoming")
_RELATED_SECTIONS = ("related work", "background", "prior work", "previous work")
_COMMENTING_RE = re.compile(r"\b(?:suggest(?:s|ing|ed)?|indicat(?:es|ing|ed)|impl(?:y|ies|ying)|consistent with)\b")

_NO_INFLECTION = {"new", "novel", "first", "sota", "state-of-the-art"}  # "news" must not match "new"
_IRREGULAR = {"find": ("found",), "show": ("shown",)}


def _family(word: str) -> str:
    """Regex alternatives for a keyword and its inflections, standing in for spaCy's lemma match.

    propose -> propose|proposes|proposed|proposing;  verify -> verify|verifies|verified|verifying
    """
    if word in _NO_INFLECTION:
        forms = [word]
    elif word.endswith("e"):
        forms = [word, word + "s", word + "d", word[:-1] + "ing"]
    elif word.endswith("y") and word[-2] not in "aeiou":
        forms = [word, word[:-1] + "ies", word[:-1] + "ied", word + "ing"]
    else:
        forms = [word, word + "s", word + "es", word + "ed", word + "ing"]
    return "|".join(re.escape(form) for form in forms + list(_IRREGULAR.get(word, ())))


def _matcher(words: Iterable[str], inflect: bool = True) -> re.Pattern[str]:
    alternatives = "|".join(_family(w) if inflect else re.escape(w) for w in words)
    return re.compile(rf"\b(?:{alternatives})\b")


_AUTHOR_RE = _matcher(_AUTHOR, inflect=False)  # exact phrases, as in Scim
_OBJECTIVE_RE = _matcher(_OBJECTIVE)
_CONTRIBUTION_RE = _matcher(_CONTRIBUTION)
_NOVELTY_RE = _matcher(_NOVELTY)
_RESULT_RE = _matcher(_RESULT)


@dataclass
class Selection:
    sentence_id: int
    facet: str  # contribution | method | result; drives the highlight color
    label: str  # finer facet: objective | novelty | method | result (Scim) or gap | contrast | topic (ours)
    score: float
    why: str  # rules that fired, e.g. "author voice + result cue + in introduction"; goes in the annotation comment


@dataclass
class _References:
    title: set[str]  # content words of the paper's title
    abstract: set[str]  # content words of the paper's abstract


@dataclass
class _Context:
    """Where a sentence sits in its paper (filled by _paper_context before scoring)."""
    first_paragraph_of_section: bool = False
    last_paragraph_of_section: bool = False
    key_terms: frozenset = frozenset()  # the paper's 10 most frequent content words


def _paper_context(sentences: list[Sentence]) -> dict[int, _Context]:
    """Per sentence id: its paragraph's position in the section, plus the paper's key terms."""
    freq: dict[str, int] = {}
    paragraphs: dict[str | None, list[int]] = {}
    for s in sentences:
        for w in _content_words(s.text):
            freq[w] = freq.get(w, 0) + 1
        order = paragraphs.setdefault(s.section, [])
        if s.paragraph_id not in order:
            order.append(s.paragraph_id)
    key_terms = frozenset(sorted(freq, key=lambda w: -freq[w])[:10])
    return {s.id: _Context(s.paragraph_id == paragraphs[s.section][0], s.paragraph_id == paragraphs[s.section][-1], key_terms)
            for s in sentences}


def score_sentences(sentences: Iterable[Sentence], title: str = "", abstract: str = "") -> list[Selection]:
    """Rank every sentence whose rules add up to a positive score, best first.

    `title` and `abstract` (from Zotero's metadata) feed the overlap rules; "" switches a rule off.
    pipeline.select() then takes the top density share of this ranking.
    """
    refs = _References(_content_words(title), _content_words(abstract))
    sentences = list(sentences)
    context = _paper_context(sentences)
    ranked = []
    for s in sentences:
        text = s.text.lower()
        if not _usable(s, text):
            continue
        fired = _rules(s, text, refs, context[s.id])
        score = sum(WEIGHTS[r] for r in fired)
        if score > 0:
            label, facet = _facet(s, text, fired)
            ranked.append(Selection(s.id, facet, label, round(score, 3), " + ".join(fired)))
    return sorted(ranked, key=lambda sel: (-sel.score, sel.sentence_id))


def _usable(sentence: Sentence, text: str) -> bool:
    # Scim checks "acknowledgement", which misses the US spelling "acknowledgments"; "acknowledg" catches both.
    return (_MIN_WORDS <= len(text.split()) <= _MAX_WORDS
            and "github.com" not in text and not _in_section(sentence, ("acknowledg",)))


def _rules(sentence: Sentence, text: str, refs: _References, ctx: _Context | None = None) -> list[str]:
    """Names of the WEIGHTS rules that fire on this sentence."""
    author = bool(_AUTHOR_RE.search(text))
    front = _in_section(sentence, _FRONT_SECTIONS)
    in_methods = _in_section(sentence, _METHOD_SECTIONS)
    words = _content_words(text)
    zone = _zone(sentence, text)
    results = _in_section(sentence, _RESULT_SECTIONS)
    ctx = ctx or _Context()
    intro = _in_section(sentence, ("introduction",))
    checks = {
        "author voice": author,
        # Scim's cues count only in the authors' voice, and objective/novelty only in front sections.
        "objective cue": author and front and bool(_OBJECTIVE_RE.search(text)),
        "contribution cue": author and _in_section(sentence, ("abstract", "introduction", "conclusion"))
                            and bool(_CONTRIBUTION_RE.search(text)),
        "result cue": author and not in_methods and bool(_RESULT_RE.search(text)),
        "novelty cue": author and front and bool(_NOVELTY_RE.search(text)),
        "in introduction": _in_section(sentence, ("abstract", "introduction")),
        "in results section": _in_section(sentence, ("result",)),
        "gap cue": zone == "gap",
        "contrast cue": zone == "contrast",
        "reported finding": not author and _in_section(sentence, _RESULT_SECTIONS)
                            and bool(_STATISTICS_RE.search(text) or _RESULT_RE.search(text)),
        "title overlap": _title_share(words, refs.title) >= _MIN_TITLE_SHARE,
        "abstract overlap": bool(refs.abstract) and len(words) >= _MIN_CONTENT_WORDS
                            and len(words & refs.abstract) / len(words) >= _MIN_ABSTRACT_SHARE,
        "citation-heavy": _citation_heavy(text),
        "reporting words": results and bool(_REPORTING_RE.search(text)),
        "commenting move": results and bool(_COMMENTING_RE.search(text)),
        "discussion opening": _in_section(sentence, ("discussion", "conclusion")) and ctx.first_paragraph_of_section,
        "introduction closing": intro and ctx.last_paragraph_of_section,
        "summary phrase": bool(_SUMMARY_RE.search(text)) or (intro and bool(_HERE_WE_RE.search(text))),
        "limitation": bool(_LIMITATION_RE.search(text)),
        "key terms": len(words & ctx.key_terms) >= 3,
        "related work": _in_section(sentence, _RELATED_SECTIONS),
    }
    return [name for name, hit in checks.items() if hit]


def _facet(sentence: Sentence, text: str, fired: list[str]) -> tuple[str, str]:
    """(label, facet) for the highlight color. Authors' voice: Scim's label priority, then ours."""
    if "author voice" in fired:
        for rule, label in (("objective cue", "objective"), ("contribution cue", "novelty"),
                            ("result cue", "result"), ("novelty cue", "novelty"),
                            ("gap cue", "gap"), ("contrast cue", "contrast")):
            if rule in fired:
                break
        else:
            # Scim also calls a "we" sentence in a results section a result; otherwise a method sentence.
            label = "result" if "in results section" in fired and not _in_section(sentence, _METHOD_SECTIONS) else "method"
    elif "gap cue" in fired or "contrast cue" in fired:
        label = "gap" if "gap cue" in fired else "contrast"
    elif _in_section(sentence, _RESULT_SECTIONS):
        label = "result"
    elif _in_section(sentence, _METHOD_SECTIONS):
        label = "method"
    else:  # introduction / other front matter: a sentence about the paper's topic
        label = "topic"
    facet = label if label in ("method", "result") else "contribution"
    return label, facet


def _zone(sentence: Sentence, text: str) -> str | None:
    """'gap' or 'contrast' if the sentence states one (outside Methods, where these cues mean something else)."""
    if _in_section(sentence, _METHOD_SECTIONS):
        return None
    if _GAP_RE.search(text):
        return "gap"
    if _CONTRAST_RE.search(text):
        return "contrast"
    return None


def _citation_heavy(text: str) -> bool:
    groups = _CITATION_RE.findall(text)
    n_citations = sum(max(1, len(_YEAR_RE.findall(g))) for g in groups)
    cited_chars = sum(len(g) for g in groups)
    # Three citations, or two that fill a third of the sentence; one citation in a short sentence is fine.
    return n_citations >= 3 or (n_citations >= 2 and cited_chars >= 0.3 * len(text))


def _content_words(text: str) -> set[str]:
    # Lowercase words minus function words, with a crude plural strip ("movements" ~ "movement").
    words = set()
    for w in re.findall(r"[a-z][a-z0-9-]+", text.lower()):
        if w in _FUNCTION_WORDS or len(w) < 3:
            continue
        if w.endswith("ies") and len(w) > 4:
            w = w[:-3] + "y"
        elif w.endswith("s") and not w.endswith("ss") and len(w) > 3:
            w = w[:-1]
        words.add(w)
    return words


def _title_share(words: set[str], title_words: set[str]) -> float:
    """Share of the title's content words that appear in the sentence's words (0 if no title)."""
    if not title_words:
        return 0.0
    return len(title_words & words) / len(title_words)


def _in_section(sentence: Sentence, names: Iterable[str]) -> bool:
    # Substring match on the lowercased heading, as in Scim: "result" matches "4. Results and Discussion".
    heading = (sentence.section or "").lower()
    return any(name in heading for name in names)


if __name__ == "__main__":
    # Quick look: python scoring.py paper.pdf ["Paper title"]  ->  ranked sentences, best first
    from pdf_parsing.pdf import extract_structured
    from pipeline import split_sentences

    doc = extract_structured(sys.argv[1])
    sentences = split_sentences(doc)
    by_id = {s.id: s for s in sentences}
    selections = score_sentences(sentences, title=" ".join(sys.argv[2:]) or doc.get("title") or "")
    print(f"{len(selections)} of {len(sentences)} sentences ranked")
    for sel in selections:
        s = by_id[sel.sentence_id]
        print(f"[{s.id}] {sel.score:.1f} {sel.label:9} | {s.section} | {sel.why} | {s.text}")
