"""Independent audit acceptance and rejection checks. Run from the project root."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from tools.verify import read_input, verify
from tools.replay_check import check_lengths


def report(example, *args):
    cmd = ["node", "cli.mjs", f"examples/{example}.txt", "--json", *map(str, args)]
    return json.loads(subprocess.check_output(cmd, encoding="utf8"))


def repeated(example, *args):
    pages = Path(f"examples/{example}.txt").read_text(encoding="utf8").split()
    raw = " ".join(p for p in pages for _ in range(2))
    cmd = ["node", "cli.mjs", "-", "--json", *map(str, args)]
    return json.loads(subprocess.check_output(cmd, input=raw, text=True))


class CertificateChecks(unittest.TestCase):
    def test_guided_subsequence_and_probe_costs(self):
        data = repeated("classic")
        self.assertTrue(verify(data)[1])
        # Same page, same replay, but the second position was not in
        # the initial set of prefix misses. The greedy phase cannot use it.
        data["evidence"]["positions"][0] = 2
        data["evidence"]["greedy"]["positions"][0] = 2
        with self.assertRaisesRegex(ValueError, "删除起点之外"):
            verify(data)
        for params, change, why in [
                (["classic"], {"references": 100}, "重放总量"),
                (["restore", "--limit", 0, "--search", 0], {"limit": 2_000_000}, "试删余额"),
                (["restore"], {"references": 200}, "重放总量")]:
            with self.subTest(params=params):
                data = repeated(*params)
                data["evidence"]["stats"].update(change)
                with self.assertRaisesRegex(ValueError, why):
                    verify(data)

    def test_longer_than_twenty(self):
        # A false claim about 32 positions used to pass the structural
        # review, even though --require-shortest returned unconfirmed.
        data = repeated("restore", "--search", 0)
        notes, proved = verify(data)
        self.assertFalse(proved)
        self.assertIn("最短为 12 项", notes[-1])
        e = data["evidence"]
        e["floor"], e["status"] = 15, "exact"
        e["search"].update(stop="closed", limit=250000, indexed=16, regions=1,
                           states=12233, plans=68, bindings=6341)
        with self.assertRaisesRegex(ValueError, "独立枚举"):
            verify(data)
        d = repeated("crossing", "--compare")
        notes, proved = verify(d)
        self.assertTrue(proved)
        self.assertIn("恰好多 3 项", notes[-1])
        self.assertIn("18 个连续段", " ".join(notes))
        self.assertIn("最短为 15 项", " ".join(notes))
        d = repeated("crossing", "--compare", "--search", 0)
        notes, proved = verify(d)
        self.assertFalse(proved)
        self.assertIn("独立核验可知应多留 3 项", notes[-1])

    def test_whole_length_cutoff(self):
        # 18 runs, three pinned items. At k=12 there are C(15,9)=5005
        # choices. Running one unit short must not exclude that layer.
        d = repeated("crossing", "--keep-crossing")
        args = d["pages"], 3, 4, d["evidence"]["event"], 12, 15
        self.assertEqual(check_lengths(*args, limit=12*5005-1), (12, 15, 18, 0))
        self.assertEqual(check_lengths(*args, limit=12*5005), (13, 15, 18, 5005))
        self.assertEqual(check_lengths(*args), (15, 15, 18, 5005+3003+1365))

    def test_twenty_run_limit(self):
        # Row 4977 of the repetition audit. A 2,000,000-item cutoff
        # finished length 12 but did not cover all 20-run inputs.
        pages = [ord(p) for p in "abcdaefaghafcfadicib" for _ in range(2)]
        self.assertEqual(check_lengths(pages, 3, 4, None, 12, 17, 2_000_000),
                         (13, 17, 20, 125970))
        self.assertEqual(check_lengths(pages, 3, 4, None, 12, 17), (17, 17, 20, 262599))
        # Appending three distinct new pages preserves the true minimum.
        # The verifier cannot afford the first layer and must say so.
        self.assertEqual(check_lengths(pages + [1, 2, 3], 3, 4, None, 12, 17),
                         (12, 17, 23, 0))

    def test_evidence_grades(self):
        for example in ["classic", "restore", "trap", "two-turns"]:
            data = report(example)
            with self.subTest(example=example):
                self.assertTrue(verify(data, read_input(Path(f"examples/{example}.txt")))[1])
        self.assertFalse(verify(report("tie"))[1])
        self.assertFalse(verify(report("restore", "--limit", 0, "--search", 0))[1])
        self.assertTrue(verify(report("matrix", "--max", 24))[1])
        self.assertFalse(verify(report("budget", "--pair", 48, 70))[1])
        self.assertTrue(verify(report("budget", "--pair", 48, 70, "--search", 2_000_000))[1])

    def test_wrong_source_or_tampered_field(self):
        data = report("restore")
        with self.assertRaisesRegex(ValueError, "原文件"):
            verify(data, read_input(Path("examples/classic.txt")))
        attacks = [
            (("pages", 0), True), (("length",), 16.0), (("fifo", 2), 0),
            (("lru", 3), 42), (("pairs",), []), (("a",), -1), (("firstCross",), 1),
            (("explanation", "crossing", "eviction"), 11),
            (("evidence", "positions", 1), 2), (("evidence", "positions", 11), 17),
            (("evidence", "pages", 0), 7), (("evidence", "small"), 4),
            (("evidence", "delta"), True), (("evidence", "floor"), 13),
            (("evidence", "status"), "exact"), (("evidence", "greedy", "status"), "bound"),
            (("evidence", "stats", "checked"), 16), (("evidence", "search", "limit"), 0),
        ]
        for path, value in attacks:
            with self.subTest(path=path):
                d = copy.deepcopy(data)
                target = d
                for field in path[:-1]:
                    target = target[field]
                target[path[-1]] = value
                with self.assertRaises(ValueError):
                    verify(d)

    def test_false_irreducibility(self):
        d = report("trap")
        e = d["evidence"]
        e["greedy"]["positions"] = list(range(1, 18))
        e["stats"].update(seedLength=17, checked=17)
        e["search"]["upper"] = 17
        with self.assertRaisesRegex(ValueError, "实际可以删除"):
            verify(d)

    def test_consistent_but_false_shortest(self):
        d = report("restore", "--search", 0)
        e = d["evidence"]
        # A locally irreducible answer is relabeled as a completed proof.
        e["floor"], e["status"] = 15, "exact"
        e["search"].update(stop="closed", limit=250000, indexed=16, regions=1,
                           states=12233, plans=68, bindings=6341)
        with self.assertRaisesRegex(ValueError, "穷举真值"):
            verify(d)

    def test_process_exit_status(self):
        cmd = [sys.executable, "tools/verify.py", "-", "--require-shortest"]
        base = json.dumps(report("classic"))
        env = {**os.environ, "PYTHONIOENCODING": "cp1252"}  # as on Windows
        for source, code in [("{}", 1), ("[", 1), ('{"length":0,'+base[1:], 1),
                             ('{"extra":NaN,'+base[1:], 1), (json.dumps(report("tie")), 2),
                             (json.dumps(report("restore")), 0)]:
            with self.subTest(code=code):
                task = subprocess.run(cmd, input=source, capture_output=True, encoding="utf8", env=env)
                self.assertEqual(task.returncode, code, task.stderr)
                self.assertNotIn("Traceback", task.stderr)

    def test_original_syntax(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "input.txt"
            file.write_bytes(("\ufeff0\r\n，" + "0"*5000 + "1\u2002 4294967295").encode())
            self.assertEqual(read_input(file), [0, 1, 4294967295])
            for bad in ["0\x851", "1\x1c0", "1,，2", "1，", "-1", "1e1", "4294967296",
                        "0" * 2_000_001, "1 " * 100_001]:
                file.write_bytes(bad.encode())
                with self.assertRaises(ValueError):
                    read_input(file)

    def test_pinned_events_and_unchanged_total(self):
        d = report("crossing", "--keep-crossing")
        notes, passed = verify(d)
        self.assertTrue(passed)
        self.assertIn("最短 15 项，最短解 2 个", " ".join(notes))
        changed = report("crossing")
        changed["goal"] = "crossing"
        with self.assertRaisesRegex(ValueError, "未保留"):
            verify(changed)
        d["evidence"]["event"]["eviction"] += 1
        with self.assertRaisesRegex(ValueError, "事件原位"):
            verify(d)
        same_size = report("matrix", "--max", 24)
        same_size["goal"] = "crossing"
        with self.assertRaisesRegex(ValueError, "未保留"):
            verify(same_size)
        self.assertTrue(verify(report("matrix", "--max", 24, "--keep-crossing"))[1])

    def test_asynchronous_loads(self):
        for word in ("abcdeabcfagbhcafa", "abcdeafcdbgbchdigb"):
            # Duplicated visits push the source over 20 steps, so the audit
            # must distinguish agreement with a theorem from enumeration.
            text = " ".join(str(ord(p)-97) for p in word for _ in range(3))
            cmd = ["node", "cli.mjs", "-", "--json", "--pair", "4", "5",
                   "--keep-crossing", "--search", "0", "--limit", "0"]
            d = json.loads(subprocess.check_output(cmd, input=text, text=True))
            notes, proved = verify(d)
            self.assertTrue(proved)
            self.assertIn("docs/loads.md", notes[-1])
            self.assertEqual(d["evidence"]["search"]["lower"], len(word))
            d["evidence"]["search"]["lower"] -= 1
            with self.assertRaisesRegex(ValueError, "搜索区间"):
                verify(d)

    def test_positional_bound_and_revisit_accounting(self):
        # A late small reload at step 17. Only four other names between
        # loads and the evicting page is fresh, so L+3 is impossible.
        text = "0 1 2 3 4 5 0 1 2 6 7 0 1 2 11 12 0 6 13 0"
        cmd = ["node", "cli.mjs", "-", "--json", "--pair", "5", "6", "--keep-crossing"]
        d = json.loads(subprocess.check_output(cmd, input=text, text=True))
        self.assertEqual(d["evidence"]["search"]["lower"], 20)
        notes, proved = verify(d)
        self.assertTrue(proved)
        self.assertIn("最短 20 项，最短解 1 个", " ".join(notes))
        d["evidence"]["search"]["lower"] = 19
        with self.assertRaisesRegex(ValueError, "搜索区间"):
            verify(d)

        d = report("matrix", "--max", 24, "--keep-crossing")
        search = d["evidence"]["search"]
        self.assertEqual(search["anchors"], 1)
        for patch in ({"anchors": 0}, {"anchors": 2}, {"anchorOps": 0},
                      {"anchorOps": search["bindings"] + 1}, {"regions": 0},
                      {"indexed": 1}, {"bindings": 0}, {"limit": 2}):
            with self.subTest(patch=patch):
                x = copy.deepcopy(d)
                x["evidence"]["search"].update(patch)
                with self.assertRaises(ValueError):
                    verify(x)

    def test_contradictory_statistics(self):
        d = report("restore")
        for patch in ({"anchors": 1, "anchorOps": 1}, {"anchorOps": 1},
                      {"indexed": 0}, {"regions": 0}, {"plans": 0},
                      {"plans": 0, "states": 0, "bindings": 0}):
            with self.subTest(patch=patch):
                x = copy.deepcopy(d)
                x["evidence"]["search"].update(patch)
                with self.assertRaises(ValueError):
                    verify(x)

    def test_overlap_certificate(self):
        for mode in [[], ["--keep-crossing"]]:
            d = report("interval", "--max", 9, "--limit", 0, "--search", 0, *mode)
            notes, proved = verify(d)
            self.assertTrue(proved)
            self.assertIn("docs/interval.md", notes[-1])
            search = d["evidence"]["search"]
            self.assertEqual(search["overlap"], 6)
            for bad in [None, 0, 5, 7, 6.0]:
                search["overlap"] = bad
                with self.assertRaisesRegex(ValueError, "配对区间"):
                    verify(d)

    def test_comparison_and_small_replay_budget(self):
        self.assertFalse(verify(report("tie", "--compare"))[1])
        data = report("crossing", "--compare")
        notes, passed = verify(data)
        self.assertTrue(passed)
        self.assertIn("恰好多 3 项", notes[-1])
        data = report("crossing", "--compare", "--limit", 17, "--search", 0)
        self.assertEqual([v["references"] for v in data["comparison"]["attempts"]], [13, 13])
        self.assertEqual([v["minimum"] for v in data["comparison"]["skipped"]], [62, 62])
        notes, passed = verify(data)
        self.assertFalse(passed)
        self.assertIn("穷举可知应多留 3 项", notes[-1])

    def test_comparison_rejects_changed_proof_and_unsupported_attribution(self):
        data = report("transpose", "--compare", "--max", 32)
        notes, passed = verify(data, read_input(Path("examples/transpose.txt")))
        self.assertTrue(passed)
        self.assertIn("恰好多 11 项", notes[-1])
        for path, value in [
                (("gap", "lower"), 54), (("gap", "distinct"), 8), (("gap", "width"), 9),
                (("gap", "bridges"), 8), (("gap", "earliest"), 1249), (("gap", "room"), 23),
                (("operations",), 0), (("operations",), 250001), (("attempts",), []),
                (("attempts", 0, "positions", 0), 0), (("attempts", 0, "references"), 1),
                (("bestFixed", "source"), "crossing"), (("bestFree", "fixed"), True),
                (("bestFixed", "event", "eviction"), 1583), (("bestFixed", "small"), 49),
                (("shared", "fixed", "upper"), 179), (("final", "free", "floor"), 43),
                (("final", "extra", 0), 10), (("final", "extra", 1), 11.0)]:
            with self.subTest(path=path):
                changed = copy.deepcopy(data)
                item = changed["comparison"]
                for key in path[:-1]:
                    item = item[key]
                item[path[-1]] = value
                with self.assertRaises(ValueError):
                    verify(changed)

    def test_extra_chain_order_and_same_input(self):
        # With no search budget the initial solutions are both open.
        data = report("transpose", "--max", 32, "--compare", "--limit", 130, "--search", 0)
        self.assertFalse(verify(data)[1])
        bad = copy.deepcopy(data)
        bad["comparison"]["attempts"].reverse()
        with self.assertRaisesRegex(ValueError, "额外候选顺序"):
            verify(bad)
        bad = copy.deepcopy(data)
        bad["comparison"]["attempts"][0]["references"] = 131
        with self.assertRaisesRegex(ValueError, "额外试删重放量"):
            verify(bad)
        data["fixed"] = report("matrix", "--max", 24, "--keep-crossing")
        with self.assertRaisesRegex(ValueError, "原文件"):
            verify(data)

    def test_joint_deletion_and_arithmetic_skips(self):
        data = report("joint", "--compare", "--search", 0)
        self.assertTrue(verify(data)[1])
        c = data["comparison"]
        self.assertEqual(c["local"]["improvements"], 1)
        self.assertEqual(c["local"]["cuts"], [[1, 6]])
        self.assertEqual(c["bestFree"]["source"], "local")
        for name, val in [("passes", 0), ("references", 0), ("limit", 250001),
                          ("improvements", 2), ("exhausted", True),
                          ("cuts", [[1, 6, 8]]), ("cuts", [[1, 8]]), ("cuts", [[6, 1]])]:
            with self.subTest(name=name):
                wrong = copy.deepcopy(data)
                wrong["comparison"]["local"][name] = val
                with self.assertRaises(ValueError):
                    verify(wrong)
        limited = report("transpose", "--max", 32, "--compare", "--limit", 130, "--search", 0)
        limited["comparison"]["skipped"][0]["minimum"] += 1
        with self.assertRaisesRegex(ValueError, "跳过的逐项试验"):
            verify(limited)

    def test_direct_search(self):
        word = "abcdefaghciajcdgcei"
        text = " ".join(str(ord(p)-97) for p in word)
        cmd = ["node", "cli.mjs", "-", "--json", "--pair", "5", "6", "--limit", "0"]
        d = json.loads(subprocess.check_output(cmd, input=text, text=True))
        search = d["evidence"]["search"]
        self.assertEqual(search["stop"], "found")
        self.assertEqual(search["direct"], search["states"])
        self.assertEqual(search["plans"], 0)
        self.assertTrue(verify(d)[1])
        for patch in ({"direct": 0}, {"direct": search["states"]+1}, {"plans": 1}):
            x = copy.deepcopy(d)
            x["evidence"]["search"].update(patch)
            with self.assertRaises(ValueError):
                verify(x)


if __name__ == "__main__":
    unittest.main()
