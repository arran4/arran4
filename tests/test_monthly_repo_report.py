import datetime
import json
import unittest
from unittest.mock import patch

from scripts import monthly_repo_report as report


def repo(name='example', **kwargs):
    return {'name': name, 'full_name': 'arran4/' + name,
            'private': False, 'has_issues': True, **kwargs}


class TestMonthlyRepoReport(unittest.TestCase):
    @patch.object(report, 'fetch_with_backoff')
    def test_counts_paginated_issues_and_prs_separately(self, fetch):
        fetch.side_effect = [
            json.dumps([{'number': i} for i in range(99)] +
                       [{'pull_request': {}, 'draft': True}]),
            json.dumps([{'pull_request': {}}, {'number': 101}]),
        ]
        self.assertEqual(report.fetch_open_counts(repo(open_issues_count=102)), (100, 2))
        self.assertIn('/issues?state=open&per_page=100&page=1',
                      fetch.call_args_list[0].args[0].full_url)
        self.assertTrue(fetch.call_args_list[1].args[0].full_url.endswith('page=2'))

    @patch.object(report, 'fetch_with_backoff')
    def test_zero_combined_count_needs_no_request(self, fetch):
        self.assertEqual(report.fetch_open_counts(repo(open_issues_count=0)), (0, 0))
        fetch.assert_not_called()

    @patch.object(report, 'fetch_with_backoff')
    def test_disabled_issues_still_counts_prs(self, fetch):
        fetch.return_value = json.dumps([{'number': 1}, {'number': 2, 'draft': True}])
        self.assertEqual(report.fetch_open_counts(repo(has_issues=False)), ('disabled', 2))
        self.assertIn('/pulls?state=open', fetch.call_args.args[0].full_url)

    @patch.object(report, 'fetch_with_backoff', return_value=None)
    def test_unavailable_is_not_zero(self, fetch):
        self.assertEqual(report.fetch_open_counts(repo()), (None, None))
        self.assertEqual(report.fetch_open_counts(repo(has_issues=False)), ('disabled', None))

    @patch.object(report, 'fetch_open_counts', return_value=(2, 3))
    def test_collect_once_and_only_for_displayed_public_repos(self, fetch):
        repositories = [repo('Example'), repo('example'), repo('not-displayed'),
                        dict(repo('private'), private=True),
                        dict(repo('internal'), visibility='internal')]
        self.assertEqual(report.collect_open_counts(
            repositories, {'example', 'private', 'internal'}), {'example': (2, 3)})
        fetch.assert_called_once_with(repositories[0])

    def test_every_section_gets_the_same_counts(self):
        now = datetime.datetime.now(datetime.timezone.utc)
        url = 'https://github.com/arran4/example'
        repos = [{'name': 'example', 'url': url, 'pushed_at': now - datetime.timedelta(days=50),
                  'fork': False},
                 {'name': 'fork', 'url': url + '-fork', 'pushed_at': now - datetime.timedelta(days=50),
                  'fork': True}]
        prs = [('Example', url, 39), ('missing', url + '-missing', 2)]
        ahead = [{'repo_name': 'example', 'url': url, 'ahead_by': 12, 'tag_name': 'v1',
                  'release_date': now - datetime.timedelta(days=70),
                  'latest_commit_date': now - datetime.timedelta(days=40)}]
        body = report.generate_markdown(repos, prs, ahead,
                                        {'example': (23, 7), 'fork': ('disabled', 0)})
        self.assertEqual(body.count('(Issues: 23, PRs: 7)'), 4)
        self.assertIn('39 PR(s) (Issues: 23, PRs: 7)', body)
        self.assertIn('(Issues: disabled, PRs: 0)', body)
        self.assertIn('(Issues: unknown, PRs: unknown)', body)
        self.assertIn('including draft PRs', body)


if __name__ == '__main__':
    unittest.main()
