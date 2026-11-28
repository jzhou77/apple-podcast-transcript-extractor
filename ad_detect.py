"""Rule-based detection of ads in podcast transcripts.

Works on Sentence records from ttml_sentences.py. Pure functions: no file or
database access. See README "Ads and coupons" for the approach.
"""

from dataclasses import dataclass, field
import re

# --- Cue rules ---------------------------------------------------------------

# Sponsor openers, anchored at the start of a sentence ("...a troll farm
# sponsored by..." mid-sentence is not an ad). Group "biz" captures the sponsor.
_BIZ = r"(?P<biz>[^.,;!?]{2,60}?)"
OPENER_RES = [re.compile(p, re.I) for p in (
    r"^(?:and |but )?(?:support|funding) for (?:this|the|today's) (?:show|podcast|episode|program)"
    r"(?: today)?(?: and (?:the|this) [^.]{0,40})? (?:comes|is coming|came) from " + _BIZ + r"(?:[.,;!?]|$| and | where | which | the )",
    r"^(?:and )?(?:this|today's|the) (?:episode|show|podcast|program|segment)(?: of [^.]{1,40})?"
    r"(?: is| was)? (?:brought to you|sponsored|supported|presented|made possible)(?: in part)?(?: today)? by " + _BIZ + r"(?:[.,;!?]|$| and )",
    r"^(?:and )?(?:today'?s? |this )?(?:show|episode|podcast)? ?(?:is )?(?:brought to you|sponsored)(?: in part)? by " + _BIZ + r"(?:[.,;!?]|$| and )",
    r"^(?:this|today's) (?:episode|show|podcast) is (?:supported|powered) by " + _BIZ + r"(?:[.,;!?]|$| and )",
    r"^(?:(?:and )?now,? )?(?:a|one more|another) (?:quick )?(?:word|message) from (?:our|today's|this week's) sponsors?"
    r"(?:,? " + _BIZ + r"(?:[.,;!?]|$))?",
    r"^(?:thanks|thank you) (?:again )?to (?:our|today's) sponsors?,? " + _BIZ + r"(?:[.,;!?]|$| for )",
    r"^(?:this|today's) (?:episode|show|podcast) is (?:also )?(?:brought to (?:you|us)|sponsored) by " + _BIZ + r"(?:[.,;!?]|$)",
    r"^(?:and )?(?:today's|this) (?:episode|show|podcast) is (?:also )?brought to us by " + _BIZ + r"(?:[.,;!?]|$| and )",
    r"\backnowledge (?:one of )?(?:our|today's) (?:sponsors?|partners?),? " + _BIZ + r"(?:[.,;!?]|$)",
    r"^(?:and )?(?:our|today's|this episode's) (?:next |final |last |first )?(?:sponsor|partner) (?:is|today is) " + _BIZ + r"(?:[.,;!?]|$)",
)]

URL_RE = re.compile(
    r"\b((?:www\.)?[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.(?:com|io|co|net|org|ai|app|me|us|fm|tv|xyz|health|money|shop|store|ly|gg|link|so))"
    r"(/[a-z0-9_\-/]+)?\b", re.I)
SPOKEN_URL_RE = re.compile(r"(?<![\w'])([a-z0-9]+) dot (com|io|co|net|org|ai)(?: slash ([a-z0-9]+))?\b", re.I)

STRONG_OFFER_RE = re.compile(
    r"(?:promo|discount|coupon|offer) code|\b(?:use|using|with|enter|apply) (?:the |my |our )?code\b"
    r"|\d+ ?(?:%|percent) off|\$\s?\d[\d,]*(?: dollars)? off|\d+ dollars off|free trial|gift card"
    r"|first (?:month|year|box|order|week)s? (?:for )?free|free shipping|money[- ]back guarantee"
    r"|terms (?:and conditions )?(?:may )?apply|rules and restrictions|restrictions (?:may )?apply"
    r"|see (?:the )?offer|exclusive (?:offer|deal)|special offer|limited[- ]time offer"
    r"|(?:\bfor|get|try|claim) (?:a |your )?(?:free|\d+%)|at checkout|\bfor free\b"
    r"|sign up (?:today|now) at|get started (?:today|for free)|order (?:now|today)"
    r"|vary by (?:state|plan|location)|not all applicants|subject to (?:credit )?(?:approval|eligibility)"
    r"|use our link|so they know we sent you|see (?:store|site|website|offer page)s?(?: online)? for details"
    r"|\bus only\b|while supplies last|void where prohibited|member fdic|issued by [A-Z]|pursuant to (?:a )?license"
    r"|not (?:a |an )?(?:bank|deposit)|investing involves risk|involves (?:a )?risk of loss", re.I)
CTA_RE = re.compile(
    r"\b(?:visit|head (?:on )?over to|head to|go to|check out|learn more at|find out more at|download|"
    r"sign up|get started|start (?:your|a) free|available at|shop (?:now )?at|text [A-Z]+ to|"
    r"learn more|find out more|try it (?:free|today)|claim (?:your|this))\b", re.I)
PRE_BREAK_RE = re.compile(
    r"\b(?:let'?s take a (?:quick |short )?break|we'?ll be right back|when we come back|"
    r"after (?:the|this) (?:break|quick break)|stay with us|we'?ll be back|quick break)\b", re.I)
POST_BREAK_RE = re.compile(
    r"^(?:and |so |okay,? |ok,? |all right,? |alright,? |now,? )*(?:we'?re )?(?:let'?s get )?back to (?:the|our) "
    r"(?:show|episode|conversation|interview|program)|^(?:and )?we'?re back\b|^welcome back\b", re.I)
PROMO_RE = re.compile(
    r"wherever you (?:get|listen to|tune in|listen)(?: to)? ?(?:your )?(?:podcasts?)?\b|listen (?:now |free )?(?:on|wherever)|"
    r"new episodes (?:drop|are out|every|available)|search for [^.]{2,60} (?:wherever|in your podcast)|"
    r"(?:follow|subscribe to) [^.]{2,60} (?:wherever|on apple podcasts|on spotify)", re.I)

_CODE = r"([A-Za-z0-9][A-Za-z0-9-]{2,})"
# A promo code needs an explicit phrase: "use code X", "promo code X",
# "code X at checkout". A bare "code X" is just as often talk about software.
# "That's framer.com/pivot." / "Again, that's eightsleep.com/huberman to get..."
CLOSING_RE = re.compile(r"^(?:and |so,? |again,? |once again,? |one more time,? )?that(?:'s| is)\b", re.I)
# The show signing off; an ad's pitch never reaches back past these.
SIGNOFF_RE = re.compile(
    r"\bthanks? (?:you )?(?:so much )?for (?:watching|listening|joining us)\b|\bsee you (?:next|in|on|back|tomorrow)\b|"
    r"\bthat'?s (?:all|it) for (?:this|today)", re.I)

CODE_RE = re.compile(
    r"\b(?:promo|discount|coupon|offer) code[:\s]+" + _CODE +
    r"|\b(?:use|using|with|enter|apply) (?:the |my |our )?(?:promo )?code[:\s]+" + _CODE +
    r"|\bcode[:\s]+" + _CODE + r" (?:at|during) checkout", re.I)
CODE_STOPWORDS = {"at", "for", "to", "the", "and", "checkout", "is", "below", "in", "when",
                  "that", "this", "you", "your", "on", "a", "an", "with"}
OFFER_RE = re.compile(
    r"\d+ ?(?:%|percent) off|\$\s?\d[\d,]*|\d+ dollars|free trial|gift card|for free|\bfree\b|"
    r"first (?:month|year|box|order)|discount|save \d+", re.I)

BIZ_PREFIX_RE = re.compile(r"^(?:our (?:friends|partners|sponsor) (?:at|over at)|the (?:folks|team|people) at|our friends|our sponsor,?)\s+", re.I)

MAX_AD_SECONDS = 150
MAX_PITCH_WITHOUT_ANCHOR = 90   # seconds of pitch allowed before a URL/offer shows up
MAX_PROMO_LOOKBACK = 45         # seconds a promo block may reach back from its cue
MAX_AD_PARAGRAPH_SECONDS = 120  # a speaker turn longer than this is not a standalone ad
MIN_SPOT_SECONDS = 8            # shortest standalone brand spot filled into an ad break
MIN_KNOWN_SHINGLES = 6          # a sentence needs ~9 words before it can match a known ad
MAX_PITCH_LOOKBACK = 60         # seconds an ad cue may reach back to find where its pitch starts


# --- Normalization and repetition ---------------------------------------------

def tokens(text):
    text = text.lower().replace("%", " percent ")
    return re.findall(r"[a-z0-9]+", text)


def shingles(text, n=4):
    toks = tokens(text)
    if len(toks) < n:
        return {tuple(toks)} if len(toks) >= 3 else set()
    return {tuple(toks[i:i + n]) for i in range(len(toks) - n + 1)}


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


class RepetitionIndex:
    """Which sentence 4-grams occur in which episodes."""

    def __init__(self):
        self._eps = {}

    def add_episode(self, ep_key, sentences):
        for s in sentences:
            for sh in shingles(s.text):
                self._eps.setdefault(sh, set()).add(ep_key)

    def repeated_fraction(self, ep_key, sentence):
        """Share of the sentence's 4-grams that also occur in another episode."""
        shs = shingles(sentence.text)
        if not shs:
            return 0.0
        hits = sum(1 for sh in shs if len(self._eps.get(sh, ())) > 1 or
                   (sh in self._eps and ep_key not in self._eps[sh]))
        return hits / len(shs)


class KnownAds:
    """4-grams of ads already detected (this scan or earlier ones), per business."""

    def __init__(self):
        self._owners = {}   # 4-gram -> set of business keys

    def add(self, business, text):
        key = business_key(business) or "?"
        for sh in shingles(text):
            self._owners.setdefault(sh, set()).add(key)

    def match(self, sentence):
        """(fraction of the sentence's 4-grams found in one known ad, business key)."""
        shs = shingles(sentence.text)
        if len(shs) < MIN_KNOWN_SHINGLES:
            # Short sentences share common phrases ("the last time you") with
            # some ad by chance; too little text to judge.
            return 0.0, None
        hits = {}
        for sh in shs:
            for key in self._owners.get(sh, ()):
                hits[key] = hits.get(key, 0) + 1
        if not hits:
            return 0.0, None
        key, count = max(hits.items(), key=lambda kv: kv[1])
        return count / len(shs), key


# --- Field extraction -----------------------------------------------------------

def business_key(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def clean_business(name):
    name = BIZ_PREFIX_RE.sub("", name.strip(" .,'\"")).strip()
    name = re.sub(r"^(?:the )", "", name, flags=re.I) if len(name.split()) > 1 else name
    return name[:60] or None


def normalize_url(url):
    url = url.lower().strip(" .,;:!?)\"'")
    url = re.sub(r"^https?://", "", url)
    url = re.sub(r"^www\.", "", url)
    return url.rstrip("/")


def find_urls(sentence):
    urls = [normalize_url(h) for h in sentence.hrefs]
    for m in URL_RE.finditer(sentence.text):
        u = normalize_url(m.group(1) + (m.group(2) or ""))
        if u not in urls and not any(x.startswith(u) for x in urls):
            urls.append(u)
    for m in SPOKEN_URL_RE.finditer(sentence.text):
        u = normalize_url(m.group(1) + "." + m.group(2) +
                          ("/" + m.group(3) if m.group(3) else ""))
        if u not in urls:
            urls.append(u)
    # Drop transcription junk like "the.com" ("the. Companies...").
    return [u for u in urls if len(domain_label(u)) >= 3 and domain_label(u) not in _COMMON_WORDS]


def find_opener(sentence):
    for rx in OPENER_RES:
        m = rx.search(sentence.text)
        if m:
            return True, clean_business(m.groupdict().get("biz") or "")
    return False, None


def all_codes(text):
    return [next(g for g in m.groups() if g) for m in CODE_RE.finditer(text)]


def find_code(text):
    for code in all_codes(text):
        code = code.strip("-.")
        if code.lower() in CODE_STOPWORDS or not re.search(r"[A-Z0-9]", code):
            continue
        return code
    return None


def find_offer(sentences):
    """The first sentence that states a concrete offer (discount, free trial, gift card...)."""
    for s in sentences:
        if OFFER_RE.search(s.text) and STRONG_OFFER_RE.search(s.text):
            return s.text[:240]
    return None


def domain_label(url):
    host = url.split("/")[0]
    parts = host.split(".")
    return parts[-2] if len(parts) >= 2 else host


def is_own_domain(url, show_title):
    """True when the URL's domain looks like the show's own site (fastersmarter.io
    for "Think Fast Talk Smart", economist.com for "...The Economist")."""
    if not show_title:
        return False
    label = domain_label(url)
    words = [w for w in tokens(show_title) if len(w) >= 4 and w not in
             {"podcast", "show", "with", "from", "talk", "network", "daily", "radio", "episode"}]
    return any(w in label or (len(label) >= 5 and label in w) for w in words) or \
        sum(1 for w in tokens(show_title) if len(w) >= 4 and w[:4] in label) >= 2


# --- Detection -------------------------------------------------------------------

@dataclass
class AdBlock:
    start: int              # first sentence index (inclusive)
    end: int                # last sentence index (inclusive)
    begin: float            # seconds
    end_time: float         # seconds
    kind: str               # "sponsor", "promo" or "self"
    business: str = None
    urls: list = field(default_factory=list)
    code: str = None
    offer: str = None
    text: str = ""

    @property
    def domain(self):
        return self.urls[0].split("/")[0] if self.urls else None


@dataclass
class _Signals:
    opener: bool = False
    business: str = None
    urls: list = field(default_factory=list)
    strong: bool = False
    cta: bool = False
    pre_break: bool = False
    post_break: bool = False
    signoff: bool = False
    closing: bool = False
    promo: bool = False
    known: float = 0.0
    known_key: str = None   # business the known text belongs to
    repeated: float = 0.0

    @property
    def anchor(self):
        return bool(self.urls) or self.strong or self.promo or self.known >= 0.6

    @property
    def ad_like(self):
        return self.anchor or self.cta or self.opener


def _signals(sentences, ep_key, repetition, known):
    out = []
    for s in sentences:
        sig = _Signals()
        sig.opener, sig.business = find_opener(s)
        sig.urls = find_urls(s)
        sig.strong = bool(STRONG_OFFER_RE.search(s.text))
        sig.cta = bool(CTA_RE.search(s.text))
        sig.pre_break = bool(PRE_BREAK_RE.search(s.text)) and not sig.opener
        sig.post_break = bool(POST_BREAK_RE.search(s.text))
        sig.signoff = bool(SIGNOFF_RE.search(s.text))
        sig.closing = bool(sig.urls) and bool(CLOSING_RE.search(s.text))
        sig.promo = bool(PROMO_RE.search(s.text))
        if known is not None:
            sig.known, sig.known_key = known.match(s)
        if repetition is not None and ep_key is not None:
            sig.repeated = repetition.repeated_fraction(ep_key, s)
        out.append(sig)
    return out


URL_INTRO_RE = re.compile(
    r"\b(?:at|to|visit|that's|that is|on)\s+(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\."
    r"(?:com|io|co|net|org|ai|app|me|us|fm|tv|xyz|health|money|shop|store|ly|gg|link|so)\b"
    r"|^(?:www\.)?[a-z0-9-]+\.(?:com|io|co|net|org|ai)\b", re.I)


def _is_weak_seed(sig, text):
    """A URL introduced as "at / to / visit / that's X.com": an ad tail when the
    rest of the ad has no cue words, but also how guests mention their sites."""
    return bool(sig.urls) and bool(URL_INTRO_RE.search(text))


def _is_seed(sig, text):
    """A sentence that can start an ad block on its own."""
    if sig.opener:
        return True
    if sig.urls and (sig.strong or sig.cta or sig.repeated >= 0.6 or sig.known >= 0.6):
        return True
    if sig.strong and find_code(text):
        return True
    return sig.known >= 0.75


def _mentions_own_show(text, show_title):
    if not show_title:
        return False
    title = " ".join(tokens(show_title))
    core = " ".join(tokens(re.split(r"[:\-–|(]", show_title)[0]))
    t = " ".join(tokens(text))
    return bool(core) and (core in t or title in t)


def detect_ads(sentences, show_title=None, ep_key=None, repetition=None, known=None):
    """Find ad blocks in one episode's sentences.

    repetition: RepetitionIndex over the episodes being scanned (optional).
    known:      KnownAds from earlier detections (optional).
    Returns AdBlock list in transcript order.
    """
    sigs = _signals(sentences, ep_key, repetition, known)
    n = len(sentences)
    taken = [False] * n
    blocks = []

    para_bounds = _paragraph_bounds(sentences)
    content_speakers = _content_speakers(sentences, para_bounds)

    def stop_before(j):
        return taken[j] or sigs[j].post_break or sigs[j].pre_break

    i = 0
    while i < n:
        sig = sigs[i]
        seed = _is_seed(sig, sentences[i].text)
        weak = not seed and _is_weak_seed(sig, sentences[i].text)
        if taken[i] or not (seed or weak or sig.promo):
            i += 1
            continue
        seed = seed or weak
        if not seed:
            block = _promo_block(i, sentences, sigs, taken, show_title)
            if block:
                blocks.append(block)
                for k in range(block.start, block.end + 1):
                    taken[k] = True
                i = block.end + 1
            else:
                i += 1
            continue

        # Back-extend: an opener earlier in the pitch, the start of a short
        # speaker turn (inserted ads are their own turn), or sentences
        # known/repeated as part of this ad in other episodes.
        start = i
        if not sig.opener:
            start = _pitch_start(i, sentences, sigs, taken, para_bounds)
            k = start - 1
            while k >= 0 and not stop_before(k) and sentences[i].begin - sentences[k].begin <= 60:
                if sigs[k].opener:
                    start = k
                    break
                if sigs[k].known >= 0.6 or (sigs[k].repeated >= 0.8 and sigs[k].ad_like):
                    start = k
                    k -= 1
                    continue
                if sigs[k].known >= 0.4 and sigs[k].repeated >= 0.6:
                    start = k
                    k -= 1
                    continue
                break

        # Forward-extend.
        end = i
        last_anchor = i if sigs[i].anchor else None
        seen_url = any(sigs[k].urls for k in range(start, i + 1))
        domains = {domain_label(u) for k in range(start, i + 1) for u in sigs[k].urls}
        names = {business_key(sigs[k].business) for k in range(start, i + 1) if sigs[k].business}
        closed = sigs[i].closing
        j = i + 1
        while j < n:
            sj = sigs[j]
            if taken[j] or sj.post_break or sj.pre_break or sj.opener or sj.signoff:
                break
            if seen_url and _known_for_other_business(sj, domains | names):
                # This ad's URL has been read and the text now matches another
                # business's ad: the next ad starts here (several ads read in
                # one speaker turn). Before the URL it is still this ad's pitch.
                break
            if sentences[j].end - sentences[start].begin > MAX_AD_SECONDS:
                break
            same_domain = bool(sj.urls) and {domain_label(u) for u in sj.urls} <= domains
            if seen_url and not same_domain and (
                    sentences[j].speaker != sentences[end].speaker or
                    sentences[j].paragraph != sentences[end].paragraph):
                # Once the URL has been read, a new speaker turn is a new ad
                # (or the show coming back), even if it matches a known ad.
                break
            if closed:
                # After "That's x.com", only short legal lines ("Terms apply.") and
                # text known to end this ad elsewhere belong.
                tail_known = sj.known >= 0.6 and not _known_for_other_business(sj, domains | names)
                if (sj.strong or tail_known) and len(sentences[j].text) <= 160 and \
                        (not sj.urls or same_domain):
                    end = j
                    j += 1
                    continue
                break
            if sj.anchor or sj.cta:
                end = j
                if sj.anchor:
                    last_anchor = j
                seen_url = seen_url or bool(sj.urls)
                domains |= {domain_label(u) for u in sj.urls}
                closed = sj.closing
                j += 1
                continue
            if sj.known >= 0.5 or (sj.repeated >= 0.8 and last_anchor is not None and not seen_url):
                end = j
                j += 1
                continue
            if not seen_url:
                # Still in the pitch: allow plain sentences until a URL/offer appears.
                if sentences[j].end - sentences[start].begin > MAX_PITCH_WITHOUT_ANCHOR:
                    break
                end = j
                j += 1
                continue
            # After the URL: keep one tagline if an ad cue or break follows it.
            nxt = sigs[j + 1] if j + 1 < n else None
            if nxt is not None and not taken[j + 1] and (nxt.anchor or nxt.post_break or nxt.opener):
                end = j
                if nxt.anchor and not nxt.opener and not nxt.post_break:
                    j += 1
                    continue
            break

        # Trim a pitch that never reached a URL/offer back to its last cue.
        if last_anchor is None:
            if not sigs[start].opener:
                i += 1
                continue
            limit = start
            for k in range(start, end + 1):
                if sentences[k].end - sentences[start].begin <= 45:
                    limit = k
            end = limit
        elif last_anchor < end and not seen_url:
            end = last_anchor

        if weak and not _confirms_weak_seed(i, start, end, sentences, sigs, content_speakers):
            i += 1
            continue

        block = _make_block(start, end, sentences, sigs, show_title)
        blocks.append(block)
        for k in range(start, end + 1):
            taken[k] = True
        i = end + 1

    blocks.extend(_fill_ad_breaks(sentences, sigs, taken, blocks, para_bounds, show_title))
    blocks.sort(key=lambda b: b.start)
    return _merge_adjacent(blocks, sentences, sigs, show_title)


def _merge_adjacent(blocks, sentences, sigs, show_title):
    """Join back-to-back blocks for the same business (one ad split in two)."""
    merged = []
    for b in blocks:
        prev = merged[-1] if merged else None
        tail = (prev is not None and prev.kind == "sponsor" and b.kind == "sponsor" and
                b.end_time - b.begin <= 12 and not sigs[b.start].opener and
                sentences[b.start].paragraph == sentences[prev.end].paragraph and
                all(domain_label(u) in {domain_label(x) for x in prev.urls} for u in b.urls))
        if prev and prev.end + 1 == b.start and b.begin - prev.end_time <= 5 and \
                (tail or (prev.kind == b.kind and _same_business(prev, b))):
            merged[-1] = _make_block(prev.start, b.end, sentences, sigs, show_title, kind=prev.kind)
            merged[-1].business = prev.business or b.business
        else:
            merged.append(b)
    return merged


def _same_business(a, b):
    ka, kb = business_key(a.business), business_key(b.business)
    if ka and kb and (ka == kb or ka in kb or kb in ka):
        return True
    da = {domain_label(u) for u in a.urls}
    db = {domain_label(u) for u in b.urls}
    return bool(da & db)


def _confirms_weak_seed(i, start, end, sentences, sigs, content_speakers):
    """Keep a block started by a bare "at X.com" only with more evidence: another
    cue sentence in the block, an announcer reading it, or text seen in other
    episodes."""
    if sentences[i].speaker not in content_speakers:
        return True
    others = [k for k in range(start, end + 1) if k != i]
    return any(sigs[k].urls or sigs[k].strong or sigs[k].cta or sigs[k].known >= 0.5 or
               sigs[k].repeated >= 0.6 for k in others)


def _same_key(key, keys):
    """Loose match between business keys / domain labels, which vary with
    transcription ("beehive" vs "beehiiv", "joinbuilt" vs "joinbilt")."""
    from difflib import SequenceMatcher
    return any(k and (k in key or key in k or SequenceMatcher(None, k, key).ratio() >= 0.75)
               for k in keys)


def _known_for_other_business(sig, block_keys):
    """True when the sentence is known text of an ad for a different business
    than the one at the seed (block_keys: its domains and known-ad key)."""
    if sig.known < 0.6 or not sig.known_key or not block_keys:
        return False
    return not _same_key(sig.known_key, block_keys)


def _pitch_start(i, sentences, sigs, taken, para_bounds):
    """Where the pitch for the ad cue at sentence i begins.

    Walk back from i to the nearest boundary within MAX_PITCH_LOOKBACK seconds:
    an opener, a break line ("let's hear from our sponsors"), the end of the
    previous ad, or the start of the speaker turn. With no boundary in reach
    (an ad read in the middle of a long monologue), fall back to the earliest
    nearby sentence that names the brand.
    """
    seed = sentences[i]
    para_start = para_bounds[seed.paragraph][0]
    k = i - 1
    seed_keys = {domain_label(u) for u in sigs[i].urls}
    if sigs[i].business:
        seed_keys.add(business_key(sigs[i].business))
    while k >= 0 and seed.begin - sentences[k].begin <= MAX_PITCH_LOOKBACK:
        if sigs[k].opener:
            return k
        if _known_for_other_business(sigs[k], seed_keys):
            return k + 1
        if taken[k] or sigs[k].pre_break or sigs[k].post_break or sigs[k].signoff:
            return k + 1
        if k < para_start:
            return k + 1
        k -= 1
    if k < 0:
        return 0
    brand_words = set()
    for k in range(max(0, i - 3), i + 1):
        for u in sigs[k].urls:
            brand_words.add(domain_label(u))
    brand_words = {w for w in brand_words if len(w) >= 4}
    start = i
    for k in range(i - 1, -1, -1):
        if seed.begin - sentences[k].begin > MAX_PITCH_LOOKBACK or taken[k] or sigs[k].signoff:
            break
        squashed = "".join(tokens(sentences[k].text))
        if any(w in squashed for w in brand_words):
            start = k
    return start


def _paragraph_bounds(sentences):
    """paragraph index -> (first sentence index, last sentence index)."""
    bounds = {}
    for s in sentences:
        first, _ = bounds.get(s.paragraph, (s.index, s.index))
        bounds[s.paragraph] = (first, s.index)
    return bounds


def _fill_ad_breaks(sentences, sigs, taken, blocks, para_bounds, show_title):
    """Mark short speaker turns sandwiched inside an ad break as ads.

    Brand spots often carry no URL or offer ("AWS AI is how."), but they sit
    between other ads. A run of short, unclaimed turns by announcers (speakers
    who never hold a long turn in the episode) counts as ads when an ad block or
    a "we'll be right back" line is directly before it, or an ad block directly
    after it.
    """
    by_start = {b.start: b for b in blocks}
    by_end = {b.end: b for b in blocks}
    order = sorted(para_bounds.items())
    new_blocks = []
    content_speakers = _content_speakers(sentences, para_bounds)

    def free_short(ps, pe):
        dur = sentences[pe].end - sentences[ps].begin
        text = " ".join(sentences[k].text for k in range(ps, pe + 1))
        return (MIN_SPOT_SECONDS <= dur <= MAX_AD_PARAGRAPH_SECONDS and
                sentences[ps].speaker not in content_speakers and
                not _mentions_own_show(text, show_title) and
                not any(sigs[k].promo for k in range(ps, pe + 1)) and
                not any(taken[k] or sigs[k].pre_break or sigs[k].post_break or sigs[k].opener
                        for k in range(ps, pe + 1)))

    def spot_like(ps, pe):
        rng = range(ps, pe + 1)
        repeated = sum(sigs[k].repeated for k in rng) / len(rng)
        return repeated >= 0.5 or any(sigs[k].cta or sigs[k].strong or sigs[k].known >= 0.5 for k in rng)

    idx = 0
    while idx < len(order):
        _, (ps, pe) = order[idx]
        if not free_short(ps, pe):
            idx += 1
            continue
        run = [idx]
        while run[-1] + 1 < len(order) and free_short(*order[run[-1] + 1][1]):
            run.append(run[-1] + 1)
        run_start = order[run[0]][1][0]
        run_end = order[run[-1]][1][1]
        left = run_start - 1
        right = run_end + 1
        left_block = by_end.get(left)
        left_ok = left >= 0 and (left_block is not None or sigs[left].pre_break)
        if right >= len(sentences):
            right_ok = left_block is not None and left_block.kind == "sponsor"
        else:
            right_ok = by_start.get(right) is not None or sigs[right].post_break
        right_block = by_start.get(right)
        chosen = []
        if left_ok and right_ok:
            # Sandwiched inside the ad break.
            chosen = run
        else:
            # Only one side touches the ad break. Take turns from that side while
            # they look like spots (repeated in other episodes, or with an ad
            # cue), so news clips and guest soundbites next to an ad stay.
            if left_ok:
                for r in run:
                    if not spot_like(*order[r][1]):
                        break
                    chosen.append(r)
            elif right_block is not None:
                for r in reversed(run):
                    if not spot_like(*order[r][1]):
                        break
                    chosen.insert(0, r)
        if chosen and sentences[order[chosen[-1]][1][1]].end - \
                sentences[order[chosen[0]][1][0]].begin <= MAX_AD_SECONDS:
            for r in chosen:
                ps2, pe2 = order[r][1]
                new_blocks.append(_make_block(ps2, pe2, sentences, sigs, show_title))
                for k in range(ps2, pe2 + 1):
                    taken[k] = True
        idx = run[-1] + 1
    return new_blocks


def _content_speakers(sentences, para_bounds):
    """Speakers who hold a long turn or a real share of the episode: hosts and guests."""
    if not sentences:
        return set()
    total = max(sentences[-1].end - sentences[0].begin, 1.0)
    talk, longest = {}, {}
    for ps, pe in para_bounds.values():
        spk = sentences[ps].speaker
        dur = sentences[pe].end - sentences[ps].begin
        talk[spk] = talk.get(spk, 0.0) + dur
        longest[spk] = max(longest.get(spk, 0.0), dur)
    return {spk for spk in talk
            if longest[spk] > MAX_AD_PARAGRAPH_SECONDS or
            (talk[spk] >= MAX_AD_PARAGRAPH_SECONDS and talk[spk] / total >= 0.08)}


_COMMON_WORDS = set("""
i you we they he she it the a an and or but so if then what when where why how who which
this that these those our your my their his her its is are was were be been being do does
did don't can can't will won't just not no yes all any every some more most less stop start
get got make made go going one two three new now today here there with without for from to
of in on at by up out about into over after before thanks thank hi hey hello okay ok well
let's let us me them because also only even still really very much many first last next
ai whatever whether while like that's it's you're we're there's here's i'm i've i'd
find listen check visit head try use learn join follow subscribe see shop explore discover
download sign tune catch watch hear meet say tell
""".split())


def guess_brand(text):
    """Best guess at the advertised brand in a spot with no URL or opener:
    the most frequent capitalized word that isn't a common English word."""
    counts = {}
    codes = {c.lower() for c in all_codes(text)}
    for m in re.finditer(r"\b([A-Z][A-Za-z0-9&']+(?: [A-Z][A-Za-z0-9&']+)?)", text):
        word = m.group(1)
        first = word.split()[0].lower().strip("'")
        if first in _COMMON_WORDS or first in codes or re.fullmatch(r"[a-z]+\d+", first) or len(first) < 3:
            continue
        counts[word] = counts.get(word, 0) + 1
    if not counts:
        return None
    return max(counts.items(), key=lambda kv: (kv[1], len(kv[0])))[0]


OWN_SHOW_RE = re.compile(r"\b(?:find|follow|subscribe to|rate|review|join|support) us\b|"
                         r"\b(?:our|this) (?:show|podcast|channel)\b", re.I)


def _promo_block(i, sentences, sigs, taken, show_title):
    """A cross-promotion for another podcast, ending at its "wherever you get
    your podcasts" cue. Reaches back to the start of the speaker turn when that
    turn is short, otherwise a few sentences."""
    if _mentions_own_show(sentences[i].text, show_title) or OWN_SHOW_RE.search(sentences[i].text):
        return None
    start = i
    k = i - 1
    while k >= 0 and not taken[k] and not sigs[k].post_break and not sigs[k].pre_break:
        if sentences[i].begin - sentences[k].begin > MAX_PROMO_LOOKBACK:
            break
        if sentences[k].paragraph != sentences[i].paragraph:
            break
        start = k
        k -= 1
    # A promo is usually its own speaker turn. If the turn began long before
    # the cue, this is a host mentioning another show; keep only two sentences.
    para_start = next((x for x in range(i, -1, -1)
                       if x == 0 or sentences[x - 1].paragraph != sentences[i].paragraph), i)
    if para_start < start:
        start = max(start, i - 2)
    if any(_mentions_own_show(sentences[k].text, show_title) for k in range(start, i + 1)):
        return None
    end = i
    j = i + 1
    while j < len(sentences) and not taken[j] and sigs[j].promo and j - i < 3:
        end = j
        j += 1
    return _make_block(start, end, sentences, sigs, show_title, kind="promo")


def _make_block(start, end, sentences, sigs, show_title, kind=None):
    span = sentences[start:end + 1]
    urls = []
    for k in range(start, end + 1):
        for u in sigs[k].urls:
            if u not in urls:
                urls.append(u)
    # Prefer URLs with a path (framer.com/pivot) over bare domains.
    urls.sort(key=lambda u: ("/" not in u))
    business = next((sigs[k].business for k in range(start, end + 1) if sigs[k].business), None)
    text = " ".join(s.text for s in span)
    if not business and urls:
        business = domain_label(urls[0]).capitalize()
    if not business and kind != "promo":
        business = guess_brand(text)
    if kind is None:
        if urls and all(is_own_domain(u, show_title) for u in urls):
            kind = "self"
        elif not urls and not any(sigs[k].strong for k in range(start, end + 1)) and \
                any(sigs[k].promo for k in range(start, end + 1)):
            kind = "promo"
        else:
            kind = "sponsor"
    code = find_code(text) if kind != "promo" else None
    offer = find_offer(span) if kind != "promo" else None
    return AdBlock(
        start=start, end=end, begin=span[0].begin, end_time=span[-1].end,
        kind=kind, business=business, urls=urls if kind != "promo" else [],
        code=code, offer=offer, text=text,
    )


def same_creative(text_a, text_b, threshold=0.5):
    """True when two ad texts are the same creative, allowing small rewordings."""
    return jaccard(shingles(text_a), shingles(text_b)) >= threshold

