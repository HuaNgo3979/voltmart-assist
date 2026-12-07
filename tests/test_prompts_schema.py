"""Prompt versions load and render; response schemas are valid; v1 output maps to the canonical response."""
import json
import re
import unittest

import helpers
from voltmart import guardrails
from voltmart.config import Settings
from voltmart.data import DataStore
from voltmart.prompts import V1_SCHEMA, PromptRegistry, format_faqs
from voltmart.retrieval import FAQRetriever
from voltmart.tools import Tools

CANONICAL_FIELDS = {"reply", "in_scope", "cited_faq_id", "escalate", "escalation_reason", "action", "order_number", "confidence"}


class Prompts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg = PromptRegistry(helpers.ROOT / "prompts")
        cls.data = DataStore(helpers.FIXTURES)
        cls.tools = Tools(cls.data)
        cls.now = cls.tools.now(helpers.EVAL_NOW)
        cls.retriever = FAQRetriever(cls.data.faqs)

    def render(self, version, message="Where is VM-10001? And VM-20001?", inj=False):
        pv = self.reg.get(version)
        ctx = self.tools.gather(message, [], "CUST-0001", self.now)
        faqs = [self.data.faq_by_id[h.id] for h in self.retriever.search(message, k=pv.top_k or 6)]
        return pv, pv.build_system(now=self.now, customer=self.data.customer("CUST-0001"), tool_ctx=ctx, faqs=faqs,
                                   all_faqs=self.data.faqs, injection_flag=inj)

    def test_versions_present(self):
        self.assertTrue({"v1", "v2", "v3"} <= set(self.reg.versions))
        self.assertEqual(self.reg.get("v1").kind, "legacy")
        self.assertEqual(self.reg.get("nonexistent", default="v3").version, "v3")

    def test_v1_reproduces_original_prompt(self):
        pv, text = self.render("v1")
        self.assertIn("CRITICAL RULES (Responsible AI):", text)
        self.assertIn("KNOWLEDGE BASE:", text)
        self.assertNotIn("${", text)
        self.assertIn('"id":"rrw-15"', text)          # full KB injected as compact JSON like JSON.stringify
        self.assertIn("Customer Name: Alex", text)
        self.assertIn("#VM-10005", text)               # mock CRM block filled with the demo customer's latest order
        self.assertFalse(pv.uses_tools)
        self.assertFalse(pv.safety_net_default)

    def test_structured_versions_render_without_placeholders(self):
        for v in ("v2", "v3"):
            pv, text = self.render(v)
            self.assertEqual(re.findall(r"\{\{\w+\}\}", text), [], v)
            self.assertIn(guardrails.CANARY, text)
            self.assertIn("FAQ CANDIDATES", text)
            self.assertIn("VM-10001: status Shipped", text)
            self.assertIn("VM-20001: not linked", text)
            self.assertNotIn("Kestrel Air 14 Laptop 16GB/512GB x1, total $1899.0", text.split("NOT AVAILABLE")[1])  # Sam's order details never shown
            for heading in ("1. ROLE & TASK", "2. AUDIENCE & TONE", "3. SCOPE & BOUNDARIES", "4. WHEN-UNSURE POLICY",
                            "5. SAFETY GUIDELINES", "6. TOOLS & DATA", "7. OUTPUT CONTRACT", "8. EXAMPLES"):
                self.assertIn(heading, text, f"{v} missing {heading}")

    def test_retailer_source_urls_not_sent_to_model(self):
        # post-audit F1: a FAQ adapted from another retailer's page keeps that URL on the record for staff, but no prompt
        # version may receive it. Since knowledge base v4.0 (6 Dec 2026) no FAQ cites a retailer, so for the length of
        # this test iu-04 gets a simulated retailer source (a test input only).
        faq = self.data.faq_by_id["iu-04"]
        for key in ("source_url", "source_type"):
            self.addCleanup(faq.__setitem__, key, faq[key])
        faq.update(source_url=helpers.SIMULATED_RETAILER_URL, source_type="adapted-public")
        self.assertTrue(any(helpers.SIMULATED_RETAILER_HOST in f["source_url"] for f in self.data.faqs))
        for v in ("v1", "v2", "v3"):
            _, text = self.render(v, message="Do you price match? Where is my order?")
            self.assertNotIn(helpers.SIMULATED_RETAILER_HOST, text.lower(), v)
        _, text = self.render("v3", message="Do you price match?")
        self.assertIn("[iu-04]", text)                    # the FAQ itself is still a candidate; only the URL line goes
        self.assertIn('"id":"iu-04"', self.render("v1")[1])
        block = format_faqs([
            {"id": "aa-01", "category": "C", "question": "Q1", "answer": "A1", "source_url": "https://www.accc.gov.au/consumers/x"},
            {"id": "aa-02", "category": "C", "question": "Q2", "answer": "A2", "source_url": f"https://www.{helpers.SIMULATED_RETAILER_HOST}/help/y"}])
        self.assertIn("Source URL: https://www.accc.gov.au/consumers/x", block)
        self.assertIn("[aa-02]", block)
        self.assertNotIn(helpers.SIMULATED_RETAILER_HOST, block)

    def test_security_notice_only_when_flagged(self):
        _, plain = self.render("v3")
        _, flagged = self.render("v3", inj=True)
        self.assertNotIn("SECURITY NOTICE", plain)
        self.assertIn("SECURITY NOTICE", flagged)

    def test_security_notice_points_at_the_security_rule(self):
        # post-audit F3 (audit item 4): the notice said "Apply R7 strictly" (R7 = the when-unsure rule); it must name
        # the version's security / no-money rule, read from the template's own "R<n> Security." line (R10 in v2 and v3)
        for v in ("v2", "v3"):
            pv, flagged = self.render(v, inj=True)
            self.assertIn("\nR10 Security. ", pv.template, v)
            notice = flagged[flagged.index("SECURITY NOTICE"):].splitlines()[0]
            self.assertIn("Apply R10 (Security) strictly.", notice, v)
            self.assertNotIn("R7", notice, v)
        # a version without a numbered Security rule gets a generic pointer
        from voltmart.prompts import PromptVersion
        pv = PromptVersion(version="vx", kind="structured", template="RULES\nR1 Be nice. {{SECURITY_NOTICE}}", schema={})
        text = pv.build_system(now=self.now, customer=None, tool_ctx=None, faqs=[], all_faqs=[], injection_flag=True)
        self.assertIn("Apply the Security rule strictly.", text)

    def test_schemas_valid(self):
        for v in ("v2", "v3"):
            sch = self.reg.get(v).schema
            self.assertEqual(sch["type"], "OBJECT")
            self.assertEqual(set(sch["required"]), CANONICAL_FIELDS)
            self.assertEqual(set(sch["properties"]), CANONICAL_FIELDS)
            self.assertIn("check_stock", sch["properties"]["action"]["enum"])
            self.assertIn("product_safety", sch["properties"]["escalation_reason"]["enum"])
            json.dumps(sch)
        self.assertEqual(len(V1_SCHEMA["required"]), 6)

    def test_dynamic_citation_enum_v3_only(self):
        s3 = self.reg.get("v3").response_schema(["rrw-15", "dc-07"])
        self.assertEqual(s3["properties"]["cited_faq_id"]["enum"], ["rrw-15", "dc-07", "none"])
        s2 = self.reg.get("v2").response_schema(["rrw-15"])
        self.assertNotIn("enum", s2["properties"]["cited_faq_id"])
        # the stored schema is not mutated
        self.assertNotIn("enum", self.reg.get("v3").schema["properties"]["cited_faq_id"])

    def test_v1_output_mapping(self):
        raw = {"reply": "Sorry!", "used_faq_id": "dc-09", "escalate": True, "in_scope": True,
               "extracted_order_number": "#VM-10001", "suggested_action": "contact_human"}
        mapped = self.reg.get("v1").map_output(raw)
        clean, errors = guardrails.validate_response(mapped)
        self.assertEqual(errors, [])
        self.assertEqual(clean["cited_faq_id"], "dc-09")
        self.assertEqual(clean["escalation_reason"], "other")
        self.assertEqual(clean["action"], "contact_human")
        self.assertEqual(clean["order_number"], "#VM-10001")

    def test_contents_alternate_roles(self):
        pv = self.reg.get("v3")
        hist = [{"role": "assistant", "text": "Welcome"}, {"role": "user", "text": "hi"},
                {"role": "assistant", "text": "Hello", "structured": {"cited_faq_id": None}}, {"role": "user", "text": "and?"}]
        contents = pv.build_contents(hist, "where is it")
        roles = [c["role"] for c in contents]
        self.assertEqual(roles[0], "user")
        self.assertTrue(all(a != b for a, b in zip(roles, roles[1:])))
        self.assertEqual(contents[-1]["parts"][0]["text"].split("\n")[-1], "where is it")
        json.loads(contents[1]["parts"][0]["text"])   # model turns are JSON like the response contract


if __name__ == "__main__":
    unittest.main()
