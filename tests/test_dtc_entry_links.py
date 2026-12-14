"""Keep staged rollout code-page links and their generated HTML in sync."""

from pathlib import Path
import unittest
from urllib.parse import parse_qs, urlsplit

from wrench_seo import dtc_lookup_cta


PAGES = Path(__file__).resolve().parents[1] / "wrench_deploy" / "dtc"


class DtcEntryLinksTests(unittest.TestCase):
    def test_pilot_links_open_the_matching_code(self):
        for code in ("P0300", "P0420"):
            with self.subTest(code=code):
                expected = (
                    f'<a class="cta" href="/?code={code}">'
                    f'Look up {code} in WRENCH &rarr;</a>'
                )
                self.assertEqual(dtc_lookup_cta(code), expected)
                page = (PAGES / code.lower() / "index.html").read_text(encoding="utf-8")
                self.assertEqual(page.count('<a class="cta"'), 1)
                self.assertIn(expected, page)
                target = urlsplit(dtc_lookup_cta(code).split('href="', 1)[1].split('"', 1)[0])
                self.assertEqual((target.netloc, target.path), ("", "/"))
                self.assertEqual(parse_qs(target.query), {"code": [code]})

    def test_other_pages_keep_their_general_lookup_button(self):
        expected = (
            '<a class="cta" href="https://knowyourride.net/">'
            'Look up any OBD-II code in the app &rarr;</a>'
        )
        self.assertEqual(dtc_lookup_cta("P0171"), expected)
        self.assertEqual(dtc_lookup_cta("P0300&code=P0420"), expected)
        page = (PAGES / "p0171" / "index.html").read_text(encoding="utf-8")
        self.assertIn(expected, page)


if __name__ == "__main__":
    unittest.main()
