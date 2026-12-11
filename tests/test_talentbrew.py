import unittest
from unittest.mock import Mock, patch

import requests

from job_monitor import fetch_talentbrew_jobs


PAGE_ONE = """
<span class="pagination-total-pages">of 2</span>
<section id="search-results-list">
  <ul><li>
    <a href="/job/raleigh/software-engineer/27600/123" data-job-id="123">
      <h3>Software Engineer &amp; Intern</h3>
      <span class="job-location job-default">Raleigh, NC, United States</span>
    </a>
  </li></ul>
</section>
<a href="/job/other/related/27600/999" data-job-id="999"><h3>Related Job</h3></a>
"""

PAGE_TWO = """
<span class="pagination-total-pages">of 2</span>
<section id="search-results-list">
  <ul><li>
    <a href="/job/san-jose/software-developer/27600/456" data-job-id="456">
      <h3>Software Developer</h3>
      <span class="job-location job-default">San Jose, California, United States</span>
    </a>
  </li></ul>
</section>
"""


class TalentBrewTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "base_url": "https://careers.example.com",
            "org_id": "42",
            "display_name": "Example Company",
            "max_pages": 5,
        }

    @patch("job_monitor.requests.get")
    def test_fetches_and_normalizes_all_search_pages(self, mock_get):
        mock_get.side_effect = [
            Mock(status_code=200, text=PAGE_ONE),
            Mock(status_code=200, text=PAGE_TWO),
        ]

        jobs = fetch_talentbrew_jobs("example", self.config)

        self.assertEqual(len(jobs), 2)
        self.assertEqual(jobs[0], {
            "id": "talentbrew_42_123",
            "company": "Example Company",
            "title": "Software Engineer & Intern",
            "location": "Raleigh, NC, United States",
            "url": "https://careers.example.com/job/raleigh/software-engineer/27600/123",
        })
        self.assertEqual(jobs[1]["id"], "talentbrew_42_456")
        self.assertEqual(mock_get.call_count, 2)
        self.assertEqual(mock_get.call_args_list[0].kwargs["params"], {"orgIds": "42", "p": 1})
        self.assertEqual(mock_get.call_args_list[1].kwargs["params"], {"orgIds": "42", "p": 2})

    @patch("job_monitor.requests.get")
    def test_returns_empty_for_a_valid_empty_search(self, mock_get):
        mock_get.return_value = Mock(
            status_code=200,
            text='<span class="pagination-total-pages">of 1</span><section id="search-results-list"></section>',
        )

        self.assertEqual(fetch_talentbrew_jobs("example", self.config), [])
        self.assertEqual(mock_get.call_count, 1)

    @patch("job_monitor.requests.get")
    def test_does_not_return_partial_results_after_http_failure(self, mock_get):
        mock_get.side_effect = [
            Mock(status_code=200, text=PAGE_ONE),
            Mock(status_code=503, text="Unavailable"),
        ]

        self.assertEqual(fetch_talentbrew_jobs("example", self.config), [])

    @patch("job_monitor.requests.get", side_effect=requests.RequestException("offline"))
    def test_handles_request_failure(self, mock_get):
        self.assertEqual(fetch_talentbrew_jobs("example", self.config), [])
        mock_get.assert_called_once()


if __name__ == "__main__":
    unittest.main()