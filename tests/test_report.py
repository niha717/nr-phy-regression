"""Offline rendering, case alignment, and escaping of model-supplied text."""

import base64
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from nrqa.report import main, render

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
)


def audit(version, actual):
    case = {
        "id": "U05",
        "kind": "unit",
        "inputs": {"n_info": 4184, "rate_x1024": 512},
        "reason": "exact tie",
        "expected": 4224,
        "actual": actual,
        "passed": actual == 4224,
    }
    return {
        "sionna": version,
        "platform": "Linux",
        "torch": "2.11",
        "cases": [case],
        "coverage": {"base": ["tie"], "all": ["tie"], "total": ["tie", "gap"]},
        "generated": 0,
        "accepted": 0,
        "rejected": [],
    }


def sweep():
    profile = {"mcs": 6, "tbs": 552, "blocks": 16, "bits": 8832}
    return {
        "sionna": "2.2.1",
        "device_name": "cpu",
        "channel": "AWGN",
        "prbs": 4,
        "layers": 1,
        "mcs_table": 1,
        "seed": 42,
        "elapsed_s": 0.31,
        "passed": True,
        "points": [
            dict(profile, ebno_db=-4, block_errors=16, bler_ci95=[0.8, 1.0]),
            dict(profile, ebno_db=20, block_errors=0, bler_ci95=[0.0, 0.2]),
        ],
        "checks": [{"mcs": 6, "passed": True, "failures": []}],
    }


class TestReport(TestCase):
    def setUp(self):
        self.old = audit("2.1.0", 4096)
        self.new = audit("2.2.1", 4224)
        self.link = sweep()

    def test_command_embeds_curve_and_labels(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, data in (("old", self.old), ("new", self.new), ("results", self.link)):
                (root / f"{name}.json").write_text(json.dumps(data), encoding="utf-8")
            (root / "curves.png").write_bytes(PNG)
            output = root / "nested" / "index.html"
            main(
                [
                    "--old",
                    str(root / "old.json"),
                    "--new",
                    str(root / "new.json"),
                    "--link",
                    str(root),
                    "--output",
                    str(output),
                ]
            )
            report = output.read_text(encoding="utf-8")
        self.assertIn("data:image/png;base64," + base64.b64encode(PNG).decode(), report)
        self.assertIn('<tr data-state="fixed">', report)
        self.assertIn("0 / 1", report)
        self.assertIn("1 / 1", report)
        self.assertIn("Sionna 公开缺陷 #1189", report)
        self.assertNotIn("<script src=", report)

    def test_untrusted_text_is_not_markup(self):
        payload = '<img src="invalid" onerror="alert(1)">'
        self.new["cases"][0]["reason"] = payload
        self.link["device_name"] = payload
        self.old["sionna"] = payload
        report = render(self.old, self.new, self.link, PNG)
        self.assertNotIn(payload, report)
        self.assertIn("&lt;img src=&quot;invalid&quot;", report)

    def test_scans_and_triage(self):
        grid = {"sionna": "2.2.1", "total": 8700, "passed": 8700, "failures": []}
        notes = [{"id": "U05", "hypothesis": "<a>", "next_check": "check tie"}]
        html = render(self.old, self.new, self.link, PNG, grid, notes)
        self.assertIn("8,700 / 8,700", html)
        self.assertIn("&lt;a&gt;", html)
        with self.assertRaisesRegex(ValueError, "sweep"):
            render(self.old, self.new, self.link, PNG, dict(grid, passed=0), notes)
        with self.assertRaisesRegex(ValueError, "triage"):
            render(self.old, self.new, self.link, PNG, grid, notes * 2)

    def test_reordered_cases_are_paired_by_id(self):
        for audit_run, result in ((self.old, 4992), (self.new, 4864)):
            audit_run["cases"].append(
                {
                    "id": "P02",
                    "kind": "pusch",
                    "reason": "MCS 8",
                    "actual": result,
                    "inputs": {"prbs": 27, "mcs_index": 8, "dmrs_re": 12},
                    "expected": 4992,
                    "passed": result == 4992,
                }
            )
        self.new["cases"].reverse()
        report = render(self.old, self.new, self.link, PNG)
        self.assertIn('<tr data-state="regressed">', report)
        self.assertIn("4952.390625", report)
        self.assertNotIn("新版全部用例与参考值一致", report)

    def test_unmatched_data_is_rejected(self):
        for field, replacement in (("expected", 1234), ("id", "other"), ("inputs", {})):
            changed = audit("2.2.1", 4224)
            changed["cases"][0][field] = replacement
            with self.assertRaises(ValueError):
                render(self.old, changed, self.link, PNG)
        self.new["cases"].append(self.new["cases"][0])
        with self.assertRaisesRegex(ValueError, "unique"):
            render(self.old, self.new, self.link, PNG)

    def test_unreadable_curve_or_inconsistent_coverage(self):
        with self.assertRaisesRegex(ValueError, "PNG"):
            render(self.old, self.new, self.link, b"HTML")
        self.new["coverage"]["total"] = ["gap"]
        with self.assertRaisesRegex(ValueError, "coverage"):
            render(self.old, self.new, self.link, PNG)
