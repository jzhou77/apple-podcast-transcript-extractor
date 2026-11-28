"""Parse Apple Podcasts TTML transcripts into sentence records.

Apple's TTML nests <p> (one speaker turn) > <span unit="sentence"> >
<span unit="word">. Words that Apple recognized as URLs carry an href
attribute. Times are TTML clock values ("6.760", "1:01.840").
"""

from dataclasses import dataclass, field
import xml.etree.ElementTree as ET

TT_NS = "{http://www.w3.org/ns/ttml}"
UNIT_ATTR = "{http://podcasts.apple.com/transcript-ttml-internal}unit"
AGENT_ATTR = "{http://www.w3.org/ns/ttml#metadata}agent"


@dataclass
class Sentence:
    index: int          # position in the episode, 0-based
    paragraph: int      # index of the enclosing <p>
    begin: float        # seconds
    end: float          # seconds
    speaker: str        # e.g. "SPEAKER_1", or "" if absent
    text: str
    hrefs: list = field(default_factory=list)


def parse_ttml_time(value):
    """Parse a TTML clock value ("6.760", "1:01.840", "1:02:03.5") to seconds."""
    seconds = 0.0
    for part in value.split(':'):
        seconds = seconds * 60 + float(part)
    return seconds


def _unit(element):
    return element.get(UNIT_ATTR) or element.get("unit")


def _span_text(span):
    """Text of a sentence span: its word spans joined, whitespace normalized."""
    words = []
    for word in span.iter():
        if word is span:
            continue
        if word.text:
            words.append(word.text)
    if not words and span.text:
        words.append(span.text)
    return " ".join(" ".join(words).split())


def parse_sentences(ttml_content):
    """Return the transcript's sentences in order as a list of Sentence."""
    root = ET.fromstring(ttml_content)
    sentences = []
    paragraphs = root.iter(TT_NS + "p")
    for p_index, p in enumerate(paragraphs):
        speaker = p.get(AGENT_ATTR, "")
        sentence_spans = [s for s in p if s.tag.endswith("span") and _unit(s) == "sentence"]
        if not sentence_spans:
            # Treat the whole paragraph as one sentence.
            sentence_spans = [p]
        for span in sentence_spans:
            text = _span_text(span)
            if not text:
                continue
            hrefs = [w.get("href") for w in span.iter() if w.get("href")]
            begin = span.get("begin") or p.get("begin") or "0"
            end = span.get("end") or p.get("end") or begin
            sentences.append(Sentence(
                index=len(sentences),
                paragraph=p_index,
                begin=parse_ttml_time(begin),
                end=parse_ttml_time(end),
                speaker=speaker,
                text=text,
                hrefs=[h.rstrip(".,;:") for h in hrefs],
            ))
    return sentences


def parse_sentences_file(path):
    with open(path, "r", encoding="utf-8") as f:
        return parse_sentences(f.read())
