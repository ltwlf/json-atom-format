import json
import os
import unittest
from unittest.mock import patch
from datetime import datetime, timezone

import choose
import check_patch as check

CONF = {
    "repo": "ltwlf/json-atom-format",
    "branch": "main",
    "features": {"case-one": "", "case-two": ""},
}


@patch.dict(os.environ, GITHUB_SHA="head")
class Selection(unittest.TestCase):
    def test_open_or_closed(self):
        for state, expected in [("open", None), ("closed", "feature case-two")]:
            pr = dict(
                user=dict(id=41898282), state=state, title="[weekly] case-one", number=4
            )
            with patch.object(choose, "api", side_effect=[{"sha": "head"}, [pr]]):
                self.assertEqual(choose.assignment(CONF, {}), expected)

    def test_budget_even_after_failure(self):
        run = dict(
            event="schedule",
            head_branch="main",
            head_repository=dict(full_name=CONF["repo"]),
            id=55,
            conclusion="failure",
        )
        artifact = dict(
            name="weekly-attempt-feature-case-one",
            expired=False,
            created_at=datetime.now(timezone.utc).isoformat(),
        )
        with patch.object(
            choose,
            "api",
            side_effect=[
                dict(workflow_runs=[run]),
                dict(total_count=1, artifacts=[artifact]),
            ],
        ):
            self.assertIsNone(choose.assignment(CONF, choose.attempts(CONF)))

    def test_skip_existing_without_history(self):
        self.assertTrue(choose.Path("fixtures/basic-replace.json").is_file())
        conf = dict(CONF, features={"basic-replace": "", "case-two": ""})
        with patch.object(choose, "api", side_effect=[{"sha": "head"}, []]):
            self.assertEqual(choose.assignment(conf, {}), "feature case-two")

    def test_only_confirmed_credit_enables_reservation(self):
        for status, exceeded, expected in [
            ("under_budget", "false", True),
            ("under_budget", "true", False),
            ("quota_blocked", "false", False),
            ("", "", False),
            ("transient_error", "false", False),
        ]:
            with patch.dict(os.environ, CREDIT_STATUS=status, CREDIT_EXCEEDED=exceeded):
                self.assertEqual(choose.credit_available(), expected)

    def test_stale(self):
        with patch.object(choose, "api", return_value={"sha": "other"}):
            self.assertIsNone(choose.assignment(CONF, {}))


class Policy(unittest.TestCase):
    def test_only_selected_addition(self):
        fixture = dict(
            name="case-one",
            level=2,
            description="replace",
            source=1,
            target=2,
            delta=dict(
                format="json-atom",
                version=1,
                operations=[dict(op="replace", path="$", value=2, oldValue=1)],
            ),
        )
        with patch.object(
            check,
            "git",
            side_effect=[b"A\0fixtures/case-one.json\0", json.dumps(fixture).encode()],
        ):
            check.policy("base", "head", "feature case-one", CONF)
        for diff in [
            b"M\0fixtures/case-one.json\0",
            b"A\0fixtures/case-two.json\0",
            b"A\0fixtures/case-one.json\0M\0spec/v0.md\0",
        ]:
            with (
                patch.object(check, "git", return_value=diff),
                self.assertRaises(ValueError),
            ):
                check.policy("base", "head", "feature case-one", CONF)

    def test_duplicate_keys(self):
        with self.assertRaises(ValueError):
            check.validate("case-one", b'{"level":1,"level":2}')
