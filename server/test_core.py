"""Tests for sentence splitting, scoring rules, selection, geometry and the /highlight route.

Run from server/:  uv run pytest
Basic behaviour first, then edge cases (empty input, missing metadata, page breaks, odd text, bad PDFs).
"""

from __future__ import annotations

import re
from pathlib import Path

import pymupdf
import pytest
from fastapi import HTTPException

import app
import scoring as sc
from pipeline import Sentence, _highlights, _word_spans, run, select, split_sentences
from scoring import Selection, score_sentences

HERE = Path(__file__).parent
ALFRED = HERE / "pdf_parsing" / "alfred_short.pdf"
SORT_INDEX = re.compile(r"^\d{5}\|\d{6}\|\d{5}$")


def sent(i, text, section="Introduction", para=0, words=None):
    return Sentence(i, section, para, text, words or [])


def word(text, page=0, line=0, x0=72.0, y0=100.0, x1=120.0, y1=112.0):
    return {"text": text, "bbox": [x0, y0, x1, y1], "page": page, "line": line}


def doc_with(paragraph_text, lines):
    """A minimal extract_structured() result: one section, one paragraph."""
    return {"title": "T", "pages": [{"index": 0, "width": 612, "height": 792}],
            "sections": [{"heading": "Introduction", "paragraphs": [{"id": 0, "text": paragraph_text, "lines": lines}]}]}


# ---------------------------------------------------------------- basic: splitting and word mapping

def test_split_maps_each_word_to_its_sentence():
    lines = [{"page": 0, "words": [{"text": t, "bbox": [0, 0, 1, 1]} for t in "We propose a method. It works well here.".split()]}]
    sentences = split_sentences(doc_with("We propose a method. It works well here.", lines))
    assert [s.text for s in sentences] == ["We propose a method.", "It works well here."]
    assert [w["text"] for w in sentences[0].words] == ["We", "propose", "a", "method."]
    assert [w["text"] for w in sentences[1].words] == ["It", "works", "well", "here."]


def test_line_break_hyphen_and_ligature_still_map():
    # pdf.py rejoins "classi-" + "fier" and normalizes "ﬁ"; the word list keeps the raw pieces.
    words = [{"text": t, "bbox": [0, 0, 1, 1]} for t in ["The", "classi-", "fier", "is", "ﬁne."]]
    spans = _word_spans("The classifier is fine.", words)
    assert all(start >= 0 for start, _ in spans)


def test_unmatched_word_is_skipped_not_fatal():
    spans = _word_spans("Alpha beta.", [{"text": "Alpha"}, {"text": "\x01zzz"}, {"text": "beta."}])
    assert spans[0] != (-1, -1) and spans[1] == (-1, -1) and spans[2] != (-1, -1)


# ---------------------------------------------------------------- basic: scoring rules

def test_novelty_sentence_outranks_plain_sentence():
    ranked = score_sentences([sent(0, "We propose a novel method for decoding arm movements."),
                              sent(1, "Arm movements are common in daily life and well studied.")])
    assert ranked and ranked[0].sentence_id == 0 and ranked[0].facet == "contribution"


def test_weights_add_up():
    s = sent(0, "We propose a novel approach to estimate the parameters of the model.")
    (sel,) = score_sentences([s])
    fired = sel.why.split(" + ")
    assert {"author voice", "novelty cue", "in introduction"} <= set(fired)
    assert sel.score == pytest.approx(sum(sc.WEIGHTS[r] for r in fired), abs=1e-3)


def test_word_families():
    assert sc._RESULT_RE.search("we found that") and sc._RESULT_RE.search("it outperforms")
    assert not sc._NOVELTY_RE.search("news articles")  # "new" must not match "news"


def test_title_and_abstract_overlap_fire_only_when_given():
    s = sent(0, "Ensemble decoding of ipsilateral arm movements in monkeys and humans works.", section="Results")
    no_refs = score_sentences([s])
    with_refs = score_sentences([s], title="Ipsilateral arm movements in monkey and man",
                                abstract="We decode ipsilateral arm movements from ensembles in monkeys and humans.")
    assert not any("overlap" in r.why for r in no_refs)  # overlap rules are off without metadata
    assert "title overlap" in with_refs[0].why and "abstract overlap" in with_refs[0].why
    assert with_refs[0].score > (no_refs[0].score if no_refs else 0)


# ---------------------------------------------------------------- basic: selection

def test_select_respects_density_budget():
    sentences = [sent(i, f"We show result number {i} in this study.", section="Results", para=i) for i in range(40)]
    chosen = select(score_sentences(sentences), sentences, 0.15)
    assert len(chosen) == round(0.15 * 40)


def test_select_prefers_uncovered_paragraphs():
    # Two equally scored sentences per paragraph; with budget 2, picks should land in different paragraphs.
    sentences = [sent(i, "We show a clear result for this case.", section="Results", para=i // 2) for i in range(10)]
    chosen = select(score_sentences(sentences), sentences, 0.2)
    paragraphs = [sentences[c.sentence_id].paragraph_id for c in chosen]
    assert len(paragraphs) == len(set(paragraphs))


def test_section_cap_is_proportional():
    big = [sent(i, "We show a result here in detail.", section="Results", para=i) for i in range(50)]
    small = [sent(50 + i, "We describe the setup used here.", section="Conclusion", para=50 + i) for i in range(2)]
    sentences = big + small
    chosen = select(score_sentences(sentences), sentences, 0.2)
    in_conclusion = sum(1 for c in chosen if c.sentence_id >= 50)
    assert in_conclusion <= 1  # 1.2 x 0.2 x 2 sentences rounds up to 1


# ---------------------------------------------------------------- basic: geometry

def blank_doc(pages=2, w=612, h=792):
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page(width=w, height=h)
    return doc


def test_rect_is_flipped_to_pdf_coordinates():
    s = sent(0, "We propose a method.", words=[word("We", x0=72, y0=100, x1=90, y1=112), word("method.", x0=200, y0=100, x1=300, y1=112)])
    (h,) = _highlights([Selection(0, "contribution", "novelty", 1.0, "")], [s], blank_doc())
    assert h["rects"] == [[72.0, 680.0, 300.0, 692.0]]  # y flipped: 792 - 112, 792 - 100
    assert SORT_INDEX.match(h["sort_index"]) and h["sort_index"].endswith("|00100")


def test_one_rect_per_line():
    s = sent(0, "Two lines.", words=[word("Two", line=0, y0=100, y1=112), word("lines.", line=1, y0=114, y1=126)])
    (h,) = _highlights([Selection(0, "result", "result", 1.0, "")], [s], blank_doc())
    assert len(h["rects"]) == 2


# ---------------------------------------------------------------- edge cases

def test_empty_input():
    assert score_sentences([]) == []
    assert select([], [], 0.15) == []


def test_tiny_paper_still_gets_at_least_one_highlight():
    sentences = [sent(0, "We propose a novel decoder for this task.")]
    assert len(select(score_sentences(sentences), sentences, 0.05)) == 1  # budget never rounds to 0


def test_no_headings():
    sentences = [sent(0, "We show that the method works on all data sets.", section=None)]
    (sel,) = score_sentences(sentences)
    assert sel.facet in {"contribution", "method", "result"}


def test_length_ack_and_link_filters():
    long = "We show " + "very " * 80 + "much."
    ranked = score_sentences([sent(0, "We show it."),  # 3 words
                              sent(1, long),
                              sent(2, "We thank the reviewers for their helpful comments here.", section="Acknowledgments"),
                              sent(3, "Our code is available at github.com/x/y for everyone.")])
    assert ranked == []


def test_gap_cue_ignored_in_methods():
    text = "It remains unclear whether the signal is stable across days."
    assert "gap cue" in score_sentences([sent(0, text, section="Discussion")])[0].why
    assert not any("gap cue" in r.why for r in score_sentences([sent(0, text, section="Materials and Methods")]))


def test_citation_heavy_detection():
    assert sc._citation_heavy("as shown before (smith et al., 2005; lee, 2010; wu, 2012).")
    assert sc._citation_heavy("as covered before [3] and [7] and [12], the method is common.")  # three numeric citations
    assert not sc._citation_heavy("we used the filter described previously (wessberg et al., 2000).")


def test_sentence_across_page_break_becomes_two_highlights():
    s = sent(0, "Spans two pages.", words=[word("Spans", page=0, line=0), word("pages.", page=1, line=0)])
    hs = _highlights([Selection(0, "result", "result", 1.0, "")], [s], blank_doc())
    assert sorted(h["page_index"] for h in hs) == [0, 1]
    assert all(SORT_INDEX.match(h["sort_index"]) for h in hs)


def test_offset_page_box():
    # A page whose box doesn't start at (0, 0): the flip must use PyMuPDF's transformation, not height - y.
    doc = pymupdf.open()
    page = doc.new_page(width=612, height=792)
    page.set_mediabox(pymupdf.Rect(9, 9, 594, 792))
    s = sent(0, "Offset page.", words=[word("Offset", x0=50, y0=100, x1=120, y1=112)])
    (h,) = _highlights([Selection(0, "result", "result", 1.0, "")], [s], doc)
    back = pymupdf.Rect(*h["rects"][0]) * page.transformation_matrix
    assert tuple(back) == pytest.approx((50, 100, 120, 112), abs=0.01)
    assert h["rects"][0][0] == pytest.approx(59, abs=0.01)  # the 9 pt box offset is applied


# ---------------------------------------------------------------- end to end and the HTTP route

def test_run_on_real_pdf():
    result = run(str(ALFRED), 0.15, title="Alfred: A System for Prompted Weak Supervision")
    assert result["stats"]["n_sentences"] > 0 and result["highlights"]
    for h in result["highlights"]:
        assert SORT_INDEX.match(h["sort_index"]) and h["rects"]
        assert all(0 <= v <= 1000 for rect in h["rects"] for v in rect)


@pytest.fixture
def no_request_log(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "CACHE_DIR", tmp_path)
    monkeypatch.setattr(app, "REQUEST_LOG", tmp_path / "requests.jsonl")


def test_route_missing_pdf(no_request_log):
    with pytest.raises(HTTPException) as e:
        app.highlight(app.HighlightRequest(pdf_path="/no/such/file.pdf"))
    assert e.value.status_code == 404


def test_route_density_out_of_range():
    with pytest.raises(Exception):
        app.HighlightRequest(pdf_path=str(ALFRED), density=0.5)


def test_route_pdf_without_text(no_request_log, tmp_path):
    blank = tmp_path / "blank.pdf"
    blank_doc(1).save(blank)
    with pytest.raises(HTTPException) as e:
        app.highlight(app.HighlightRequest(pdf_path=str(blank)))
    assert e.value.status_code == 422


def test_route_encrypted_pdf(no_request_log, tmp_path):
    locked = tmp_path / "locked.pdf"
    d = blank_doc(1)
    d[0].insert_text((72, 72), "We propose a method.")
    d.save(locked, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="secret")
    with pytest.raises(HTTPException) as e:
        app.highlight(app.HighlightRequest(pdf_path=str(locked)))
    assert e.value.status_code == 422


def test_route_logs_and_returns(no_request_log, tmp_path):
    response = app.highlight(app.HighlightRequest(pdf_path=str(ALFRED), title="Alfred"))
    assert response.scorer and response.stats.n_sentences > 0
    assert (tmp_path / "requests.jsonl").read_text().count("\n") == 1


# ---------------------------------------------------------------- Results-section moves

def test_finding_without_we_outranks_paragraph_opener():
    opener = sent(0, "We next examined the firing rates of the recorded units in detail.", section="Results", para=0)
    finding = sent(1, "Firing rates were significantly higher in the ipsilateral condition (p < 0.01).", section="Results", para=0)
    ranked = score_sentences([opener, finding])
    assert ranked[0].sentence_id == 1 and "reporting words" in ranked[0].why


def test_results_paragraph_allows_a_second_pick():
    # One results paragraph with two strong findings, one weak other paragraph: both findings can be picked.
    S = [sent(0, "Accuracy was significantly higher than the baseline (p < 0.01).", section="Results", para=0),
         sent(1, "Errors were lower for long sentences, which suggests better context use.", section="Results", para=0)]
    S += [sent(2 + i, "Plain text without any cue words at all here.", section="Results", para=1 + i) for i in range(8)]
    chosen = {c.sentence_id for c in select(score_sentences(S), S, 0.2)}
    assert {0, 1} <= chosen


# ---------------------------------------------------------------- position and paper-level patterns

def test_discussion_opening_and_related_work():
    S = [sent(0, "Prior systems used handcrafted features for this decoding task.", section="2 Related Work", para=0),
         sent(1, "The decoder tracked arm position with high accuracy in both animals.", section="5 Discussion", para=1),
         sent(2, "Electrode impedance was checked before every recording session.", section="5 Discussion", para=2)]
    fired = {r.sentence_id: r.why for r in score_sentences(S)}
    assert "discussion opening" in fired[1] and "discussion opening" not in fired.get(2, "")
    assert 0 not in fired  # related work alone scores below zero


def test_key_terms_are_the_papers_own_frequent_words():
    common = "ipsilateral decoder ensemble kinematics cortex"
    S = [sent(i, f"The {common} measurement number {i} was stored.", section="Results", para=i) for i in range(6)]
    S.append(sent(6, "Some unrelated words about weather and cooking appear here.", section="Results", para=9))
    fired = {r.sentence_id: r.why for r in score_sentences(S)}
    assert "key terms" in fired[0] and "key terms" not in fired.get(6, "")


def test_summary_phrase():
    (sel,) = score_sentences([sent(0, "Taken together, these results show a bilateral representation.", section="Results")])
    assert "summary phrase" in sel.why
