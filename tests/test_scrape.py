import unittest

from bellhaven_sync.scrape import parse_detail

DETAIL = """
<h1>Bellhaven Shores of Erie</h1>
<dl class="detail">
  <dt>Address</dt><dd>4930 W Lake Rd<br>Erie, PA 16505</dd>
  <dt>Care Offerings</dt><dd><span class="badge">Assisted Living</span><span class="badge">Memory Support</span></dd>
  <dt>Administrator</dt><dd>Angela Quinn</dd>
  <dt>Phone</dt><dd>(614) 792-9343</dd>
</dl>
"""


class ScrapeTests(unittest.TestCase):
    def test_detail_page(self):
        location = parse_detail(DETAIL, "/communities/bellhaven-shores-of-erie", "https://example.test")
        self.assertEqual(location["slug"], "bellhaven-shores-of-erie")
        self.assertEqual(location["street"], "4930 W Lake Rd")
        self.assertEqual(location["city"], "Erie")
        self.assertEqual(location["state"], "PA")
        self.assertEqual(location["zip"], "16505")
        self.assertEqual(location["care"], ["Assisted Living", "Memory Support"])
        self.assertEqual(location["admin"], "Angela Quinn")
        self.assertEqual(location["phone"], "(614) 792-9343")


if __name__ == "__main__":
    unittest.main()
