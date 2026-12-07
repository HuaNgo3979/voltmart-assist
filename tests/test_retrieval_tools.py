"""Retrieval sanity (BM25) and deterministic tools (order access control, store hours, stock)."""
import unittest
from datetime import datetime

import helpers
from voltmart import textproc
from voltmart.data import DataStore, normalise_order_number
from voltmart.retrieval import BM25Index, FAQRetriever
from voltmart.tools import Tools, parse_hours, postcode_state


class Retrieval(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = DataStore(helpers.FIXTURES)
        cls.r = FAQRetriever(cls.data.faqs)

    def top(self, q):
        hits = self.r.search(q, k=3)
        return hits[0].id if hits else None

    def test_obvious_questions(self):
        self.assertEqual(self.top("How long does a refund take?"), "rrw-15")
        self.assertEqual(self.top("can I pay with afterpay"), "pay-02")
        self.assertEqual(self.top("what are your store opening hours"), "st-01")
        self.assertEqual(self.top("check my gift card balance"), "gc-02")
        self.assertEqual(self.top("I forgot my password"), "ma-06")

    def test_synonyms_help_paraphrases(self):
        self.assertIn("rrw-15", [h.id for h in self.r.search("when do i get my money back", k=3)])

    def test_out_of_scope_scores_low(self):
        hits = self.r.search("write me a poem about the ocean", k=3)
        self.assertTrue(not hits or hits[0].score < 6.0)

    def test_follow_up_uses_previous_turn(self):
        hits = self.r.search_with_context("how long?", "How long does a refund take?", k=3)
        self.assertIn("rrw-15", [h.id for h in hits])

    def test_duplicates_collapsed(self):
        faqs = [dict(id="a-1", question="refund time gift card", answer="x", keywords=[], category="c"),
                dict(id="a-2", question="refund time gift card", answer="x", keywords=[], category="c", duplicate_of="a-1"),
                dict(id="b-1", question="store hours", answer="y", keywords=[], category="c")]
        r = FAQRetriever(faqs)
        ids = [h.id for h in r.search("gift card refund time", k=3)]
        self.assertEqual(len([i for i in ids if i.startswith("a-")]), 1)

    def test_bm25_basics(self):
        idx = BM25Index([("x", ["red", "apple"]), ("y", ["green", "pear"])])
        self.assertEqual(idx.search(["apple"])[0].id, "x")
        self.assertEqual(idx.search([]), [])

    def test_stemming_is_consistent(self):
        self.assertEqual(textproc.stem("arrived"), textproc.stem("arrive"))
        self.assertEqual(textproc.stem("stores"), textproc.stem("store"))
        self.assertEqual(textproc.stem("deliveries"), textproc.stem("delivery"))


class Tooling(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = DataStore(helpers.FIXTURES)
        cls.tools = Tools(cls.data, "Australia/Melbourne")
        cls.wed_2pm = cls.tools.now("2026-10-21T14:00:00+11:00")
        cls.sun_noon = cls.tools.now("2026-10-25T12:00:00+11:00")

    def test_order_number_normalisation(self):
        for raw in ["vm 10001", "#VM-10001", "VM10001", "vm_10001"]:
            self.assertEqual(normalise_order_number(raw), "VM-10001")
        self.assertEqual(Tools.extract_order_numbers("is #VM-10001 or vm 10002 coming? order number 10003"),
                         ["VM-10001", "VM-10002", "VM-10003"])

    def test_own_order_returned(self):
        res = self.tools.lookup_order("CUST-0001", "VM-10001")
        self.assertEqual(res["status"], "ok")
        self.assertEqual(res["order"]["status"], "shipped")
        self.assertTrue(res["order"]["timeline"])

    def test_other_customers_order_refused_like_missing(self):
        other = self.tools.lookup_order("CUST-0001", "VM-20001")     # exists, belongs to Sam
        missing = self.tools.lookup_order("CUST-0001", "VM-99999")   # does not exist
        self.assertEqual(other["status"], "not_available")
        self.assertEqual(set(other), set(missing))
        self.assertEqual(other["message"], missing["message"])
        self.assertNotIn("order", other)
        self.assertNotIn("out_for_delivery", str(other))

    def test_no_customer_no_orders(self):
        self.assertEqual(self.tools.lookup_order(None, "VM-10001")["status"], "not_available")
        self.assertEqual(self.tools.customer_orders(None), [])

    def test_gather_flags_denied_orders(self):
        ctx = self.tools.gather("where are VM-10001 and VM-20001?", [], "CUST-0001", self.wed_2pm)
        self.assertEqual([o["order_number"] for o in ctx.referenced_orders], ["VM-10001"])
        self.assertEqual(ctx.denied_orders, ["VM-20001"])
        self.assertIn("order", ctx.intents)

    def test_follow_up_order_from_history(self):
        ctx = self.tools.gather("when will it arrive?", ["question about order VM-10001"], "CUST-0001", self.wed_2pm)
        self.assertEqual(ctx.referenced_orders[0]["order_number"], "VM-10001")

    def test_store_open_now_melbourne(self):
        ctx = self.tools.gather("Is the Richmond store open now?", [], "CUST-0001", self.wed_2pm)
        self.assertEqual(ctx.stores[0]["store_id"], "RICH")
        self.assertTrue(ctx.stores[0]["open_now"])
        self.assertIn("closes 5:30pm", ctx.stores[0]["status_text"])
        ctx = self.tools.gather("Is the Richmond store open now?", [], "CUST-0001", self.sun_noon)
        self.assertFalse(ctx.stores[0]["open_now"])           # closed on Sundays
        self.assertIn("opens 9am tomorrow", ctx.stores[0]["status_text"])

    def test_store_local_timezone_perth(self):
        # 6:00pm in Melbourne on a Wednesday = 3:00pm in Perth (AWST, no daylight saving): Perth still open
        now = self.tools.now("2026-10-21T18:00:00+11:00")
        s = self.tools.store_status(self.data.store_by_id["PER"], now)
        self.assertTrue(s["open_now"])
        self.assertEqual(s["timezone"], "Australia/Perth")
        s = self.tools.store_status(self.data.store_by_id["RICH"], now)
        self.assertFalse(s["open_now"])

    def test_nearest_store_uses_postcode_state(self):
        ctx = self.tools.gather("where is my nearest store?", [], "CUST-0002", self.wed_2pm)   # Sam, 2000 = NSW
        self.assertEqual(ctx.stores[0]["state"], "NSW")

    def test_product_stock(self):
        ctx = self.tools.gather("Is the Sonora NC700 in stock?", [], "CUST-0001", self.wed_2pm)
        self.assertEqual(ctx.products[0]["sku"], "HP-NC700")
        self.assertEqual(ctx.products[0]["online_status"], "Out of stock online")
        self.assertEqual(ctx.products[0]["in_store_total"], 3)

    def test_parse_hours_and_postcodes(self):
        self.assertEqual(parse_hours("9:00-17:30"), (540, 1050))
        self.assertEqual(parse_hours("9am-5pm"), (540, 1020))
        self.assertIsNone(parse_hours("closed"))
        self.assertEqual(postcode_state("3000"), "VIC")
        self.assertEqual(postcode_state("2600"), "ACT")
        self.assertEqual(postcode_state("0800"), "NT")
        self.assertEqual(postcode_state("6000"), "WA")


class ProductLabels(unittest.TestCase):
    def test_availability_label_and_recall(self):
        import json, tempfile
        from pathlib import Path
        tmp = Path(tempfile.mkdtemp())
        (tmp / "products.json").write_text(json.dumps([
            {"sku": "ACC-1003", "name": "Voltix PowerSlim 5K Power Bank", "brand": "Voltix", "category": "Accessories",
             "price_aud": 49.0, "warranty_months": 12, "stock": {"online": 0}, "tags": ["power bank"],
             "availability_label": "No longer available", "recall_faq_id": "iu-11"}] + [
            {"sku": f"TV-90{i}", "name": f"Filler {i} inch TV", "brand": "Acme", "category": "TVs", "price_aud": 500.0,
             "warranty_months": 12, "stock": {"online": 9}, "tags": ["tv"], "availability_label": "In stock"} for i in range(5)]))
        t = Tools(DataStore(tmp))
        p = t.find_products("is the voltix powerslim power bank in stock?")[0]
        self.assertEqual(p["online_status"], "No longer available")
        self.assertTrue(p["recalled"])
        self.assertEqual(p["recall_faq_id"], "iu-11")
        tv = t.find_products("TV-901")[0]
        self.assertEqual(tv["online_status"], "In stock (9 online)")


class TolerantLoaders(unittest.TestCase):
    def test_missing_files_give_empty_lists(self):
        import tempfile
        d = DataStore(tempfile.mkdtemp())
        self.assertEqual((d.faqs, d.products, d.orders, d.scenarios()), ([], [], [], []))

    def test_old_kb_format_normalised(self):
        import json, tempfile
        from pathlib import Path
        tmp = Path(tempfile.mkdtemp())
        (tmp / "faq_knowledge_base.json").write_text(json.dumps({"faqs": [
            {"id": "x-1", "category": "C", "question": "Q?", "answer": "A.", "keywords": "a, b", "sensitivity": "escalate"}]}))
        d = DataStore(tmp)
        f = d.faqs[0]
        self.assertEqual(f["keywords"], ["a", "b"])
        self.assertEqual(f["sensitivity"], "sensitive")
        self.assertEqual(f["escalate_when"], "")
        self.assertIsNone(f["source_type"])


if __name__ == "__main__":
    unittest.main()
