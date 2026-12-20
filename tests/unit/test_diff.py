import unittest

from crv.diff import DiffError, parse, parse_raw
from tests.gitrepo import Repo, lines


class DiffTest(unittest.TestCase):
    def setUp(self):
        self.r = Repo()

    def tearDown(self):
        self.r.close()

    def by_path(self, files):
        return {f.path: f for f in files}

    def test_sandbox_fixture_shapes(self):
        """The same shapes the S5 sandbox spike posted against: two hunks, a rename with an edit."""
        self.r.write("src/a.rb", lines(20))
        self.r.write("src/old_name.rb", lines(10, "old"))
        base = self.r.commit()
        self.r.write("src/a.rb", lines(20).replace("line 5\n", "line 5 changed\n").replace("line 15\n", "line 15 changed\n"))
        (self.r.root / "src/old_name.rb").rename(self.r.root / "src/new_name.rb")
        self.r.write("src/new_name.rb", lines(10, "old").replace("old 3\n", "new 3 changed\n"))
        head = self.r.commit()
        f = self.by_path(self.r.diff(base, head))
        a = f["src/a.rb"]
        self.assertEqual(a.status, "modified")
        self.assertEqual(len(a.hunks), 2)
        self.assertEqual((a.additions, a.deletions), (2, 2))
        self.assertTrue(a.can_anchor(5))        # changed line
        self.assertTrue(a.can_anchor(7))        # context line
        self.assertFalse(a.can_anchor(10))      # outside every hunk: GitHub said 422 (S5 T2)
        self.assertFalse(a.can_anchor(999))     # past EOF (S5 T3)
        self.assertTrue(a.can_anchor(16, start_line=14))
        self.assertFalse(a.can_anchor(15, start_line=5))   # range across two hunks
        self.assertFalse(a.can_anchor(5, start_line=7))    # reversed range
        n = f["src/new_name.rb"]
        self.assertEqual((n.status, n.old_path), ("renamed", "src/old_name.rb"))
        self.assertTrue(n.can_anchor(3))
        self.assertNotIn("README.md", f)        # a file not in the diff (S5 T4)

    def test_added_deleted_binary_mode_symlink(self):
        self.r.write("gone.rb", "x\n")
        self.r.write("run.sh", "echo\n")
        base = self.r.commit()
        (self.r.root / "gone.rb").unlink()
        self.r.write("new.rb", lines(3))
        self.r.write("img.png", b"\x89PNG\r\n\x1a\n\x00\x00\x00binary")
        self.r.write("run.sh", "echo\n", mode=0o755)
        (self.r.root / "link").symlink_to("new.rb")
        f = self.by_path(self.r.diff(base, self.r.commit()))
        self.assertEqual(f["gone.rb"].status, "deleted")
        self.assertFalse(f["gone.rb"].can_anchor(1))
        self.assertEqual((f["new.rb"].status, f["new.rb"].additions), ("added", 3))
        self.assertTrue(f["new.rb"].can_anchor(3, start_line=1))
        self.assertTrue(f["img.png"].binary)
        self.assertFalse(f["img.png"].can_anchor(1))
        self.assertEqual((f["run.sh"].status, f["run.sh"].hunks, f["run.sh"].new_mode), ("modified", [], "100755"))
        self.assertTrue(f["link"].symlink)

    def test_hostile_content_and_paths(self):
        self.r.write("x.txt", "a\n")
        base = self.r.commit()
        tricky = "+++ b/evil\n--- a/evil\ndiff --git a/evil b/evil\n@@ -1 +1 @@\n\\ No newline\n"
        self.r.write("x.txt", "a\n" + tricky)
        self.r.write('we ird/"q"\t$(touch pwn).rb', "y\n")
        self.r.write("ünï.rb", "z")  # no trailing newline
        f = self.by_path(self.r.diff(base, self.r.commit()))
        self.assertEqual(f["x.txt"].additions, 5)
        self.assertEqual(f["x.txt"].hunks[0].right_lines, [1, 2, 3, 4, 5, 6])
        self.assertIn('we ird/"q"\t$(touch pwn).rb', f)
        self.assertTrue(f["ünï.rb"].can_anchor(1))
        self.assertEqual(len(f), 3)

    def test_many_hunks_line_numbers(self):
        self.r.write("big.rb", lines(200))
        base = self.r.commit()
        text = lines(200).replace("line 50\n", "").replace("line 120\n", "line 120\nINSERTED\n")
        self.r.write("big.rb", text)
        big = self.r.diff(base, self.r.commit())[0]
        self.assertEqual(len(big.hunks), 2)
        self.assertEqual(big.hunks[0].right_lines, list(range(47, 53)))   # 3 context each side of the deletion
        self.assertTrue(big.can_anchor(120))                               # "INSERTED" is new line 120
        self.assertEqual(big.hunks[1].right_lines, list(range(117, 124)))  # old 120 is new 119 after the deletion

    def test_rejects_malformed_input(self):
        with self.assertRaises(DiffError):
            parse_raw(b"garbage\0")
        with self.assertRaises(DiffError):
            parse(b":100644 100644 a b M\0x\0", b"")                     # count mismatch
        with self.assertRaises(DiffError):
            parse(b":100644 100644 a b M\0x\0", b"diff --git a/x b/x\n@@ -1,2 +1,2 @@\n a\n")  # short hunk
        with self.assertRaises(DiffError):
            parse(b":100644 100644 a b M\0x\0", b"diff --git a/x b/x\n@@ -1 +1 @@\n a\n+b\n")  # long hunk
        with self.assertRaises(DiffError):
            parse(b":100644 100644 a b C75\0x\0y\0", b"")                # copies are never enabled
        with self.assertRaises(DiffError):
            parse_raw(b":100644 100644 a b M\0\xff\xfe\0")              # non-UTF-8 path


if __name__ == "__main__":
    unittest.main()
