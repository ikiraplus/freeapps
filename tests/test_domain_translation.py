import copy
import json
import unittest
from unittest.mock import patch

import domain_translation as d
import sync_apps as s


class DomainTranslationTests(unittest.TestCase):
    def test_reviewed_ios_and_game_lines(self):
        with patch.object(s, "_translate_via_google", side_effect=AssertionError("network")), \
             patch.object(s, "_translate_via_mymemory", side_effect=AssertionError("network")):
            self.assertEqual(s.translate_to_english(
                "مميزات التطبيق :\n- توقيع وتثبيت ملفات IPA باستخدام شهادات التوقيع.\n\n- مضاعفة الضرر.\n- عملات لا نهائية."),
                "App features:\n- Sign and install IPA files using signing certificates.\n\n- Damage Multiplier.\n- Unlimited coins.")

    def test_orthographic_variants(self):
        self.assertEqual(d.reviewed_line("١- مَضَاعَفَة الضَّرَر."), "1- Damage Multiplier.")
        self.assertEqual(d.reviewed_line("- تتطلب إصدار ios26 فما فوق."), "- Requires iOS 26 or later.")

    def test_no_partial_word_glossary_match(self):
        protected, tokens = s._protect_glossary_terms("مواصفات التطبيق والتطبيقات")
        self.assertEqual(protected, "مواصفات التطبيق والتطبيقات")
        self.assertEqual(tokens, {})

    def test_technical_terms_and_literals(self):
        value = "توقيع التطبيق باستخدام شهادة التوقيع مع https://example.com/ipa و @iKiraPlus"
        protected, tokens = s._protect_glossary_terms(value)
        self.assertIn("app signing", tokens.values())
        self.assertIn("signing certificate", tokens.values())
        self.assertIn("https://example.com/ipa", tokens.values())
        self.assertIn("@iKiraPlus", tokens.values())
        self.assertNotIn("https://example.com/ipa", protected)
        self.assertIn("https://example.com/ipa", s._restore_glossary_terms(protected, tokens))

    def test_provider_token_loss_rejected(self):
        with self.assertRaises(ValueError):
            s._translate_with_provider("توقيع التطبيق باستخدام شهادة التوقيع", lambda _: "Sign your app.")

    def test_contiguous_unknown_context(self):
        unknown = []
        def fake(text):
            unknown.append(text)
            return "Unknown A\nUnknown B"
        self.assertEqual(d.memory_translate("مميزات التطبيق:\nجملة أولى جديدة\nجملة ثانية جديدة\nإزالة الإعلانات.", fake),
                         "App features:\nUnknown A\nUnknown B\nAds removed.")
        self.assertEqual(len(unknown), 1)

    def test_fallback_preserves_words(self):
        source = "كلمة " * 150
        seen = []
        def fake(text):
            seen.append(text)
            return "word " * len(text.split())
        with patch.object(s, "_translate_via_google", side_effect=RuntimeError("unavailable")), \
             patch.object(s, "_translate_via_mymemory", side_effect=fake):
            result = s._translate_line_to_english(source)
        self.assertEqual(len(result.split()), len(source.split()))
        self.assertTrue(all(len(chunk.encode()) <= 450 for chunk in seen))

    def test_cache_upgrades_only_aligned_or_complete(self):
        self.assertEqual(d.upgrade_cached("- مضاعفة الضرر.\n- ميزة غير معروفة.",
                                          "- Double damage.\n- Unknown feature."),
                         "- Damage Multiplier.\n- Unknown feature.")
        self.assertEqual(d.upgrade_cached("- مضاعفة الضرر.\n- ميزة غير معروفة.", "Old collapsed text"),
                         "Old collapsed text")
        self.assertEqual(d.upgrade_cached("تطبيق مدفوع في المتجر الرسمي.", "paid implementation in the official store ."),
                         "Paid app on the App Store.")

    def test_credit_preserved_and_no_network_for_cache_upgrade(self):
        a = {"apps": [{"id": "app-1", "name": "Demo", "localizedDescription":
             s.append_emulator_credit("تتطلب إصدار ios26 فما فوق."), "category": "ألعاب"}]}
        e = copy.deepcopy(a)
        e["translationFormatVersion"] = s.TRANSLATION_FORMAT_VERSION
        e["apps"][0]["localizedDescription"] = s.append_emulator_credit("Requires ios26 and above.")
        e["apps"][0]["category"] = "Games"
        with patch.object(s, "_translate_via_google", side_effect=AssertionError("network")), \
             patch.object(s, "_translate_via_mymemory", side_effect=AssertionError("network")):
            result = s.build_english_source(a, a, e)
        self.assertEqual(result["apps"][0]["localizedDescription"],
                         s.append_emulator_credit("Requires iOS 26 or later."))
        self.assertEqual(result["apps"][0]["category"], "Games")


if __name__ == "__main__":
    unittest.main()
