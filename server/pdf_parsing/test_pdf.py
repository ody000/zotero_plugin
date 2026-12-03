from pdf import _Line, _group_sections, _is_equation, _join_wrapped, _sort_reading_order

"""
run with: uv run pytest -v
"""
def make_line(
    text: str,
    *,
    page: int = 0,
    block: int = 0,
    block_start: bool = True,
    x0: float = 72.0,
    y0: float = 100.0,
    x1: float = 300.0,
    y1: float = 112.0,
    size: float = 10.0,
    bold: bool = False,
) -> _Line:
    return _Line(page, block, block_start, x0, y0, x1, y1, text, size, bold, 612.0, 792.0)


def test_join_wrapped_hyphens():
    assert _join_wrapped(["classi-", "fier"]) == "classifier"
    assert _join_wrapped(["well-", "known method"]) == "well-known method"


def test_is_equation():
    assert _is_equation("x = (a + b) / c")
    assert _is_equation("(12)")
    assert not _is_equation("We set learning rate x = 0.01 during training.")


def test_two_column_reading_order():
    lines = [
        make_line("Title spanning both columns", x0=72, x1=540, y0=80, y1=96),
        make_line("L1", x0=72, x1=280, y0=120, y1=132),
        make_line("R1", x0=330, x1=540, y0=120, y1=132),
        make_line("L2", x0=72, x1=280, y0=140, y1=152),
        make_line("R2", x0=330, x1=540, y0=140, y1=152),
        make_line("L3", x0=72, x1=280, y0=160, y1=172),
        make_line("R3", x0=330, x1=540, y0=160, y1=172),
    ]
    ordered = [ln.text for ln in _sort_reading_order(lines, page_w=612.0)]
    assert ordered == ["Title spanning both columns", "L1", "L2", "L3", "R1", "R2", "R3"]


def test_group_sections_skips_abstract_and_stops_at_references():
    lines = [
        make_line("Abstract", size=12.0, bold=True),
        make_line("This abstract sentence should be skipped entirely."),
        make_line("1. Introduction", size=12.0, bold=True),
        make_line("First body sentence is kept here."),
        make_line("References", size=12.0, bold=True),
        make_line("[1] Smith et al. Should not appear."),
    ]
    _, sections = _group_sections(lines, body_size=10.0)
    as_text = [(title, [" ".join(ln.text for ln in para) for para in paras]) for title, paras in sections]
    assert as_text == [("1. Introduction", ["First body sentence is kept here."])]

# ---- robustness fixes (headings in another style, abstract guard, heading-less references)

def titles(lines, body_size=10.0):
    return [title for title, _ in _group_sections(lines, body_size)[1]]


def body_line(i, text="Body text continues here with a full sentence.", **kw):
    # Each line its own block, ending a sentence, spaced like a paragraph of its own.
    return make_line(text, block=i, y0=100 + 14 * i, y1=112 + 14 * i, page=i // 40, **kw)


def test_small_roman_numeral_headings_match_known_heading_style():
    # IEEE style: headings are 8 pt, not bold, smaller than the 10 pt body.
    lines = [make_line("I. INTRODUCTION", size=8.0), body_line(1),
             make_line("II. RELATED WORK", size=8.0, block=2), body_line(3),
             make_line("TABLE I", size=8.0, block=4), body_line(5)]
    assert titles(lines) == ["I. INTRODUCTION", "II. RELATED WORK"]  # "TABLE I" is not a heading


def test_plain_numbered_heading_in_body_style():
    lines = [make_line("1. Introduction"), body_line(1), make_line("2. Inference of jumps", block=2), body_line(3)]
    assert titles(lines) == ["1. Introduction", "2. Inference of jumps"]


def test_abstract_without_following_heading_keeps_the_body():
    lines = [make_line("Abstract", size=12.0, bold=True)] + [body_line(i) for i in range(1, 61)] + \
            [make_line("References", size=12.0, bold=True, block=99)]
    sections = _group_sections(lines, body_size=10.0)[1]
    kept = sum(len(para) for _, paras in sections for para in paras)
    assert 50 <= kept < 60  # the first paragraph (the abstract) is dropped, the body is kept


def test_short_abstract_still_skipped():
    lines = [make_line("Abstract", size=12.0, bold=True), body_line(1, "The abstract text."),
             make_line("1. Introduction", size=12.0, bold=True, block=2), body_line(3, "Body sentence here.")]
    assert titles(lines) == ["1. Introduction"]


def test_reference_list_without_heading_is_cut():
    body = [make_line("1. Introduction", size=12.0, bold=True)] + [body_line(i) for i in range(1, 30)]
    refs = [body_line(30 + i, f"[{i + 1}] A. Author, Phys. Rev. Lett. {100 + i}, 1 (2019).") for i in range(6)]
    texts = [ln.text for _, paras in _group_sections(body + refs, body_size=10.0)[1] for para in paras for ln in para]
    assert not any(t.startswith("[") for t in texts) and len(texts) == 29
