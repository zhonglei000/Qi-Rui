"""S2 解析器测试：提示符统计学习、边界、打码、契约 §5/§6 结构、性能预算。"""

import json
import os
import resource
import sys
import time
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from parse import build_review, parse_transcript                      # noqa: E402
from parse.prompt import analyse, learn_prompt                        # noqa: E402
from parse.transcript import boundary_mask, clean_line, redact        # noqa: E402

_FIXTURES = os.path.join(_HERE, "fixtures")
FLAG_ENUM = {"error_hint", "long", "empty"}
EVENT_KINDS = {"cmd", "out"}
PHASE_KINDS = {"inspect", "change"}
SESSION_KEYS = {"session", "prompt_template", "events", "gaps"}
META_KEYS = {"id", "source", "started", "hosts"}
REVIEW_KEYS = {"title", "timeline", "phases", "evidence", "changes", "unknowns", "stats"}

MINIMAL = (
    "[root@jumpbox ~]# df -h\n"
    "Filesystem      Size  Used Avail Use% Mounted on\n"
    "/dev/vda1        40G   38G  2.0G  95% /\n"
    "[root@jumpbox ~]# ss -lntp | grep 8080\n"
    'LISTEN 0 511 0.0.0.0:8080 users:(("nginx",pid=1,fd=6))\n'
    "[root@jumpbox ~]# systemctl restart nginx\n"
)


def load(name):
    with open(os.path.join(_FIXTURES, name), "r", encoding="utf-8", newline="") as handle:
        return handle.read()


def events_of(session, kind):
    return [event for event in session["events"] if event["kind"] == kind]


def cmd_texts(session):
    return [event["text"] for event in events_of(session, "cmd")]


def all_text(session):
    body = [event["text"] for event in session["events"]]
    body += [gap["text"] for gap in session["gaps"]]
    return "\n".join(body)


def find_cmds(session, needle):
    return [event for event in events_of(session, "cmd") if needle in event["text"]]


class SchemaChecks(object):
    """契约 §5 / §6 结构校验，供多个用例复用。"""

    def check_session(self, session, review):
        self.assertEqual(set(session), SESSION_KEYS)
        meta = session["session"]
        self.assertEqual(set(meta), META_KEYS)
        self.assertIsInstance(meta["id"], str)
        self.assertEqual(meta["source"], "paste")
        self.assertIsInstance(meta["hosts"], list)
        self.assertIsInstance(session["prompt_template"], str)
        self.assertIsInstance(session["events"], list)
        self.assertIsInstance(session["gaps"], list)

        seen_cmds = set()
        for event in session["events"]:
            self.assertIn(event["kind"], EVENT_KINDS)
            self.assertIsInstance(event["seq"], int)
            self.assertIsInstance(event["host"], str)
            self.assertIsInstance(event["text"], str)
            self.assertTrue(event["ts"] is None or isinstance(event["ts"], str))
            for flag in event.get("flags", []):
                self.assertIn(flag, FLAG_ENUM)
            if event["kind"] == "cmd":
                seen_cmds.add(event["seq"])
            else:
                self.assertIn(event["ref"], seen_cmds)
                self.assertLess(event["ref"], event["seq"])
                self.assertIsInstance(event["lines"], int)
                self.assertGreaterEqual(event["lines"], 1)
        for gap in session["gaps"]:
            self.assertEqual(set(gap), {"text", "reason"})
            self.assertEqual(gap["reason"], "no_prompt")
            self.assertLessEqual(len(gap["text"]), 300)

        self.assertEqual(set(review), REVIEW_KEYS)
        self.assertIsInstance(review["title"], str)
        for item in review["timeline"]:
            self.assertIn(item["seq"], seen_cmds)
            self.assertIsInstance(item["text"], str)
        for phase in review["phases"]:
            self.assertIn(phase["kind"], PHASE_KINDS)
            self.assertIsInstance(phase["label"], str)
            self.assertTrue(phase["seqs"])
            for seq in phase["seqs"]:
                self.assertIn(seq, seen_cmds)
        for item in review["evidence"]:
            self.assertIsInstance(item["why"], str)
            self.assertLessEqual(len(item["excerpt"]), 300)
        for item in review["changes"]:
            self.assertIn(item["seq"], seen_cmds)
        self.assertIsInstance(review["unknowns"], list)
        self.assertEqual(review["stats"], {
            "cmds": len(events_of(session, "cmd")),
            "outputs": len(events_of(session, "out")),
            "hosts": len(meta["hosts"]),
            "gaps": len(session["gaps"]),
        })


class PromptLearningTests(unittest.TestCase):
    """提示符必须统计学习：候选 -> 模板化 -> 按次数与分布打分。"""

    def test_six_required_prompt_forms(self):
        cases = [
            ("[root@web-01 ~]# df -h", "[<user>@<host> <path>]#", "df -h", "web-01"),
            ("root@10.0.3.21:~# uptime", "<user>@<host>:<path>#", "uptime", "10.0.3.21"),
            ("user@host:~$ ls", "<user>@<host>:<path>$", "ls", "host"),
            ("# ls -l", "#", "ls -l", None),
            ("PS C:\\Users\\x> dir", "PS <path>>", "dir", None),
            ("mysql> show databases;", "mysql>", "show databases;", None),
        ]
        for line, template, command, host in cases:
            with self.subTest(line=line):
                match = analyse(line)
                self.assertIsNotNone(match)
                self.assertEqual(match.template, template)
                self.assertEqual(match.cmd, command)
                self.assertEqual(match.host, host)

    def test_template_generalises_across_hosts_and_paths(self):
        lines = [
            "[root@web-01 ~]# df -h",
            "[root@web-01 /var/log]# du -sh .",
            "[root@web-02 ~]# uptime",
        ]
        model = learn_prompt(lines)
        self.assertEqual(model.template, "[<user>@<host> <path>]#")
        self.assertTrue(model.is_prompt("[root@web-99 ~]# whoami"))
        self.assertTrue(model.is_prompt("[root@web-99 /etc]# ls"))

    def test_main_template_by_frequency_not_by_fixed_regex(self):
        lines = ["[root@jumpbox ~]# df -h"] * 4 + ["user@host:~$ ls"] * 2
        self.assertEqual(learn_prompt(lines).template, "[<user>@<host> <path>]#")
        lines = ["user@host:~$ ls"] * 4 + ["[root@jumpbox ~]# df -h"] * 2
        self.assertEqual(learn_prompt(lines).template, "<user>@<host>:<path>$")
        lines = ["mysql> select 1;", "1", "mysql> show tables;", "Empty", "mysql> exit"]
        model = learn_prompt(lines)
        self.assertEqual(model.template, "mysql>")
        self.assertTrue(model.is_prompt("mysql> status;"))

    def test_output_lines_are_not_prompts(self):
        session = parse_transcript(load("ssh_disk_full.txt"))
        model = learn_prompt(session and [line for line in load("ssh_disk_full.txt").split("\n")])
        for line in ["Filesystem      Size  Used Avail Use% Mounted on",
                     "/dev/vda1        40G   38G  2.0G  95% /",
                     "du -sh /var/log/* 2>/dev/null",
                     "Harbor#2024",
                     "LISTEN 0 511 0.0.0.0:8080",
                     "-rw-r--r--. 1 root root 8.4G Nov  4 22:10 access.log"]:
            with self.subTest(line=line):
                self.assertIsNone(model.match(line))

    def test_bare_marker_needs_stronger_evidence(self):
        lines = ["[root@db-01 ~]# grep -i mem /etc/my.cnf"] * 4 + ["# Memory"]
        self.assertIsNone(learn_prompt(lines).match("# Memory"))


class CleaningTests(unittest.TestCase):
    def test_ansi_progress_pager_and_trailing_space(self):
        self.assertEqual(clean_line("\x1b[1;32mOK\x1b[0m"), "OK")
        self.assertEqual(clean_line("10%\r55%\r100%"), "100%")
        self.assertEqual(clean_line("Progress: 10%\rProgress: 100%\r"), "Progress: 100%")
        self.assertEqual(clean_line("foo  --More--  "), "foo")
        self.assertEqual(clean_line("x --More--(42%)"), "x")
        self.assertEqual(clean_line("last (END)"), "last")
        self.assertEqual(clean_line("trailing   "), "trailing")

    def test_windows_fixture_is_cleaned_end_to_end(self):
        session = parse_transcript(load("windows_ps.txt"))
        text = all_text(session)
        self.assertNotIn("\x1b", text)
        self.assertNotIn("--More--", text)
        self.assertNotIn("(END)", text)
        self.assertIn("WARNING: 建议以管理员身份运行 PowerShell", text)
        self.assertIn("Progress: 100%", text)
        self.assertNotIn("Progress: 55%", text)
        self.assertNotIn("Progress: 10%", text)

    def test_boundary_mask_heredoc_and_continuation(self):
        lines = ["[root@h ~]# cat > /tmp/x <<EOF", "line1", "line2", "EOF",
                 "[root@h ~]# echo hi", "[root@h ~]# a |", "  b", "[root@h ~]# echo done"]
        self.assertEqual(boundary_mask(lines), [0, 1, 1, 1, 0, 0, 0, 0])
        mask = boundary_mask(lines, learn_prompt(lines))
        self.assertEqual(mask, [0, 1, 1, 1, 0, 0, 2, 0])

    def test_heredoc_stays_one_command(self):
        session = parse_transcript(load("heredoc_mysql.txt"))
        heredoc = find_cmds(session, "tuning.cnf")
        self.assertEqual(len(heredoc), 1)
        body = heredoc[0]["text"]
        self.assertIn("innodb_buffer_pool_size=2G", body)
        self.assertTrue(body.rstrip().endswith("EOF"))
        self.assertNotIn("[mysqld]", cmd_texts(session))
        self.assertNotIn("max_connections=500", cmd_texts(session))


class RedactionTests(unittest.TestCase):
    def test_rules(self):
        self.assertEqual(redact("mysql -uroot -pPassw0rd -e x"), "mysql -uroot -p<REDACTED> -e x")
        self.assertEqual(redact("ssh -p3306 root@host"), "ssh -p3306 root@host")
        self.assertEqual(redact("app --password=Hunter2 --port 5432"), "app --password=<REDACTED> --port 5432")
        self.assertEqual(redact("Password: inline"), "Password: <REDACTED>")

    def test_password_prompt_redacts_next_line(self):
        out = redact("Enter password: \ns3cret-value\nwelcome")
        self.assertNotIn("s3cret-value", out)
        self.assertIn("<REDACTED>", out)
        self.assertIn("welcome", out)

    def test_secret_values(self):
        for raw in ["export GITHUB_TOKEN=ghp_deadbeef", "export DB_PASSWD=abc", "api_key: zzz"]:
            with self.subTest(raw=raw):
                out = redact(raw)
                self.assertNotIn(raw.split("=")[-1].split(":")[-1].strip(), out)
                self.assertIn("<REDACTED>", out)

    def test_fixture_plaintext_never_reaches_output(self):
        session = parse_transcript(load("heredoc_mysql.txt"))
        text = all_text(session)
        self.assertNotIn("S3cr3t!Pass", text)
        self.assertNotIn("abc123def456", text)
        self.assertIn("<REDACTED>", text)
        self.assertIn("mysql -uroot -p<REDACTED>", text)
        self.assertNotIn("S3cr3t!Pass", json.dumps(session, ensure_ascii=False))

        ssh_session = parse_transcript(load("ssh_disk_full.txt"))
        self.assertNotIn("Harbor#2024", all_text(ssh_session))
        self.assertIn("<REDACTED>", all_text(ssh_session))

    def test_scrambled_password_before_prompt_is_redacted_everywhere(self):
        # 粘贴顺序错乱：口令出现在 Password: 提示行之前
        text = ("[root@db-01 ~]# ssh root@10.0.3.21\n"
                "Hunter2Secret\n"
                "root@10.0.3.21's password:\n"
                "[root@10.0.3.21 ~]# uptime\n"
                " 22:14:03 up 1 day\n")
        session = parse_transcript(text)
        review = build_review(session)
        self.assertNotIn("Hunter2Secret", all_text(session))
        self.assertNotIn("Hunter2Secret", json.dumps(session, ensure_ascii=False))
        self.assertNotIn("Hunter2Secret", json.dumps(review, ensure_ascii=False))
        self.assertIn("<REDACTED>", all_text(session))
        self.assertEqual([c["text"] for c in events_of(session, "cmd")],
                         ["ssh root@10.0.3.21", "uptime"])

        # 无提示符前导段（gaps）里的口令同样必须打码
        gap_session = parse_transcript("GapHunter3\nroot@h's password:\n[root@h ~]# echo ok\n")
        self.assertTrue(gap_session["gaps"])
        self.assertNotIn("GapHunter3", gap_session["gaps"][0]["text"])
        self.assertNotIn("GapHunter3", json.dumps(gap_session, ensure_ascii=False))
        self.assertIn("<REDACTED>", gap_session["gaps"][0]["text"])

    def test_password_prompt_word_variants(self):
        for raw in ("Enter password: \nS1-secret\n",
                    "Enter passphrase for key '/root/.ssh/id_rsa':\nS2-secret\n",
                    "请输入密码：\nS3-secret\n"):
            with self.subTest(raw=raw):
                out = redact(raw)
                self.assertIn("<REDACTED>", out)
                self.assertNotIn("S1-secret", out)
                self.assertNotIn("S2-secret", out)
                self.assertNotIn("S3-secret", out)


class MinimalSampleTests(SchemaChecks, unittest.TestCase):
    """任务书验收 3：最小样例必须解析出 3 条命令、主机 jumpbox。"""

    def test_minimal_sample(self):
        session = parse_transcript(MINIMAL)
        review = build_review(session)
        self.check_session(session, review)
        self.assertEqual(session["prompt_template"], "[<user>@<host> <path>]#")
        self.assertEqual(session["session"]["hosts"], ["jumpbox"])
        cmds = events_of(session, "cmd")
        self.assertEqual(len(cmds), 3)
        self.assertEqual([c["text"] for c in cmds],
                         ["df -h", "ss -lntp | grep 8080", "systemctl restart nginx"])
        self.assertTrue(all(c["host"] == "jumpbox" for c in session["events"]))
        self.assertTrue(all(e["ts"] is None for e in session["events"]))
        self.assertIn("时间未知，按命令顺序还原", review["unknowns"])
        self.assertEqual(review["stats"], {"cmds": 3, "outputs": 2, "hosts": 1, "gaps": 0})
        self.assertEqual([c["cmd"] for c in review["changes"]], ["systemctl restart nginx"])
        self.assertIn("95%", review["evidence"][0]["excerpt"])


class FixtureTests(SchemaChecks, unittest.TestCase):
    def test_ssh_cross_host_stack(self):
        session = parse_transcript(load("ssh_disk_full.txt"))
        self.check_session(session, build_review(session))
        self.assertEqual(session["session"]["hosts"], ["jumpbox", "10.0.3.21"])
        ssh_cmd = find_cmds(session, "ssh root@10.0.3.21")[0]
        self.assertEqual(ssh_cmd["host"], "jumpbox")
        after = [e for e in events_of(session, "cmd") if e["seq"] > ssh_cmd["seq"]]
        self.assertEqual(after[0]["text"], "uptime")
        self.assertEqual(after[0]["host"], "10.0.3.21")
        last = events_of(session, "cmd")[-1]
        self.assertEqual(last["text"], "echo fixed")
        self.assertEqual(last["host"], "jumpbox")

    def test_failed_attempt_then_new_approach(self):
        session = parse_transcript(load("ssh_disk_full.txt"))
        restarts = find_cmds(session, "systemctl restart nginx")
        self.assertEqual(len(restarts), 2)
        first, second = restarts
        out = [e for e in events_of(session, "out") if e["ref"] == first["seq"]]
        self.assertIn("error_hint", out[0]["flags"])
        self.assertIn("Job for nginx.service failed", out[0]["text"])
        between = [e for e in events_of(session, "cmd")
                   if first["seq"] < e["seq"] < second["seq"]]
        self.assertTrue(any("du -sh" in e["text"] for e in between))
        self.assertTrue(any("rm -f" in e["text"] for e in between))
        self.assertIn("empty", second["flags"])

    def test_long_output_over_100_lines(self):
        session = parse_transcript(load("ssh_disk_full.txt"))
        longs = [e for e in events_of(session, "out") if "long" in e["flags"]]
        self.assertTrue(longs)
        self.assertGreater(longs[0]["lines"], 100)
        owner = [e for e in events_of(session, "cmd") if e["seq"] == longs[0]["ref"]][0]
        self.assertIn("du -sh", owner["text"])
        self.assertEqual(longs[0]["text"].count("\n") + 1, longs[0]["lines"])

    def test_no_timestamp_is_never_invented(self):
        for name in ("ssh_disk_full.txt", "heredoc_mysql.txt", "windows_ps.txt"):
            with self.subTest(fixture=name):
                session = parse_transcript(load(name))
                review = build_review(session)
                self.assertIsNone(session["session"]["started"])
                self.assertTrue(all(e["ts"] is None for e in session["events"]))
                self.assertIn("时间未知，按命令顺序还原", review["unknowns"])

    def test_nested_layers_su_and_container(self):
        session = parse_transcript(load("heredoc_mysql.txt"))
        hosts = session["session"]["hosts"]
        self.assertEqual(hosts, ["db-01", "db-01>su:postgres", "db-01>docker:redis"])
        psql = find_cmds(session, "psql -c")[0]
        self.assertEqual(psql["host"], "db-01>su:postgres")
        redis = find_cmds(session, "info memory")[0]
        self.assertEqual(redis["host"], "db-01>docker:redis")
        tail = events_of(session, "cmd")[-1]
        self.assertEqual(tail["host"], "db-01")
        self.assertNotIn("# Memory", cmd_texts(session))

    def test_windows_prompt_and_preamble_gap(self):
        session = parse_transcript(load("windows_ps.txt"))
        review = build_review(session)
        self.check_session(session, review)
        self.assertEqual(session["prompt_template"], "PS <path>>")
        self.assertEqual(len(session["gaps"]), 1)
        self.assertIn("Windows PowerShell", session["gaps"][0]["text"])
        self.assertEqual(events_of(session, "cmd")[0]["text"], "ipconfig /all")
        started = [e for e in events_of(session, "out") if "The MySQL80 service was started" in e["text"]]
        self.assertTrue(started)
        self.assertIn("权限不足", review["title"])

    def test_review_evidence_is_diagnostic(self):
        session = parse_transcript(load("ssh_disk_full.txt"))
        review = build_review(session)
        self.assertTrue(review["title"].startswith("疑似："))
        joined = " ".join(item["excerpt"] for item in review["evidence"])
        self.assertIn("No space left on device", joined)
        self.assertIn("100%", joined)
        seqs = {item["seq"] for item in review["evidence"]}
        self.assertTrue(seqs.issubset({e["seq"] for e in events_of(session, "out")}))


class RobustnessTests(SchemaChecks, unittest.TestCase):
    def test_empty_and_garbage_input(self):
        for text in ("", None, "\n\n\n", "随便一段没有提示符的文本\n第二行"):
            with self.subTest(text=repr(text)):
                session = parse_transcript(text)
                review = build_review(session)
                self.check_session(session, review)
                self.assertEqual(events_of(session, "cmd"), [])
        review = build_review({})
        self.assertEqual(set(review), REVIEW_KEYS)
        self.assertEqual(review["stats"]["cmds"], 0)

    def test_timestamps_are_used_when_present(self):
        text = ("2026-11-04 22:10:01 [root@h1 ~]# uptime\n"
                " 22:10:01 up 1 day\n"
                "[2026-11-04 22:10:05] [root@h1 ~]# df -h\n"
                "/dev/vda1 40G 12G 26G 32% /\n")
        session = parse_transcript(text)
        self.assertEqual(session["session"]["started"], "2026-11-04T22:10:01")
        cmds = events_of(session, "cmd")
        self.assertEqual([c["ts"] for c in cmds], ["2026-11-04T22:10:01", "2026-11-04T22:10:05"])
        self.assertEqual([c["text"] for c in cmds], ["uptime", "df -h"])
        self.assertTrue(session["session"]["id"].startswith("2026-11-04-"))
        self.assertNotIn("时间未知，按命令顺序还原", build_review(session)["unknowns"])

    def test_continuation_command_is_joined(self):
        text = ("[root@h ~]# ss -lntp |\n"
                "grep 8080\n"
                "LISTEN 0 511 0.0.0.0:8080\n"
                "[root@h ~]# echo ok\n")
        session = parse_transcript(text)
        self.assertEqual(events_of(session, "cmd")[0]["text"], "ss -lntp |\ngrep 8080")


class PerformanceTests(unittest.TestCase):
    def synthetic(self, total=5000):
        rows = []
        i = 0
        while len(rows) < total:
            host = "web-%02d" % (i % 7)
            rows.append("[root@%s ~]# df -h /var/log/app%04d" % (host, i))
            rows.append("Filesystem      Size  Used Avail Use% Mounted on")
            rows.append("/dev/vdb1       100G   51G   49G %2d%% /var" % (50 + i % 50))
            rows.append("[root@%s ~]# tail -n 2 /var/log/app%04d.log" % (host, i))
            rows.append("2026-11-04 22:14:03 INFO request ok name=svc%d" % i)
            rows.append("2026-11-04 22:14:04 WARN slow query 812ms name=svc%d" % i)
            i += 1
        return "\n".join(rows[:total])

    def test_5000_lines_within_budget(self):
        text = self.synthetic(5000)
        self.assertEqual(len(text.split("\n")), 5000)
        started = time.time()
        session = parse_transcript(text)
        elapsed = time.time() - started
        peak_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0
        print("\n[perf] 5000 lines: %.3fs, peak RSS %.1f MB, cmds=%d outs=%d" % (
            elapsed, peak_mb, len(events_of(session, "cmd")), len(events_of(session, "out"))))
        self.assertLess(elapsed, 1.5)
        self.assertLess(peak_mb, 50.0)
        self.assertGreater(len(events_of(session, "cmd")), 1000)
        self.assertEqual(session["prompt_template"], "[<user>@<host> <path>]#")


if __name__ == "__main__":
    unittest.main()
