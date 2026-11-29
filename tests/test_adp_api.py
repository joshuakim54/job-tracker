import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

from job_monitor import fetch_adp_jobs


def make_adp_job(item_id, client_id, external_id, title, locations):
    return {
        "itemID": item_id,
        "clientRequisitionID": client_id,
        "requisitionTitle": title,
        "requisitionLocations": locations,
        "customFieldGroup": {
            "stringFields": [
                {
                    "nameCode": {"codeValue": "ExternalJobID"},
                    "stringValue": external_id,
                }
            ]
        },
    }


def make_response(jobs, total):
    response = Mock(status_code=200)
    response.json.return_value = {
        "jobRequisitions": jobs,
        "meta": {"totalNumber": total},
    }
    return response


class AdpApiTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "base_url": "https://workforcenow.adp.com",
            "cid": "tenant-id",
            "cc_id": "career-center-id",
            "locale": "en_US",
            "page_size": 2,
            "display_name": "Example Health",
        }

    @patch("job_monitor.requests.get")
    def test_fetches_and_normalizes_adp_jobs(self, mock_get):
        mock_response = Mock(status_code=200)
        mock_response.json.return_value = {
            "jobRequisitions": [
                make_adp_job(
                    "item-1",
                    "req-1",
                    "598579",
                    "Physician Assistant",
                    [
                        {"nameCode": {"shortName": " Secaucus, NJ, US"}},
                        {"address": {
                            "cityName": "Hoboken",
                            "countrySubdivisionLevel1": {"codeValue": "NJ"},
                        }},
                    ],
                )
            ],
            "meta": {"totalNumber": 1},
        }
        mock_get.return_value = mock_response

        jobs = fetch_adp_jobs("example", self.config)

        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0]["id"], "adp_tenant-id_req-1")
        self.assertEqual(jobs[0]["company"], "Example Health")
        self.assertEqual(jobs[0]["title"], "Physician Assistant")
        self.assertEqual(jobs[0]["location"], "Secaucus, NJ, US; Hoboken, NJ")
        query = parse_qs(urlparse(jobs[0]["url"]).query)
        self.assertEqual(query["jobId"], ["598579"])
        self.assertEqual(query["cid"], ["tenant-id"])

    @patch("job_monitor.requests.get")
    def test_fetches_all_pages(self, mock_get):
        jobs_by_page = [
            [
                make_adp_job(
                    "item-1",
                    "req-1",
                    "external-1",
                    "Role 1",
                    [],
                )
            ],
            [
                make_adp_job(
                    f"item-{number}",
                    f"req-{number}",
                    f"external-{number}",
                    f"Role {number}",
                    [],
                )
                for number in (2, 3)
            ],
        ]
        mock_get.side_effect = [
            make_response(jobs_by_page[0], total=3),
            make_response(jobs_by_page[1], total=3),
        ]

        jobs = fetch_adp_jobs("example", self.config)

        self.assertEqual(len(jobs), 3)
        self.assertEqual(mock_get.call_count, 2)
        self.assertEqual(mock_get.call_args_list[1].kwargs["params"]["$skip"], 2)
        self.assertEqual(mock_get.call_args_list[1].kwargs["params"]["$top"], 2)


if __name__ == "__main__":
    unittest.main()
