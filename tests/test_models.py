import unittest

from denn_computer_use.errors import DennError, ErrorCode
from denn_computer_use.models import (
    Action,
    Node,
    Snapshot,
    Surface,
    format_ref,
    parse_ref,
)


class RefTests(unittest.TestCase):
    def test_bare_ref(self):
        self.assertEqual(parse_ref("e12"), (None, "e12"))

    def test_qualified_ref(self):
        self.assertEqual(parse_ref("@s1a2b3c4d:e8"), ("s1a2b3c4d", "e8"))

    def test_malformed_refs(self):
        for bad in ("", "@", ":", "@s1", "@s1:", "e 1", "e:1", "e-1"):
            with self.assertRaises(DennError) as ctx:
                parse_ref(bad)
            self.assertEqual(ctx.exception.code, ErrorCode.INVALID_ARGS)

    def test_format_ref(self):
        self.assertEqual(format_ref("s1a2b3c4d", "e8"), "@s1a2b3c4d:e8")


class SnapshotTests(unittest.TestCase):
    def _snap(self, **kwargs):
        nodes = kwargs.pop("nodes", ())
        return Snapshot(snapshot_id="s1", surface=Surface.FAKE, nodes=nodes, **kwargs)

    def test_find_ref_scope(self):
        snap = self._snap(nodes=(Node(ref="e1", role="button", name="OK"),))
        self.assertIsNotNone(snap.find_ref("e1"))
        self.assertIsNotNone(snap.find_ref("@s1:e1"))
        self.assertIsNone(snap.find_ref("@s2:e1"))

    def test_tree_lines(self):
        snap = self._snap(nodes=(
            Node(ref="e1", role="window", name="W", depth=0),
            Node(ref="e2", role="button", name="OK", parent="e1", depth=1, actions=("click",)),
        ))
        lines = snap.tree_lines()
        self.assertEqual(len(lines), 2)
        self.assertIn('[e2] button "OK" actions=click', lines[1])

    def test_diff_changed_added_removed(self):
        before = self._snap(nodes=(
            Node(ref="e1", role="edit", name="Note", value="", key="edit"),
            Node(ref="e2", role="text", name="Ready", key="status"),
        ))
        after = Snapshot(snapshot_id="s2", surface=Surface.FAKE, nodes=(
            Node(ref="e1", role="edit", name="Note", value="hi", key="edit"),
            Node(ref="e3", role="button", name="Save", key="save"),
        ))
        diff = before.diff(after)
        self.assertFalse(diff.is_empty)
        self.assertEqual([c.key for c in diff.changed], ["edit"])
        self.assertEqual(diff.changed[0].fields["value"], ("", "hi"))
        self.assertEqual([n.key for n in diff.added], ["save"])
        self.assertEqual([n.key for n in diff.removed], ["status"])
        self.assertIn("+1 -1 ~1", diff.summary())

    def test_diff_empty(self):
        snap = self._snap(nodes=(Node(ref="e1", role="window", name="W"),))
        self.assertTrue(snap.diff(snap).is_empty)
        self.assertEqual(snap.diff(snap).summary(), "no change")

    def test_roundtrip_dict(self):
        snap = self._snap(
            nodes=(Node(ref="e1", role="window", name="W", bounds=(1, 2, 3, 4)),),
            app="Demo",
            window_id="w1",
        )
        again = Snapshot.from_dict(snap.to_dict())
        self.assertEqual(again.snapshot_id, "s1")
        self.assertEqual(again.surface, Surface.FAKE)
        self.assertEqual(again.nodes[0].name, "W")
        self.assertEqual(again.nodes[0].bounds, (1, 2, 3, 4))


class ActionTests(unittest.TestCase):
    def test_from_dict(self):
        action = Action.from_dict({"kind": "click", "ref": "e3"})
        self.assertEqual((action.kind, action.ref, action.text), ("click", "e3", None))
        wait = Action.from_dict({"kind": "wait", "ms": 10})
        self.assertEqual(wait.args, {"ms": 10})

    def test_unknown_kind(self):
        with self.assertRaises(DennError) as ctx:
            Action(kind="teleport")
        self.assertEqual(ctx.exception.code, ErrorCode.INVALID_ARGS)

    def test_to_dict_merges_args(self):
        self.assertEqual(
            Action(kind="scroll", args={"direction": "down"}).to_dict(),
            {"kind": "scroll", "direction": "down"},
        )


if __name__ == "__main__":
    unittest.main()