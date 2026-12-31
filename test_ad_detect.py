import os
import sqlite3
import tempfile
import unittest

import ads_db
from ad_detect import KnownAds, RepetitionIndex, detect_ads, same_creative
from extractTranscript import extract_transcript_without_ads
from ttml_sentences import parse_sentences

SHOW = "Example Show"


def make_ttml(paragraphs):
    """TTML from [(speaker, [sentence, ...]), ...]; each sentence lasts 4 seconds.
    A sentence may be (text, href) to mark a linked URL word."""
    t = 0.0
    ps = []
    for speaker, sentences in paragraphs:
        spans = []
        p_begin = t
        for sentence in sentences:
            text, href = (sentence, None) if isinstance(sentence, str) else sentence
            words = text.split()
            step = 4.0 / len(words)
            word_spans = []
            for i, w in enumerate(words):
                attr = f' href="{href}"' if href and href.split("/")[0] in w.lower() else ""
                word_spans.append(f'<span begin="{t + i * step:.3f}" end="{t + (i + 1) * step:.3f}" '
                                  f'podcasts:unit="word"{attr}>{w}</span>')
            spans.append(f'<span begin="{t:.3f}" end="{t + 4:.3f}" podcasts:unit="sentence">{"".join(word_spans)}</span>')
            t += 4.0
        ps.append(f'<p begin="{p_begin:.3f}" end="{t:.3f}" ttm:agent="{speaker}">{"".join(spans)}</p>')
    return ('<tt xmlns="http://www.w3.org/ns/ttml" xmlns:podcasts="http://podcasts.apple.com/transcript-ttml-internal" '
            'xmlns:ttm="http://www.w3.org/ns/ttml#metadata"><body><div>' + "".join(ps) + '</div></body></tt>')


def host(*sentences):
    return ("SPEAKER_1", list(sentences))


# Enough host talk that SPEAKER_1 counts as a host, not an announcer.
TALK = [f"This is part {i} of a long conversation about markets and history." for i in range(40)]

UNCHAINED_AD = [
    "This episode is brought to you by Unchained.",
    "Unchained helps you hold your own bitcoin keys with a dedicated account manager.",
    ("Learn more at unchained.com/preston.", "unchained.com/preston"),
    "Use code Preston10 at checkout to get 10% off your first year.",
    "Bitcoin isn't just for life, it's for generations.",
]


class TestDetectAds(unittest.TestCase):
    def detect(self, paragraphs, **kwargs):
        sentences = parse_sentences(make_ttml(paragraphs))
        return sentences, detect_ads(sentences, SHOW, **kwargs)

    def test_opener_url_code_block(self):
        sentences, blocks = self.detect([
            host(*TALK[:20]),
            host("Let's take a quick break.", *UNCHAINED_AD, "All right, back to the show."),
            host(*TALK[20:]),
        ])
        self.assertEqual(len(blocks), 1)
        ad = blocks[0]
        self.assertEqual(ad.kind, "sponsor")
        self.assertEqual(ad.business, "Unchained")
        self.assertEqual(ad.urls, ["unchained.com/preston"])
        self.assertEqual(ad.code, "Preston10")
        self.assertIn("10% off", ad.offer)
        # The block is exactly the ad: not the break line, and it ends before
        # "back to the show" (the tagline before it is kept in the ad).
        texts = [s.text for s in sentences[ad.start:ad.end + 1]]
        self.assertEqual(texts[0], UNCHAINED_AD[0])
        self.assertEqual(texts[-1], UNCHAINED_AD[-1])
        self.assertEqual(sentences[ad.end + 1].text, "All right, back to the show.")

    def test_url_only_pitch_in_its_own_turn(self):
        _, blocks = self.detect([
            host(*TALK[:20]),
            ("SPEAKER_4", [
                "Clothes shopping really isn't my thing, but I still want to look sharp.",
                "That's why I use Stitch Fix, the personal styling service.",
                "Free shipping, free returns, no subscription required.",
                ("Get started today at stitchfix.com.", "stitchfix.com"),
            ]),
            host(*TALK[20:]),
        ])
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].business, "Stitchfix")
        self.assertTrue(blocks[0].text.startswith("Clothes shopping"))

    def test_brand_spot_between_ads_is_filled(self):
        _, blocks = self.detect([
            host(*TALK[:20]),
            host("We'll be right back."),
            ("SPEAKER_5", ["What will you Canva today?", "What will you design, brand, animate today?",
                           "Whatever you want to make, it's possible.", "So, what will you Canva today?"]),
            ("SPEAKER_4", ["Support for the show comes from Odoo.",
                           ("Try it for free today at odoo.com/show.", "odoo.com/show")]),
            host(*TALK[20:]),
        ])
        self.assertEqual([b.business for b in blocks], ["Canva", "Odoo"])

    def test_show_boilerplate_is_not_an_ad(self):
        outro = ["Be sure to subscribe and rate us.",
                 "Please find us on YouTube and wherever you get your podcasts.",
                 "Thank you for joining us for another episode of Example Show."]
        repetition = RepetitionIndex()
        episodes = []
        for n in range(3):
            sentences = parse_sentences(make_ttml([host(*TALK), host(*outro)]))
            repetition.add_episode(n, sentences)
            episodes.append(sentences)
        blocks = detect_ads(episodes[0], SHOW, ep_key=0, repetition=repetition)
        self.assertEqual(blocks, [])

    def test_mid_sentence_sponsored_by_is_not_an_opener(self):
        _, blocks = self.detect([host(*TALK[:10],
                                      "That was an Albanian troll farm sponsored by the government.",
                                      *TALK[10:])])
        self.assertEqual(blocks, [])

    def test_cross_promo_is_promo_without_coupon(self):
        _, blocks = self.detect([
            host(*TALK[:20]),
            ("SPEAKER_6", ["Megan Rapinoe here.",
                           "This week on Why Are You Like This, I'm talking with a special guest.",
                           "Listen now wherever you get your podcasts."]),
            host(*TALK[20:]),
        ])
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].kind, "promo")
        self.assertIsNone(blocks[0].code)
        self.assertEqual(blocks[0].urls, [])

    def test_known_ad_is_caught_without_its_cues(self):
        # The same pitch read without opener or URL in another episode.
        known = KnownAds()
        known.add("Unchained", " ".join(t if isinstance(t, str) else t[0] for t in UNCHAINED_AD))
        _, blocks = self.detect([
            host(*TALK[:20]),
            ("SPEAKER_4", ["Unchained helps you hold your own bitcoin keys with a dedicated account manager.",
                           "Bitcoin isn't just for life, it's for generations."]),
            host(*TALK[20:]),
        ], known=known)
        self.assertEqual(len(blocks), 1)

    def test_talk_about_code_is_not_a_promo_code(self):
        _, blocks = self.detect([host(
            *TALK[:20],
            "I started talking about everyone being able to code and create software back in 2010.",
            "Then I was a founding engineer at Code Academy, where we taught people to code for free.",
            *TALK[20:])])
        self.assertEqual(blocks, [])

    def test_promo_code_phrasings(self):
        from ad_detect import find_code
        self.assertEqual(find_code("Go to hero.co now for 10% off your order with Code IHART."), "IHART")
        self.assertEqual(find_code("Save $10 when you use promo code HACK."), "HACK")
        self.assertEqual(find_code("Enter code david20 at checkout."), "david20")
        self.assertEqual(find_code("Use code PIVOT at checkout."), "PIVOT")
        self.assertIsNone(find_code("I was a founding engineer at Code Academy."))
        self.assertIsNone(find_code("Reading code Monday through Friday."))

    def test_new_speaker_after_url_starts_a_new_ad_even_if_known(self):
        visible = ["Visible puts the ultimate wireless hack in the palm of your hand.",
                   "Unlimited 5G wireless data and hotspot designed to keep you connected, no contract.",
                   "Save $10 on your first month when you use promo code HACK.",
                   ("Make the switch at visible.com.", "visible.com")]
        known = KnownAds()
        known.add("Visible", " ".join(t if isinstance(t, str) else t[0] for t in visible))
        _, blocks = self.detect([
            host(*TALK[:20]),
            ("SPEAKER_4", ["Thank you.", "And we'll see you in Hard Questions.", "Thanks for watching.",
                           ("Visit claude.ai/spotify, and keep thinking.", "claude.ai/spotify"),
                           "That's Claude dot AI slash Spotify."]),
            ("SPEAKER_9", visible),
            host(*TALK[20:]),
        ], known=known)
        self.assertEqual([(b.business, b.code) for b in blocks], [("Claude", None), ("Visible", "HACK")])
        self.assertEqual(blocks[0].urls, ["claude.ai/spotify"])
        # The sign-off before the Claude ad stays out of it.
        self.assertTrue(blocks[0].text.startswith("Visit claude.ai"))

    def test_restatement_ends_an_ad_read_in_one_turn(self):
        # Two host-read ads back to back in the same speaker turn.
        _, blocks = self.detect([
            host(*TALK[:20]),
            host("Let's take a quick break and hear from today's sponsors.",
                 "Seeing a real finish line on your debt changed my mindset.",
                 ("Use code WSB at monarch.com to get your first year half off.", "monarch.com"),
                 ("That's 50% off your first year at monarch.com with code WSB.", "monarch.com"),
                 "Terms apply.",
                 "Interested in futures trading and looking for a place to get started?",
                 "Plus500 Futures lets you explore some of the world's most active markets.",
                 ("Get started at us.plus500.com today.", "us.plus500.com"),
                 "All right, back to the show."),
            host(*TALK[20:]),
        ])
        self.assertEqual([b.business for b in blocks], ["Monarch", "Plus500"])
        self.assertTrue(blocks[0].text.endswith("Terms apply."))
        self.assertTrue(blocks[1].text.startswith("Interested in futures trading"))

    def test_known_ads_read_back_to_back_stay_separate(self):
        # Every sentence is known from other episodes; the ads must still split
        # where each one's URL has been read, and an opener with a short pitch
        # must not be cut off.
        monarch = ["Seeing a real finish line on your debt changed my mindset about money.",
                   ("Use code WSB at monarch.com to get your first year half off today.", "monarch.com")]
        plus500 = ["Interested in futures trading and looking for a place to get started today?",
                   "Plus500 Futures lets you explore some of the world's most active markets.",
                   ("Get started at us.plus500.com with a minimum deposit of ten dollars.", "us.plus500.com")]
        beehiiv = ["Support for this show comes from Beehiiv.",
                   "Beehive gives you both a place to publish and tools to find your next readers.",
                   ("Start building your newsletter at beehiiv.com/pivot today for free.", "beehiiv.com/pivot")]
        known = KnownAds()
        for name, ad in (("Monarch", monarch), ("Plus500", plus500), ("beehive", beehiiv[1:])):
            known.add(name, " ".join(t if isinstance(t, str) else t[0] for t in ad))
        _, blocks = self.detect([
            host(*TALK[:20]),
            host("Let's take a quick break and hear from today's sponsors.", *monarch, *plus500,
                 "All right, back to the show."),
            host(*TALK[20:30]),
            ("SPEAKER_4", beehiiv),
            host(*TALK[30:]),
        ], known=known)
        self.assertEqual([b.business for b in blocks], ["Monarch", "Plus500", "Beehiiv"])
        self.assertEqual(blocks[2].urls, ["beehiiv.com/pivot"])

    def test_reworded_ads_are_the_same_creative(self):
        a = ("Get started building for free today at framer.com/pivot for 30% off a Framer Pro "
             "annual plan. That's framer.com/pivot. Rules and restrictions apply.")
        b = ("Get started building for free today at framer.com/pivot for 30 percent off a Framer Pro "
             "annual plan. That's framer.com/pivot. Rules and restrictions may apply.")
        self.assertTrue(same_creative(a, b))
        self.assertFalse(same_creative(a, "Support for the show comes from Odoo. Try it free at odoo.com."))


class TestAdFreeTranscript(unittest.TestCase):
    TTML = make_ttml([
        host("Welcome to the show.", "Today we talk about rates."),
        host("Let's take a quick break.", *UNCHAINED_AD, "All right, back to the show."),
        host("Rates went up again."),
    ])

    def ranges(self):
        blocks = detect_ads(parse_sentences(self.TTML), SHOW)
        return [(b.begin, b.end_time, b.business, b.kind) for b in blocks]

    def test_ads_removed_and_content_kept(self):
        text = extract_transcript_without_ads(self.TTML, self.ranges())
        self.assertNotIn("Unchained", text)
        self.assertNotIn("Preston10", text)
        self.assertIn("Today we talk about rates.", text)
        self.assertIn("All right, back to the show.", text)
        self.assertIn("Rates went up again.", text)

    def test_mark_ads(self):
        text = extract_transcript_without_ads(self.TTML, self.ranges(), mark_ads=True)
        self.assertIn("[Ad: Unchained]", text)

    def test_no_ranges_matches_plain_text(self):
        text = extract_transcript_without_ads(self.TTML, [])
        self.assertIn("Use code Preston10", text)


class TestAdsDb(unittest.TestCase):
    def test_round_trip_and_rescan(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = ads_db.connect(os.path.join(tmp, "ads.sqlite"))
            sentences = parse_sentences(make_ttml([
                host(*TALK[:20]),
                host("Let's take a quick break.", *UNCHAINED_AD, "All right, back to the show."),
                host(*TALK[20:]),
            ]))
            blocks = detect_ads(sentences, SHOW)
            meta = {"episode_id": 1, "store_collection_id": 9, "podcast_title": SHOW,
                    "episode_title": "Ep 1", "pub_date_str": "2026-11-01"}
            for _ in range(2):  # the second save is a re-scan of the same file
                matcher = ads_db.CreativeMatcher(db)
                ads_db.save_episode(db, matcher, "/x/ep1.ttml", 1.0, meta, 600.0, blocks)
                ads_db.prune_unused_ads(db)
            db.commit()

            self.assertEqual(db.execute("SELECT COUNT(*) FROM occurrences").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM ads").fetchone()[0], 1)
            coupons = ads_db.query_coupons(db, business="unchained")
            self.assertEqual(len(coupons), 1)
            business, code, url, offer, shows, first_seen, last_seen, times = coupons[0]
            self.assertEqual((business, code, url, shows, times),
                             ("Unchained", "Preston10", "unchained.com/preston", SHOW, 1))
            self.assertIn("10% off", offer)

            ranges = ads_db.ad_ranges_for_episode(db, "/x/ep1.ttml")
            self.assertEqual(len(ranges), 1)
            self.assertIsNone(ads_db.ad_ranges_for_episode(db, "/x/other.ttml"))
            db.close()

    def test_same_episode_in_two_files_counts_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = ads_db.connect(os.path.join(tmp, "ads.sqlite"))
            sentences = parse_sentences(make_ttml([
                host(*TALK[:20]),
                host("Let's take a quick break.", *UNCHAINED_AD, "All right, back to the show."),
                host(*TALK[20:]),
            ]))
            blocks = detect_ads(sentences, SHOW)
            matcher = ads_db.CreativeMatcher(db)
            # Episode 1 from the cache and a download, episode 2, and two files
            # whose episode is unknown (those must not be merged).
            for path, episode_id in (("/cache/1.ttml", 1), ("/ttmls/1.ttml", 1), ("/ttmls/2.ttml", 2),
                                     ("/ttmls/a.ttml", None), ("/ttmls/b.ttml", None)):
                meta = {"episode_id": episode_id, "podcast_title": SHOW, "pub_date_str": "2026-11-01"}
                ads_db.save_episode(db, matcher, path, 1.0, meta, 600.0, blocks)

            self.assertEqual(ads_db.query_coupons(db)[0][-1], 4)
            # Each file keeps its own ad times for --no-ads.
            for path in ("/cache/1.ttml", "/ttmls/1.ttml"):
                self.assertEqual(len(ads_db.ad_ranges_for_episode(db, path)), 1)
            db.close()


if __name__ == "__main__":
    unittest.main()
