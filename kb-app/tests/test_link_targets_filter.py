"""U-04 回归：link_targets 只认笔记名，矩阵下标/纯数字/逗号标题不算链接。"""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from server import store  # noqa: E402,F401  （先加载 store，避免 store_links 的循环 import）
from server.store_links import link_targets  # noqa: E402


class LinkTargetsFilterCase(unittest.TestCase):
    def test_matrix_subscript_skipped(self):
        body = "如果 ② 算成了 [[0.07, 0.10]]（1×2），形状就已经在报警了。"
        self.assertEqual(link_targets(body), [])

    def test_pure_number_date_and_rule_skipped(self):
        body = "[[1]] [[2026-12-05]] [[3.14]] [[---]] [[__]]"
        self.assertEqual(link_targets(body), [])

    def test_comma_targets_skipped(self):
        self.assertEqual(link_targets("[[foo, bar]]"), [])
        self.assertEqual(link_targets("[[标题，副标题]]"), [])

    def test_chinese_title_kept(self):
        self.assertEqual(link_targets("见 [[正常标题]] 与 [[磁盘 inode 打满排查]]"),
                         ["正常标题", "磁盘 inode 打满排查"])

    def test_english_title_kept(self):
        self.assertEqual(link_targets("参见 [[k8s-rollout]] 与 [[P1-Etcd-4]]"),
                         ["k8s-rollout", "P1-Etcd-4"])

    def test_alias_and_anchor_unchanged(self):
        self.assertEqual(link_targets("[[目标|别名]] [[另一目标#锚点]] [[k8s-rollout#回滚|步骤]]"),
                         ["目标", "另一目标", "k8s-rollout"])

    def test_mixed_line_regression(self):
        body = "见 [[正常标题]] 与 [[0.07, 0.10]] 与 [[k8s-rollout]]"
        self.assertEqual(link_targets(body), ["正常标题", "k8s-rollout"])


if __name__ == "__main__":
    unittest.main()
