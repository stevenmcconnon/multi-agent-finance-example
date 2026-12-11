"""Ingest parse boundary: HTML to named sections (SEC item headings) and sentence-aware chunks."""

from __future__ import annotations

from itertools import pairwise

from finance_agents.ingest import parse


def _text(n_sentences: int, words_per: int = 10) -> str:
    return " ".join(" ".join(f"s{i}w{j}" for j in range(words_per - 1)) + f" s{i}end." for i in range(n_sentences))


def test_chunker_no_empty_chunks_and_overlap_is_sentence_tail():
    chunks = parse.chunk([("Item 1", _text(250))], size=100, overlap=20)
    assert len(chunks) > 2
    assert all(section == "Item 1" and text.strip() for section, text in chunks)
    for (_, a), (_, b) in pairwise(chunks):
        tail = a.split()[-20:]  # 2 ten-word sentences carried over
        assert b.split()[:20] == tail
        assert a.endswith("end.")  # boundary on a sentence end
    assert "s249end." in chunks[-1][1]  # nothing lost at the end


def test_chunker_hard_splits_a_giant_sentence_and_skips_empty_sections():
    chunks = parse.chunk([("x", " ".join(["w"] * 1500) + " end."), ("empty", "   ")], size=700, overlap=80)
    assert [s for s, _ in chunks] == ["x", "x", "x"]
    assert all(len(t.split()) <= 700 + 80 for _, t in chunks)


def test_parse_html_sections_and_hidden_xbrl_dropped():
    html = (
        b"<html><body><ix:header><p>HIDDEN</p></ix:header><script>var x=1</script>"
        b"<h2>Item 1. Business</h2><p>We make things.</p><p>Lots of them.</p><h2>Item 1A</h2><p>Risk.</p>"
    )
    assert parse.parse(html, "text/html") == [
        ("Item 1. Business", "We make things. Lots of them."),
        ("Item 1A", "Risk."),
    ]


def test_parse_html_drops_xml_declaration_and_comments():
    from finance_agents.ingest.parse import parse_html

    html = b"<?xml version='1.0' encoding='ASCII'?><html><body><!-- hidden --><p>Visible prose.</p></body></html>"
    text = " ".join(t for _, t in parse_html(html))
    assert "xml" not in text and "hidden" not in text and "Visible prose." in text


def test_parse_10k_items_name_sections_and_the_table_of_contents_does_not():
    html = (
        b"<html><body><div>Annual report cover.</div>"
        # table of contents: the same headings, split across cells
        b"<table><tr><td>Part I</td></tr><tr><td><a>Item 1.</a></td><td><a>Business</a></td><td>1</td></tr>"
        b"<tr><td><a>Item 1A.</a></td><td><a>Risk Factors</a></td><td>5</td></tr></table>"
        b"<div><span>PART I</span></div><div><span>Item 1.&#160;&#160;&#160;Business</span></div>"
        b"<div>We make phones. See Part I, Item 1A of this Form 10-K under the heading Risk Factors.</div>"
        b"<div>PART I</div><div>Item 1A</div>"  # running page header: no period, not a heading
        b"<p><span>ITEM 1A. RIS</span><span>K FACTORS</span></p>"  # one styled heading, two text nodes
        b"<div>Our supply chain is concentrated.</div>"
        b"<div>As set out in <a>Item 7. Management's Discussion</a>, costs rose.</div>"
        b"</body></html>"
    )
    sections = parse.parse(html, "text/html")
    assert [s for s, _ in sections] == ["Cover page", "Item 1. Business", "Item 1A. RISK FACTORS"]
    cover, business, risks = (t for _, t in sections)
    assert cover.startswith("Annual report cover.") and "Risk Factors 5" in cover  # the contents stay on the cover
    assert business.startswith("We make phones.")
    assert (
        "supply chain" in risks and "As set out in Item 7. Management's Discussion , costs rose." in risks
    )  # a cross-reference
    assert {s for s, _ in parse.chunk(sections)} == {s for s, _ in sections}


def test_parse_8k_items_with_and_without_an_inline_title():
    html = (
        "<html><body><p>FORM 8-K CURRENT REPORT</p>"
        "<p>Item 5.02. Departure of Directors or Certain Officers; Election of Directors; Appointment of "
        "Certain Officers; Compensatory Arrangements of Certain Officers. </p><p>(b) A director will not stand.</p>"
        "<div><div><span>Item 8.01</span></div><div><span>Other Events.</span></div></div><div>Notes were sold.</div>"
        "</body></html>"
    ).encode()
    assert parse.parse(html, "text/html") == [
        ("Cover page", "FORM 8-K CURRENT REPORT"),
        (
            "Item 5.02. Departure of Directors or Certain Officers; Election of Directors; Appointment of "
            "Certain Officers; Compensatory Arrangements of Certain Officers",
            "(b) A director will not stand.",
        ),
        ("Item 8.01. Other Events", "Notes were sold."),
    ]
