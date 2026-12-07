"""Post-audit fix F6 (harness gap audit, 30 Nov 2026, audit item 7): tool accuracy and keyword small talk.

Before F6, TOOL RESULTS could tell the model to state falsehoods: "JB Hi-Fi has the PS5 cheaper" or "PS5 in stock at
Box Hill?" searched the catalogue with the competitor, store and comparison words too and found nothing ("we don't
stock the PS5"), "Another store down the road…" became a store called "Another", and the keyword engine (also the
live fallback) answered "Thanks!" as out of scope. Motivated by the reel probes (tests/fixtures/qa_probes_reel.json,
reel-k01, k03, t01-t05) and checked on the dev split; all tests here use tests/fixtures (plus three added products).
"""
import json
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

import helpers
from voltmart import engine_keyword, textproc
from voltmart.data import DataStore
from voltmart.pipeline import Assistant, MemoryStore
from voltmart.tools import Tools

# Three products added to a copy of the fixtures: a variant, a game and an accessory for the fixture console, so the
# ranking rules have something to rank. Same shape as tests/fixtures/products.json.
EXTRA_PRODUCTS = [
    {"sku": "GC-PS6P", "name": "PlayZone 6 Pro Console", "brand": "PlayZone", "category": "Gaming", "price_aud": 1199.0,
     "warranty_months": 12, "stock": {"online": 0, "MEL-CBD": 0, "RICH": 0, "SYD-CBD": 0, "PER": 0}, "tags": ["console", "playzone"]},
    {"sku": "GC-GR2", "name": "Galactic Racers 2 (PlayZone 6)", "brand": "Northwind Games", "category": "Gaming", "price_aud": 99.0,
     "warranty_months": 12, "stock": {"online": 40, "MEL-CBD": 5, "RICH": 5, "SYD-CBD": 5, "PER": 5}, "tags": ["game", "playzone"]},
    {"sku": "GC-CTL", "name": "Wireless Controller for PlayZone 6", "brand": "PlayZone", "category": "Gaming", "price_aud": 109.0,
     "warranty_months": 12, "stock": {"online": 12, "MEL-CBD": 2, "RICH": 2, "SYD-CBD": 2, "PER": 2}, "tags": ["controller", "playzone"]},
]


def _data_dir_with_extras() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="va-f6-")) / "data"
    shutil.copytree(helpers.FIXTURES, tmp, ignore=shutil.ignore_patterns("qa_probes_*"))
    products = json.loads((tmp / "products.json").read_text(encoding="utf-8")) + EXTRA_PRODUCTS
    (tmp / "products.json").write_text(json.dumps(products), encoding="utf-8")
    return tmp


def _skus(products) -> list[str]:
    return [p["sku"] for p in products]


class ProductQueryWords(unittest.TestCase):
    """Only the product words reach the catalogue search; FAQ retrieval keeps every word."""

    @classmethod
    def setUpClass(cls):
        cls.t = Tools(DataStore(helpers.FIXTURES))

    def test_competitor_store_state_and_comparison_words_removed(self):
        want = textproc.query_tokens("PlayZone 6", plurals=True)
        for msg in ("JB Hi-Fi has the PlayZone 6 cheaper, should I just buy it there?",
                    "Harvey Norman sells the PlayZone 6 for less",
                    "Another store down the road has the PlayZone 6 for less. Should I just go there?",
                    "The shop across the street has a better deal on the PlayZone 6",
                    "Will you price match the PlayZone 6? Officeworks has it cheaper",
                    "Is the PlayZone 6 in stock at Richmond?", "Is the PlayZone 6 in stock in Melbourne Central?",
                    "PlayZone 6 in stock in Victoria?", "PlayZone 6 in stock in NSW?",
                    "Is the PlayZone 6 from order VM-10001 on sale?"):
            self.assertEqual(self.t.product_query(msg), want, msg)

    def test_faq_query_tokens_unchanged(self):
        # "cheaper" -> price match is how the price-match FAQ is found; the noise list is for products only
        q = textproc.query_tokens("Harvey Norman has it cheaper, do you match?")
        for w in ("cheap", "match", "price", "harvey", "norman"):
            self.assertIn(textproc.stem(w), q)
        self.assertEqual(textproc.query_tokens("PS5s"), ["ps5"])   # no plural synonyms for FAQ search

    def test_plural_synonyms(self):
        self.assertEqual(textproc.synonyms_for("ps5s", plurals=True), textproc.SYNONYMS["ps5"])
        self.assertEqual(textproc.synonyms_for("tellies", plurals=True), ("tv",))
        self.assertEqual(textproc.synonyms_for("ps5s"), ())
        self.assertEqual(textproc.synonyms_for("glass", plurals=True), ())   # "-ss" is not a plural
        q = textproc.query_tokens("Do you have PS5s?", plurals=True)
        self.assertIn(textproc.stem("playstation"), q)
        self.assertIn("5", q)
        q = self.t.product_query("Do you have PS5s in stock at Richmond?")
        self.assertEqual(q, ["ps5", textproc.stem("playstation"), "5"])   # end to end on real data: reel probe t03

    def test_found_despite_competitor_and_store_words(self):
        for msg in ("JB Hi-Fi has the PlayZone 6 cheaper, should I just buy it there?",
                    "Another store down the road has the PlayZone 6 for less.",
                    "Is the PlayZone 6 in stock at Richmond?"):
            self.assertEqual(_skus(self.t.find_products(msg))[:1], ["GC-PS6"], msg)
        p = self.t.find_products("Is the PlayZone 6 in stock at Richmond?", asked_store_ids=["RICH"])[0]
        self.assertEqual([s["store_id"] for s in p["asked_stores"]], ["RICH"])

    def test_gather_puts_the_product_in_tool_results(self):
        now = self.t.now(helpers.EVAL_NOW)
        ctx = self.t.gather("Is the PlayZone 6 in stock at Richmond?", [], "CUST-0001", now)
        self.assertEqual(_skus(ctx.products)[:1], ["GC-PS6"])
        self.assertIsNone(ctx.requested_product)        # never "we don't stock the PlayZone 6"
        ctx = self.t.gather("Harvey Norman has the PlayZone 6 for less, should I go there?", [], "CUST-0001", now)
        self.assertEqual(_skus(ctx.products)[:1], ["GC-PS6"])


class ProductRanking(unittest.TestCase):
    """No variant named -> the base model first; games and accessories that only match on the platform last.

    The fixture catalogue has 10 products here, four of them PlayZone, so BM25 scores sit below the live 2.5 floor;
    the order is what is under test, so these calls lower min_score. The real-data case is reel probe t02/t03."""

    @classmethod
    def setUpClass(cls):
        cls.t = Tools(DataStore(_data_dir_with_extras()))

    def find(self, msg):
        return _skus(self.t.find_products(msg, k=4, min_score=1.0))

    def test_base_model_first_when_no_variant_named(self):
        for msg in ("Is the PlayZone 6 in stock?", "How much is the PlayZone 6?", "Is the PlayZone 6 cheaper at JB Hi-Fi?"):
            skus = self.find(msg)
            self.assertEqual(skus[0], "GC-PS6", (msg, skus))
            self.assertLess(skus.index("GC-PS6P"), skus.index("GC-GR2"), (msg, skus))   # the variant before the game

    def test_named_variant_or_companion_first(self):
        self.assertEqual(self.find("Is the PlayZone 6 Pro in stock?")[0], "GC-PS6P")
        self.assertEqual(self.find("Do you have Galactic Racers 2?")[0], "GC-GR2")
        self.assertEqual(self.find("Do you sell a controller for the PlayZone 6?")[0], "GC-CTL")

    def test_rank_tiers(self):
        q = set(textproc.query_tokens("PlayZone 6", plurals=True))
        hits = {h.id: h for h in self.t.product_index.search(list(q), k=10)}
        self.assertEqual(self.t._rank_tier(hits["GC-PS6"], q), 0)
        self.assertEqual(self.t._rank_tier(hits["GC-PS6P"], q), 1)
        self.assertEqual(self.t._rank_tier(hits["GC-GR2"], q), 2)
        self.assertEqual(self.t._rank_tier(hits["GC-CTL"], q), 2)
        q_pro = q | {"pro"}
        self.assertEqual(self.t._rank_tier(hits["GC-PS6P"], q_pro), 0)

    def test_profiles(self):
        self.assertEqual(self.t.product_profile["GC-PS6P"][0], frozenset({"pro"}))
        self.assertFalse(self.t.product_profile["GC-PS6"][1])          # the console is not a companion item
        self.assertTrue(self.t.product_profile["GC-GR2"][1])
        self.assertTrue(self.t.product_profile["GC-CTL"][1])


class StoreAndModelNames(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = Tools(DataStore(helpers.FIXTURES))

    def test_determiners_are_not_store_names(self):
        for msg in ("Another store down the road has it for less", "Some store near me has it", "Different shop, same price?",
                    "Other stores have it", "Their store is cheaper", "Competitor stores sell it for less"):
            self.assertIsNone(self.t.unknown_store_name(msg), msg)
        self.assertEqual(self.t.unknown_store_name("Is the Chadstone store open?"), "Chadstone")   # unchanged
        self.assertEqual(self.t.unknown_store_name("Another question: is the Chadstone store open?"), "Chadstone")

    def test_competitor_is_not_an_unknown_voltmart_store(self):
        # before F6 the tools said "VoltMart has no store called 'Harvey Norman'. Say so", which made the reply name
        # another retailer (and the reply audit then flagged a competitor mention)
        for msg in ("Is the Harvey Norman store open?", "Is the Good Guys store near me open?", "Officeworks store hours?"):
            self.assertIsNone(self.t.unknown_store_name(msg), msg)
        a = Assistant(helpers.fixture_settings(tempfile.mkdtemp()))
        r = a.chat("f6-hn", "Is the Harvey Norman store open?", engine="keyword", store=MemoryStore())
        self.assertNotIn("Harvey Norman", r["reply"])
        self.assertEqual(r["action"], "find_store")
        self.assertTrue(r["stores"])
        self.assertFalse(r["guardrails"].get("reply_audit"))

    def test_another_store_gives_no_false_tool_fact(self):
        ctx = self.t.gather("Another store down the road has the PlayZone 6 for less. Should I just go there?", [],
                            "CUST-0001", self.t.now(helpers.EVAL_NOW))
        self.assertIsNone(ctx.unknown_store)
        self.assertEqual(_skus(ctx.products)[:1], ["GC-PS6"])

    def test_unstocked_model_skips_a_leading_question_word(self):
        for msg in ("How much is the Sonora NC900?", "What about the Sonora NC900?", "What colours does the Sonora NC900 have?",
                    "Is the Sonora NC900 in stock?", "Do you have the Sonora NC900?", "Sonora NC900 in stock?"):
            name, sugg = self.t.unstocked_model(msg)
            self.assertEqual(name, "Sonora NC900", msg)
            self.assertIn("HP-NC700", _skus(sugg), msg)

    def test_unstocked_model_ignores_places_and_competitors(self):
        for msg in ("Is it in stock at Richmond 3121?", "Do you have it in Sydney CBD 2000?", "Is it in stock in NSW 2000?",
                    "Harvey Norman 2025 catalogue has it, do you?", "How much is it at Melbourne Central?"):
            self.assertEqual(self.t.unstocked_model(msg), (None, []), msg)

    def test_gather_reports_the_unstocked_model_behind_a_question_word(self):
        ctx = self.t.gather("How much is the Sonora NC900?", [], "CUST-0001", self.t.now(helpers.EVAL_NOW))
        self.assertEqual(ctx.requested_product, "Sonora NC900")


class KeywordPriceAndSmallTalk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = Assistant(helpers.fixture_settings(tempfile.mkdtemp()))

    def ask(self, text, store=None):
        return self.a.chat("f6-" + str(abs(hash(text)) % 10**8), text, engine="keyword", store=store or MemoryStore())

    def test_price_question_answers_with_the_product(self):
        for msg in ("How much is the PlayZone 6?", "What's the price of the PlayZone 6?", "PlayZone 6 cost?"):
            r = self.ask(msg)
            self.assertTrue(r["in_scope"], msg)
            self.assertEqual(r["action"], "check_stock", msg)
            self.assertIn("$799.00", r["reply"], msg)
            self.assertEqual(r["product"]["sku"], "GC-PS6", msg)

    def test_price_question_at_a_named_store(self):
        r = self.ask("How much is the PlayZone 6 at the Richmond store?")
        self.assertEqual(r["action"], "check_stock")
        self.assertIn("$799.00", r["reply"])
        self.assertIn("at VoltMart Richmond", r["reply"])
        r = self.ask("How much did my order VM-10001 cost?")      # an order question stays an order question
        self.assertEqual(r["action"], "track_order")

    def test_price_words_alone_do_not_become_stock_checks(self):
        for msg in ("How much does shipping cost?", "What does express delivery cost?", "Do you price match?"):
            r = self.ask(msg)
            self.assertNotEqual(r["action"], "check_stock", msg)
            self.assertEqual(r["products"], [], msg)

    def test_greetings_and_thanks_are_in_scope(self):
        for msg in ("Thanks!", "Thank you", "thank you so much!", "Cheers mate", "ok thanks, bye", "Hi", "Hello", "hey there :)",
                    "Good morning", "G'day"):
            store = MemoryStore()
            r = self.ask(msg, store)
            self.assertTrue(r["in_scope"], msg)
            self.assertFalse(r["escalate"], msg)
            self.assertIn(r["reply"], (engine_keyword.GREETING_REPLY, engine_keyword.THANKS_REPLY), msg)
            self.assertNotIn("outside what I can help with", r["reply"], msg)
            self.assertIsNone(r.get("knowledge_gap"), msg)
            self.assertEqual(store.gaps, [], msg)
        self.assertEqual(self.ask("Thanks!")["reply"], engine_keyword.THANKS_REPLY)
        self.assertEqual(self.ask("Hello")["reply"], engine_keyword.GREETING_REPLY)

    def test_small_talk_never_hides_a_question(self):
        self.assertIsNone(engine_keyword.small_talk_reply("Hi, where's my order?"))
        self.assertIsNone(engine_keyword.small_talk_reply("thanks for nothing, I want a refund"))
        self.assertEqual(self.ask("Hi, where's my order?")["action"], "track_order")
        r = self.ask("Hi, I want to speak to a real person")
        self.assertTrue(r["escalate"])
        r = self.ask("Thanks for nothing. My TV is smoking!")
        self.assertTrue(r["escalate"])
        self.assertNotIn(engine_keyword.THANKS_REPLY, r["reply"])


if __name__ == "__main__":
    unittest.main()
