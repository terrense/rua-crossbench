"""Synthetic traces for the offline menu audit."""

import hashlib
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.audit_proposals import audit, summarize, totals


def turn(seq, chosen, accepted=None):
    menu = ["grasp_4", "angle1_4", "rim_2", "rim_alt1_2", "move_x+", "wait"]
    shortlist = ["move_x+", "wait", "rim_2"]
    events = [
        {"event": "observe", "regions": 4, "graspable_regions": 2},
        {
            "event": "decision",
            "stage": "proposal",
            "candidates": menu,
            "choice": {"first": "move_x+", "second": "wait"},
        },
    ]
    if accepted is not None:
        events.append({"event": "contact_proposal", "accepted": accepted, "u": 12345})
        if accepted:
            shortlist.append("contact_refined")
    skill = "wait" if chosen == "wait" else "grasp"
    events.extend(
        [
            {
                "event": "decision",
                "stage": "selection",
                "candidates": shortlist,
                "choice": {"first": chosen},
            },
            {"event": "dispatch", "action": {"skill": skill, "args": {"u": 12345}}},
        ]
    )
    return [{**event, "seq": seq} for event in events]


def encode(events):
    return b"".join(json.dumps(event).encode() + b"\r\n" for event in events)


class ProposalAuditTests(unittest.TestCase):
    def test_retry_counts_calls_without_inventing_another_decision(self):
        events = turn(0, "contact_refined", True)
        retry = {"event": "contact_retry", "seq": 0}
        events.insert(2, retry)
        counts = totals(summarize(encode(events)))
        self.assertEqual(counts["off_menu_retries"], 1)
        self.assertEqual(counts["off_menu_proposals"], 1)
        self.assertEqual(counts["off_menu_dispatched"], 1)
        events.insert(2, retry)
        with self.assertRaisesRegex(ValueError, "duplicate"):
            summarize(encode(events))

    def test_visual_extra_is_not_an_off_menu_proposal(self):
        events = turn(0, "rim_2")
        events.append({"event": "observe", "seq": 1, "regions": 99})
        rows = summarize(encode(events))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["regions"], 4)
        self.assertEqual(rows[0]["graspable_regions"], 2)
        self.assertEqual(rows[0]["grasp_candidates"], 2)
        self.assertEqual(rows[0]["rim_candidates"], 2)
        self.assertEqual(rows[0]["proposed_picks"], 0)
        self.assertEqual(rows[0]["shortlisted_picks"], 1)
        self.assertEqual(rows[0]["dispatched_picks"], 1)
        self.assertEqual(rows[0]["off_menu_proposals"], 0)
        self.assertEqual(rows[0]["off_menu_dispatched"], 0)

    def test_admission_is_not_execution(self):
        events = (
            turn(0, "wait", False)
            + turn(1, "wait", True)
            + turn(2, "contact_refined", True)
        )
        summary = totals(summarize(encode(events)))
        self.assertEqual(summary["decisions"], 3)
        self.assertEqual(summary["off_menu_proposals"], 3)
        self.assertEqual(summary["off_menu_accepted"], 2)
        self.assertEqual(summary["off_menu_dispatched"], 1)
        self.assertEqual(summary["dispatched_picks"], 1)

    def test_inconsistent_dispatches_are_not_counted(self):
        events = turn(0, "contact_refined", True)
        with self.assertRaisesRegex(ValueError, "unfinished"):
            summarize(encode(events[:-1]))
        events[2]["accepted"] = False
        with self.assertRaisesRegex(ValueError, "admission"):
            summarize(encode(events))
        events[2]["accepted"] = True
        events[-1]["action"]["skill"] = "wait"
        with self.assertRaisesRegex(ValueError, "dispatch"):
            summarize(encode(events))

    def test_batch_and_nested_traces_are_matched_by_digest_without_private_fields(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            records = []
            for name, where in (("one", "batch"), ("two", "agent/run")):
                path = root / where / "secret_session" / "events.jsonl"
                path.parent.mkdir(parents=True)
                data = encode(
                    [
                        {"event": "begin", "instruction": "private " + name},
                        *turn(0, "rim_2"),
                    ]
                )
                path.write_bytes(data)
                digest = hashlib.sha256(data).hexdigest()
                record = root / f"{name}.json"
                record.write_text(
                    json.dumps({"id": name, "trace": {"sha256": digest}}),
                    encoding="utf8",
                )
                records.append(record)
            report = audit(root, records[::-1])
            self.assertEqual(
                [item["id"] for item in report["episodes"]], ["two", "one"]
            )
            self.assertEqual(report["summary"]["episodes"], 2)
            self.assertEqual(report["summary"]["dispatched_picks"], 2)
            for value in ("secret_session", "private", "12345", "rim_2"):
                self.assertNotIn(value, json.dumps(report))
            with self.assertRaisesRegex(ValueError, "duplicate"):
                audit(root, records * 2)
            path.write_bytes(data.replace(b"\r\n", b"\n"))
            with self.assertRaisesRegex(ValueError, "digest"):
                audit(root, records)
