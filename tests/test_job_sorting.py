import unittest

from job_sorting import sort_jobs


class JobSortingTests(unittest.TestCase):
    def setUp(self):
        self.jobs = [
            {"company": "Zebra", "title": "Engineer", "cached_at": 200},
            {"company": "Acme", "title": "zoologist", "cached_at": 100},
            {"company": "acme", "title": "Analyst", "cached_at": 300},
        ]

    def test_sorts_by_newest_and_oldest(self):
        self.assertEqual(
            [job["cached_at"] for job in sort_jobs(self.jobs, "Newest first")],
            [300, 200, 100],
        )
        self.assertEqual(
            [job["cached_at"] for job in sort_jobs(self.jobs, "Oldest first")],
            [100, 200, 300],
        )

    def test_sorts_company_and_title_case_insensitively(self):
        self.assertEqual(
            [job["company"] for job in sort_jobs(self.jobs, "Company (A-Z)")],
            ["Acme", "acme", "Zebra"],
        )
        self.assertEqual(
            [job["title"] for job in sort_jobs(self.jobs, "Title (A-Z)")],
            ["Analyst", "Engineer", "zoologist"],
        )

    def test_rejects_unknown_sort_option(self):
        with self.assertRaises(ValueError):
            sort_jobs(self.jobs, "Unknown")


if __name__ == "__main__":
    unittest.main()
