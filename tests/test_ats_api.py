import unittest
from unittest.mock import Mock, patch

from job_monitor import (
    _fetch_company_jobs,
    fetch_ashby_jobs,
    fetch_recruitee_jobs,
    fetch_rippling_jobs,
    fetch_smartrecruiters_jobs,
    fetch_workable_jobs,
)


def make_response(data, status_code=200):
    response = Mock(status_code=status_code)
    response.json.return_value = data
    return response


class AtsApiTests(unittest.TestCase):
    @patch("job_monitor.requests.get")
    def test_ashby_requests_compensation_and_preserves_job_fields(self, mock_get):
        mock_get.return_value = make_response({
            "jobs": [{
                "id": "job-1",
                "title": "Engineer",
                "descriptionPlain": "Build software",
                "isRemote": True,
                "workplaceType": "Remote",
                "compensation": {"summary": "$100k-$120k"},
            }]
        })

        jobs = fetch_ashby_jobs("example", {"slug": "example"})

        self.assertEqual(jobs[0]["description"], "Build software")
        self.assertTrue(jobs[0]["is_remote"])
        self.assertEqual(jobs[0]["workplace_type"], "Remote")
        self.assertEqual(jobs[0]["compensation"], {"summary": "$100k-$120k"})
        self.assertEqual(
            mock_get.call_args.kwargs["params"],
            {"includeCompensation": "true"},
        )

    @patch("job_monitor.requests.get")
    def test_smartrecruiters_fetches_full_description(self, mock_get):
        mock_get.side_effect = [
            make_response({"content": [{
                "id": "posting-1",
                "name": "Engineer",
                "location": {"city": "Raleigh", "region": "NC"},
            }]}),
            make_response({"jobAd": {"sections": {
                "jobDescription": {"text": "<p>Build software</p>"},
                "qualifications": {"text": "Python experience"},
            }}}),
        ]

        jobs = fetch_smartrecruiters_jobs("example", {"slug": "ExampleSlug"})

        self.assertEqual(jobs[0]["location"], "Raleigh, NC")
        self.assertEqual(
            jobs[0]["description"],
            "<p>Build software</p>\n\nPython experience",
        )
        self.assertIn("/companies/ExampleSlug/postings/posting-1", mock_get.call_args_list[1].args[0])

    @patch("job_monitor.requests.get")
    def test_workable_requests_details_and_keeps_html_description(self, mock_get):
        mock_get.return_value = make_response({"jobs": [{
            "shortcode": "ABC123",
            "title": "Engineer",
            "city": "Raleigh",
            "description": "<p>Build software</p>",
        }]})

        jobs = fetch_workable_jobs("example", {"slug": "example"})

        self.assertEqual(jobs[0]["id"], "workable_ABC123")
        self.assertEqual(jobs[0]["location"], "Raleigh")
        self.assertEqual(jobs[0]["description"], "<p>Build software</p>")
        self.assertEqual(mock_get.call_args.kwargs["params"], {"details": "true"})

    @patch("job_monitor.requests.get")
    def test_rippling_fetches_details_and_next_full_page(self, mock_get):
        page_zero = [{"id": f"job-{number}", "title": f"Role {number}"} for number in range(20)]

        def response_for(url, params=None, **_kwargs):
            if url.endswith("/jobs"):
                return make_response({
                    "jobs": page_zero if params["page"] == 0 else [
                        {"id": "job-20", "title": "Role 20"}
                    ]
                })
            posting_id = url.rsplit("/", 1)[-1]
            return make_response({"description": f"Description {posting_id}"})

        mock_get.side_effect = response_for

        jobs = fetch_rippling_jobs("example", {"slug": "example"})

        self.assertEqual(len(jobs), 21)
        self.assertEqual(jobs[-1]["description"], "Description job-20")
        board_calls = [
            call for call in mock_get.call_args_list
            if call.args[0].endswith("/jobs")
        ]
        self.assertEqual([call.kwargs["params"]["page"] for call in board_calls], [0, 1])

    @patch("job_monitor.requests.get")
    def test_recruitee_maps_description_and_requirements(self, mock_get):
        mock_get.return_value = make_response({"offers": [{
            "id": 42,
            "slug": "engineer",
            "title": "Engineer",
            "city": "Durham",
            "description": "<p>Build software</p>",
            "requirements": "<p>Python</p>",
        }]})

        jobs = fetch_recruitee_jobs("example", {"slug": "example"})

        self.assertEqual(jobs[0]["location"], "Durham")
        self.assertEqual(jobs[0]["description"], "<p>Build software</p>")
        self.assertEqual(jobs[0]["requirements"], "<p>Python</p>")
        self.assertEqual(jobs[0]["url"], "https://example.recruitee.com/o/engineer")

    @patch("job_monitor.fetch_recruitee_jobs", return_value=[{"id": "job-1"}])
    def test_dispatches_recruitee_jobs(self, _mock_fetch):
        result = _fetch_company_jobs(
            "example",
            {"type": "recruitee", "display_name": "Example", "slug": "example"},
        )

        self.assertEqual(result[0:2], ("example", "Example"))
        self.assertEqual(result[2][0]["id"], "job-1")


if __name__ == "__main__":
    unittest.main()
