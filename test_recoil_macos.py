"""python3 -m unittest. Uses small temporary git repositories and no network."""
import contextlib
import gzip
import hashlib
import importlib.util
import io
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock
from importlib.machinery import SourceFileLoader

loader = SourceFileLoader("recoil_macos", str(pathlib.Path(__file__).with_name("recoil-macos")))
rm = importlib.util.module_from_spec(importlib.util.spec_from_loader("recoil_macos", loader))
loader.exec_module(rm)

UP, FORK = "up/Engine", "me/Engine"
CFG = dict(upstream=UP, fork=FORK, retired=["2026.07.04"])


class Versions(unittest.TestCase):
	def test_rules(self):
		for version, rule, want in (
				("2026.09.03", "", False), ("2026.09.03", "2026.09.03", True), ("2026.09.03", "<=2026.09.03", True),
				("2026.11.08", "<=2026.09.03", False), ("2026.11.08", "2026.07.04, >2026.09.03", True),
				("integration", ">=2026.01.01", False), ("integration", "integration", True),
				("2026.09.03", "releases", True), ("integration", "releases", False), ("integration", "releases, integration", True)):
			self.assertEqual(rm.excluded(version, rule), want, (version, rule))
		with self.assertRaises(rm.Stop):
			rm.excluded("2026.09.03", "old ones")

	def test_parse_pull(self):
		self.assertEqual(rm.parse_pull("12", CFG), (UP, 12))
		self.assertEqual(rm.parse_pull("#12", CFG), (UP, 12))
		self.assertEqual(rm.parse_pull("https://github.com/me/Engine/pull/3#issuecomment-1", CFG), (FORK, 3))
		self.assertEqual(rm.parse_pull("me/Engine#3", CFG), (FORK, 3))
		for bad in ("other/Engine#3", "hello"):
			with self.assertRaises(rm.Stop):
				rm.parse_pull(bad, CFG)


class Config(unittest.TestCase):
	def test_nothing_in_it_is_about_one_machine(self):
		text = pathlib.Path(__file__).with_name("config.toml").read_text()
		self.assertNotRegex(text, r'"[~/]')


class SavedList(unittest.TestCase):
	def test_same_after_saving_and_loading(self):
		it = rm.Item(UP, 5, title='Fix "c" | d', decision="Accepted", rank=2.5, not_for="<=2026.09.03", needs="#3, #4", only="abcdef1, abcdef2")
		it.state, it.merge, it.base, it.head, it.author, it.created = "MERGED", "a" * 40, "master", "b" * 40, "ann", 1_700_000_000
		with tempfile.TemporaryDirectory() as tmp:
			path = pathlib.Path(tmp) / "pulls.json"
			with self.assertRaisesRegex(rm.Stop, "missing"):
				rm.load_pulls(path)
			rm.save_pulls([it, rm.Item(FORK, 1)], path)
			items, _ = rm.load_pulls(path)
		for a, b in zip(items, [rm.Item(FORK, 1), it], strict=True):
			self.assertEqual(vars(a), vars(b))


class WithoutGh(unittest.TestCase):
	def test_clones_over_https_and_says_what_is_missing(self):
		with mock.patch.object(rm.shutil, "which", return_value=None):
			self.assertEqual(rm.remote_url(UP), f"https://github.com/{UP}.git")
			with self.assertRaisesRegex(rm.Stop, "brew install gh"):
				rm.gh("api")


class Repo(unittest.TestCase):
	def setUp(self):
		tmp = tempfile.TemporaryDirectory()
		self.addCleanup(tmp.cleanup)
		self.dir = pathlib.Path(tmp.name)
		self.clock = 1_700_000_000
		self.sh("init", "-q", "-b", "master")
		self.sh("config", "user.name", "Builder")
		self.sh("config", "user.email", "builder@example.com")
		self.commit("base", {"a": "1\n2\n3\n", "b": "b\n"})
		self.tag("2026.09.03")
		self.sh("branch", "macos/release-2026.09.03")
		self.items = []

	def sh(self, *args):
		self.clock += 10
		stamp = f"{self.clock} +0000"
		env = dict(os.environ, GIT_COMMITTER_DATE=stamp, GIT_AUTHOR_DATE=stamp, GIT_CONFIG_GLOBAL="/dev/null")
		return subprocess.run(["git", *args], cwd=self.dir, env=env, check=True, capture_output=True, text=True).stdout.strip()

	def commit(self, subject, files, author="Ann <ann@example.com>"):
		for name, text in files.items():
			(self.dir / name).write_text(text)
			self.sh("add", name)
		self.sh("commit", "-q", "-m", subject, "--author", author)
		return self.sh("rev-parse", "HEAD")

	def tag(self, version):
		self.sh("update-ref", f"{rm.NS}/tags/{version}", "HEAD")

	def pull(self, number, files, base="master", repo=UP, **kw):
		"""A pull request with one commit per entry in files."""
		self.sh("switch", "-q", "--detach", base)
		for i, f in enumerate(files):
			self.commit(f"pr {number} part {i}", f)
		self.sh("update-ref", f"{rm.NS}/pr/{repo.split('/')[0]}/{number}", "HEAD")
		it = rm.Item(repo, number, decision=kw.pop("decision", "Accepted"), **kw)
		it.head, it.base = self.sh("rev-parse", "HEAD"), base
		self.items.append(it)
		self.sh("switch", "-q", "master")
		return it

	def plan(self, version, apply=False):
		self.sh("update-ref", f"{rm.NS}/master", "master")
		git = rm.Git(self.dir)
		tracker = rm.Tracker(CFG, self.items, git)
		plan = tracker.assemble(version)
		if apply:
			rm.apply_plan(git, plan)
		self.states = {it.number: state for it, state, _ in plan.rows}
		return plan

	def file(self, rev, name):
		return self.sh("show", f"{rev}:{name}")

	def test_adds_then_recognises(self):
		self.pull(1, [{"c": "c\n"}, {"d": "d\n"}])
		self.plan("2026.09.03", apply=True)
		self.assertEqual(self.states, {1: "add"})
		self.assertEqual(self.file("macos/release-2026.09.03", "d"), "d")
		self.assertEqual(self.sh("log", "-1", "--format=%an %cn", "macos/release-2026.09.03"), "Ann Builder")
		self.assertIn(f"Carried-from: {UP}#1 {self.items[0].head}", self.sh("log", "-1", "--format=%B", "macos/release-2026.09.03"))
		before = self.sh("rev-parse", "macos/release-2026.09.03")
		self.assertEqual(self.plan("2026.09.03").tip, before)
		self.assertEqual(self.states, {1: "carried"})

	def test_merged_between_releases(self):
		"""Needed by the older version, already in the newer one."""
		it = self.pull(1, [{"c": "c\n"}])
		it.state, it.merge = "MERGED", self.commit("Fix c (#1)", {"c": "c\n"})
		self.tag("2026.11.08")
		self.plan("2026.09.03")
		self.assertEqual(self.states, {1: "add"})
		plan = self.plan("2026.11.08")
		self.assertEqual(self.states, {1: "in"})
		self.assertEqual(plan.start, "refs/heads/macos/release-2026.09.03")

	def test_board_columns(self):
		it = self.pull(1, [{"c": "c\n"}])
		it.state, it.merge = "MERGED", self.commit("Fix c (#1)", {"c": "c\n"})
		self.tag("2026.11.08")
		text = {field: value for (_, field), value in rm.columns([self.plan("2026.09.03"), self.plan("2026.11.08")]).items()}
		self.assertEqual(text, {"Engines that need it": "2026.09.03", "Still to add": "2026.09.03",
			"Engines that already have it": "2026.11.08", "Needs attention": ""})

	def test_upstream_backport_has_another_hash(self):
		it = self.pull(1, [{"c": "c\n"}])
		self.sh("switch", "-q", "--detach", "master")
		self.commit("Fix c (#1)", {"c": "c\n"})
		self.tag("2026.09.04")
		self.sh("switch", "-q", "master")
		it.state, it.merge = "MERGED", self.commit("Fix c (#1)", {"c": "c\n", "b": "bb\n"})
		self.plan("2026.09.04")
		self.assertEqual(self.states, {1: "in"})

	def test_old_bug_tracker_number_is_not_a_pull_request(self):
		self.commit("fix a crash (#1)", {"b": "2013\n"})
		self.tag("2026.11.08")
		it = self.pull(1, [{"c": "c\n"}])
		it.created = self.clock
		it.state, it.merge = "MERGED", self.commit("Fix c (#1)", {"c": "c\n"})
		self.plan("2026.11.08")
		self.assertEqual(self.states, {1: "add"})
		self.tag("2026.11.09")
		self.plan("2026.11.09")
		self.assertEqual(self.states, {1: "in"})

	def test_new_version_keeps_release_only_commits(self):
		self.sh("switch", "-q", "macos/release-2026.09.03")
		self.commit("only for releases", {"only": "x\n"})
		self.sh("switch", "-q", "master")
		self.commit("upstream work", {"b": "b2\n"})
		self.tag("2026.11.08")
		self.pull(1, [{"c": "c\n"}])
		plan = self.plan("2026.11.08", apply=True)
		self.assertEqual((self.file(plan.branch, "only"), self.file(plan.branch, "b"), self.file(plan.branch, "c")), ("x", "b2", "c"))

	def test_never_starts_from_a_branch_with_newer_upstream_commits(self):
		self.tag("2026.09.04")
		self.commit("too new", {"b": "new\n"})
		self.sh("branch", "macos/integration")
		self.sh("branch", "-D", "macos/release-2026.09.03")
		with self.assertRaisesRegex(rm.Stop, "no branch to start"):
			self.plan("2026.09.04")

	def test_conflict_leaves_the_rest_applied(self):
		self.pull(1, [{"c": "c\n"}])
		self.pull(2, [{"d": "d\n"}, {"a": "1\nTWO\n3\n"}])
		self.pull(3, [{"e": "e\n"}], needs="#2")
		self.sh("switch", "-q", "macos/release-2026.09.03")
		self.commit("ours", {"a": "1\ntwo\n3\n"})
		self.sh("switch", "-q", "master")
		plan = self.plan("2026.09.03", apply=True)
		self.assertEqual(self.states, {1: "add", 2: "conflict", 3: "held"})
		self.assertTrue(plan.blocked)
		self.assertEqual(self.sh("ls-tree", "--name-only", plan.branch).split(), ["a", "b", "c"])
		self.assertIn("git cherry-pick -x", rm.explain(plan, CFG))

	def test_conflict_names_a_file_the_version_does_not_have(self):
		self.commit("add a renderer", {"new": "1\n"})
		self.pull(1, [{"new": "2\n"}])
		plan = self.plan("2026.09.03")
		self.assertEqual([(state, detail) for _, state, detail in plan.rows], [("conflict", "new")])

	def test_uses_the_conflict_fix_inside_the_pull_request(self):
		it = self.pull(1, [{"a": "1\nTWO\n3\n"}, {"c": "c\n"}])
		self.commit("upstream changes the same line", {"a": "1\ntwo\n3\n", "b": "newer\n"})
		self.sh("branch", "macos/integration")
		self.sh("switch", "-q", "--detach", it.head)
		self.sh("merge", "-q", "-s", "ours", "--no-commit", "master")
		(self.dir / "a").write_text("1\nTWO two\n3\n")
		(self.dir / "b").write_text("newer\n")
		self.sh("commit", "-q", "-a", "-m", "Merge master")
		self.sh("update-ref", f"{rm.NS}/pr/up/1", "HEAD")
		self.sh("switch", "-q", "master")
		plan = self.plan("integration", apply=True)
		self.assertEqual([(state, detail) for _, state, detail in plan.rows], [("add", "as one commit")])
		self.assertEqual((self.file(plan.branch, "a"), self.file(plan.branch, "c")), ("1\nTWO two\n3", "c"))
		self.assertEqual(self.sh("log", "-1", "--format=%an", plan.branch), "Ann")
		self.plan("integration")
		self.assertEqual(self.states, {1: "carried"})
		# An older version must not get the upstream change that came with the merge.
		self.plan("2026.09.03", apply=True)
		self.assertEqual(self.file("macos/release-2026.09.03", "b"), "b")

	def test_hand_fixed_conflict_counts_as_carried(self):
		it = self.pull(1, [{"a": "1\nTWO\n3\n"}])
		self.sh("switch", "-q", "macos/release-2026.09.03")
		self.commit("ours", {"a": "1\ntwo\n3\n"})
		self.commit("fixed by hand\n\n(cherry picked from commit " + it.head + ")", {"a": "1\nTWO two\n3\n"})
		self.sh("switch", "-q", "master")
		self.plan("2026.09.03")
		self.assertEqual(self.states, {1: "carried"})

	def test_pull_request_changed_since(self):
		self.sh("switch", "-q", "macos/release-2026.09.03")
		self.commit("pr 1 part 0", {"c": "old\n"})
		self.sh("switch", "-q", "master")
		self.pull(1, [{"c": "new\n"}])
		self.plan("2026.09.03")
		self.assertEqual(self.states, {1: "changed"})

	def test_backport_is_only_for_its_branch(self):
		self.commit("upstream work", {"b": "b2\n"})
		self.tag("2026.11.08")
		self.sh("branch", "macos/release-2026.11.08")
		self.pull(2, [{"c": "c\n"}], base="macos/release-2026.09.03", repo=FORK)
		self.plan("2026.09.03")
		self.assertEqual(self.states, {2: "add"})
		self.plan("2026.11.08")
		self.assertEqual(self.states, {2: "no"})

	def test_decision_rule_and_single_commit(self):
		self.pull(1, [{"c": "c\n"}], decision="Suggested")
		self.pull(2, [{"d": "d\n"}], not_for="<=2026.09.03")
		it = self.pull(3, [{"e": "e\n"}, {"f": "f\n"}])
		it.only = [it.head]
		plan = self.plan("2026.09.03", apply=True)
		self.assertEqual(self.states, {1: "no", 2: "no", 3: "add"})
		self.assertEqual(self.sh("ls-tree", "--name-only", plan.branch).split(), ["a", "b", "f"])

	def test_needs_first_goes_first(self):
		self.pull(2, [{"a": "1\n2\n3\n4\n"}])
		self.pull(1, [{"a": "1\n2\n3\n4\n5\n"}], needs="2")
		self.sh("update-ref", f"{rm.NS}/pr/up/1", self.stacked())
		self.assertFalse(self.plan("2026.09.03").blocked)
		self.assertEqual([it.number for it in rm.Tracker(CFG, self.items, None).ordered()], [2, 1])

	def test_needs_one_that_went_in_as_one_commit(self):
		first = self.pull(1, [{"a": "1\nTWO\n3\n"}, {"c": "c\n"}])
		self.commit("upstream changes the same line", {"a": "1\ntwo\n3\n"})
		self.sh("branch", "macos/integration")
		self.sh("switch", "-q", "--detach", first.head)
		self.sh("merge", "-q", "-s", "ours", "--no-commit", "master")
		(self.dir / "a").write_text("1\nTWO two\n3\n")
		self.sh("commit", "-q", "-a", "-m", "Merge master")
		first.head = self.sh("rev-parse", "HEAD")
		self.sh("update-ref", f"{rm.NS}/pr/up/1", first.head)
		self.pull(2, [{"a": "1\nTWO two\n3\nfour\n"}], base=first.head, needs="1")
		plan = self.plan("integration", apply=True)
		self.assertEqual([(state, detail) for _, state, detail in plan.rows], [("add", "as one commit"), ("add", "")])
		self.assertEqual(self.file(plan.branch, "a"), "1\nTWO two\n3\nfour")
		self.assertEqual(self.sh("log", "-1", "--format=%(trailers:key=Carried-from,valueonly)", plan.branch).count("up/"), 1)
		self.plan("integration")
		self.assertEqual(self.states, {1: "carried", 2: "carried"})

	def stacked(self):
		self.sh("switch", "-q", "--detach", f"{rm.NS}/pr/up/2")
		sha = self.commit("pr 1 part 0", {"a": "1\n2\n3\n4\n5\n"})
		self.sh("switch", "-q", "master")
		return sha

	def test_dry_run_changes_nothing(self):
		self.pull(1, [{"c": "c\n"}])
		self.sh("update-ref", f"{rm.NS}/master", "master")
		look = lambda: (self.sh("count-objects", "-v"), self.sh("for-each-ref"), self.sh("status", "--porcelain"))
		before = look()
		git = rm.Git(self.dir)
		with git.scratch():
			self.assertTrue(rm.Tracker(CFG, self.items, git).assemble("2026.09.03").pick("add"))
		self.assertEqual(look(), before)

	def test_switching_clears_submodules_the_version_lacks(self):
		tmp = tempfile.TemporaryDirectory()
		self.addCleanup(tmp.cleanup)
		self.sh("init", "-q", tmp.name)
		self.sh("-C", tmp.name, "-c", "user.name=A", "-c", "user.email=a@example.com", "commit", "-q", "--allow-empty", "-m", "ai")
		self.sh("-c", "protocol.file.allow=always", "submodule", "--quiet", "add", tmp.name, "AI/Extra")
		self.sh("commit", "-q", "-m", "add an AI")
		self.assertTrue((self.dir / "AI/Extra/.git").exists())
		self.plan("2026.09.03", apply=True)
		self.assertFalse((self.dir / "AI/Extra").exists())

	def test_switching_when_a_submodule_swaps_its_own_submodule_for_files(self):
		tmp = tempfile.TemporaryDirectory()
		self.addCleanup(tmp.cleanup)
		inner, lib = f"{tmp.name}/inner", f"{tmp.name}/lib"
		who = ("-c", "user.name=A", "-c", "user.email=a@example.com", "-c", "protocol.file.allow=always")
		for repo in (inner, lib):
			self.sh("init", "-q", "-b", "master", repo)
		(pathlib.Path(inner) / "x").write_text("x\n")
		self.sh("-C", inner, "add", "x")
		self.sh("-C", inner, *who, "commit", "-q", "-m", "inner")
		self.sh("-C", lib, *who, "submodule", "--quiet", "add", inner, "nested")
		self.sh("-C", lib, *who, "commit", "-q", "-m", "nested submodule")
		self.sh(*who, "submodule", "--quiet", "add", lib, "lib")
		self.sh("commit", "-q", "-m", "add a library")
		self.sh(*who, "submodule", "--quiet", "update", "--init", "--recursive")
		self.sh("branch", "-f", "macos/release-2026.09.03")
		self.tag("2026.09.03")
		self.sh("-C", lib, "rm", "-q", "-f", "nested")
		(pathlib.Path(lib) / "nested").mkdir()
		(pathlib.Path(lib) / "nested" / "x").write_text("x\n")
		self.sh("-C", lib, "add", "nested/x")
		self.sh("-C", lib, *who, "commit", "-q", "-m", "plain files")
		self.sh("update-index", "--cacheinfo", f"160000,{self.sh('-C', lib, 'rev-parse', 'HEAD')},lib")
		self.sh("commit", "-q", "-m", "update the library")
		self.sh("branch", "macos/integration")
		self.sh("switch", "-q", "macos/release-2026.09.03")
		self.sh(*who, "submodule", "--quiet", "update", "--init", "--recursive")
		self.plan("integration", apply=True)
		self.sh(*who, "submodule", "--quiet", "update", "--init", "--recursive")
		self.assertEqual((self.dir / "lib/nested/x").read_text(), "x\n")

	def test_fresh_machine_and_a_release_nobody_listed(self):
		"""self.dir plays both GitHub repos: upstream and the fork."""
		self.sh("branch", "macos/integration")
		self.sh("branch", "macos/release-2026.07.04")
		self.pull(1, [{"c": "c\n"}])
		self.sh("update-ref", "refs/pull/1/head", self.items[0].head)
		self.sh("tag", "2026.09.03")
		self.commit("upstream work", {"b": "b2\n"})
		self.sh("tag", "2027.01.05")
		tmp = tempfile.TemporaryDirectory()
		self.addCleanup(tmp.cleanup)
		clone = pathlib.Path(tmp.name) / "work" / "engine"
		for _ in range(2):  # the second time it is already there
			git = rm.engine_clone(CFG, clone, lambda repo: str(self.dir))
		git("config", "user.name", "Builder")
		git("config", "user.email", "builder@example.com")
		tracker = rm.Tracker(CFG, self.items, git)
		self.assertEqual(tracker.fetch([]), ["integration", "2026.09.03"])
		self.assertEqual(tracker.fetch(["2027.01.05"]), ["2027.01.05"])
		plan = tracker.assemble("2027.01.05")
		self.assertEqual(plan.start, "refs/remotes/fork/macos/release-2026.09.03")
		rm.apply_plan(git, plan)
		self.assertEqual(git("ls-tree", "--name-only", "macos/release-2027.01.05").split(), ["a", "b", "c"])
		self.assertIn("2027.01.05", tracker.fetch([]))
		with self.assertRaisesRegex(rm.Stop, "could not fetch 2099.01.01"):
			tracker.fetch(["2099.01.01"])

	def test_uses_whichever_copy_of_a_branch_is_ahead(self):
		name, fork = "macos/release-2026.09.03", "refs/remotes/fork/macos/release-2026.09.03"
		find = lambda: rm.Tracker(CFG, [], rm.Git(self.dir)).find(name)
		self.sh("update-ref", fork, name)
		self.sh("switch", "-q", name)
		self.commit("built here", {"c": "c\n"})
		self.assertEqual(find(), f"refs/heads/{name}")
		self.sh("switch", "-q", "--detach", fork)
		theirs = self.commit("pushed by someone else", {"d": "d\n"})
		self.sh("update-ref", fork, theirs)
		self.sh("update-ref", f"{rm.NS}/master", "master")
		with self.assertRaisesRegex(rm.Stop, "different commits"):
			find()
		self.sh("branch", "-f", name, theirs + "^")
		self.assertEqual(find(), fork)

	def test_second_build_after_the_fork_moved(self):
		"""Someone who only builds has commits this script made. They must not stop the next build."""
		name, fork = "macos/release-2026.09.03", "refs/remotes/fork/macos/release-2026.09.03"
		self.sh("update-ref", fork, name)
		self.pull(1, [{"c": "c\n"}])
		self.plan("2026.09.03", apply=True)
		mine = self.sh("rev-parse", name)
		self.sh("switch", "-q", "--detach", fork)
		self.sh("update-ref", fork, self.commit("fixed by the maintainer", {"d": "d\n"}))
		self.sh("switch", "-q", name)
		plan = self.plan("2026.09.03")
		self.assertEqual((plan.start, self.sh("rev-parse", name)), (fork, mine))
		self.plan("2026.09.03", apply=True)
		self.assertEqual(self.sh("ls-tree", "--name-only", name).split(), ["a", "b", "c", "d"])
		self.assertEqual(self.sh("rev-parse", f"{name}-old-{mine[:10]}"), mine)

	def test_second_build_after_merging_a_newer_master(self):
		name, fork = "macos/integration", "refs/remotes/fork/macos/integration"
		self.sh("branch", name)
		self.sh("update-ref", fork, name)
		self.sh("switch", "-q", "--detach", fork)
		self.sh("update-ref", fork, self.commit("fixed by the maintainer", {"d": "d\n"}))
		self.sh("switch", "-q", "master")
		self.commit("upstream work", {"b": "b2\n"})
		git = rm.Git(self.dir)
		self.sh("update-ref", f"{rm.NS}/master", "master")
		tree = self.sh("rev-parse", "master^{tree}")
		merge = self.sh("commit-tree", tree, "-p", name, "-p", "master", "-m", f"Merge master into {name}")
		self.sh("branch", "-f", name, merge)
		self.assertEqual(rm.Tracker(CFG, [], git).find(name), fork)

	def test_refuses_uncommitted_changes(self):
		self.pull(1, [{"c": "c\n"}])
		(self.dir / "a").write_text("mine\n")
		with self.assertRaisesRegex(rm.Stop, "uncommitted"):
			self.plan("2026.09.03", apply=True)



class Install(unittest.TestCase):
	def setUp(self):
		tmp = tempfile.TemporaryDirectory()
		self.addCleanup(tmp.cleanup)
		self.packages, self.root = pathlib.Path(tmp.name) / "packages", pathlib.Path(tmp.name) / "data"
		self.engines = self.root / "engine/macos_arm64"
		self.engines.mkdir(parents=True)

	def engine(self, path, build, reports="2026.09.03", **files):
		files = {"spring": f"#!/bin/sh\necho 'spring version {reports}' # {build}\n", "springsettings.cfg": "", "LuaUI/Config/README": "r", "LuaUI/main.lua": "shipped"} | files
		for name, text in files.items():
			self.write(path / name, text)
		(path / "spring").chmod(0o755)
		(path / "maps").mkdir()
		with gzip.open(path / rm.MANIFEST, "wt") as f:
			for name, text in files.items():
				f.write(f"{hashlib.md5(text.encode()).hexdigest()}  ./{name}\n")
		return path

	def package(self, label, build, day="2027-01-01", **kw):
		return self.engine(self.packages / day / f"recoil_{label}_arm64-macos", build, **kw)

	def write(self, path, text, age=0):
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(text)
		os.utime(path, (1_700_000_000 - age,) * 2)

	def install(self, version, replace=False):
		out = io.StringIO()
		with contextlib.redirect_stdout(out):
			rm.install(version, self.root, replace, self.packages)
		self.assertFalse((self.root / ".recoil-macos-install").exists())
		return out.getvalue()

	def tree(self, path):
		return {str(f.relative_to(path)): f.read_bytes() for f in path.rglob("*") if f.is_file()}

	def test_new_version_starts_with_the_last_used_settings(self):
		for name, age in (("2026.07.04", 50), ("2026.09.02", 5)):
			old = self.engine(self.engines / name, "x")
			self.write(old / "springsettings.cfg", name, age)
			self.write(old / "uikeys.txt", name, age)
			self.write(old / "LuaUI/Config/BYAR.lua", name, age)
			self.write(old / "demos/a.sdfz", "demo")
		self.package("2026.09.03", "old")
		os.utime(self.packages / "2027-01-01/recoil_2026.09.03_arm64-macos" / rm.MANIFEST, (1, 1))
		self.package("2026.09.03", "new", "2027-01-02")
		self.install("2026.09.03")
		got = self.engines / "2026.09.03"
		self.assertIn("# new", (got / "spring").read_text())
		self.assertTrue((got / "maps").is_dir() and os.access(got / "spring", os.X_OK))
		for name in ("springsettings.cfg", "uikeys.txt", "LuaUI/Config/BYAR.lua"):
			self.assertEqual((got / name).read_text(), "2026.09.02")
		self.assertFalse((got / "demos").exists())

	def test_replace_swaps_the_engine_and_keeps_the_players_files(self):
		old = self.engine(self.engines / "2026.09.03", "old", **{"AI/CircuitAI/lib": "crashes", "LuaUI/widgets.lua": "v1"})
		for name, text in (("springsettings.cfg", "mine"), ("LuaUI/Config/BYAR.lua", "mine"), ("demos/a.sdfz", "demo"), ("LuaUI/main.lua", "edited")):
			self.write(old / name, text)
		self.package("2026.09.03", "new", **{"LuaUI/widgets.lua": "v2"})
		before = self.tree(old)
		with self.assertRaisesRegex(rm.Stop, "--replace"):
			self.install("2026.09.03")
		self.assertEqual(self.tree(old), before)
		out = self.install("2026.09.03", replace=True)
		self.assertIn("LuaUI/main.lua.bak", out)
		got = {k: v.decode() for k, v in self.tree(old).items() if k != rm.MANIFEST}
		self.assertIn("# new", got.pop("spring"))
		self.assertEqual(got, {"springsettings.cfg": "mine", "LuaUI/Config/BYAR.lua": "mine", "LuaUI/Config/README": "r", "demos/a.sdfz": "demo",
			"LuaUI/main.lua": "shipped", "LuaUI/main.lua.bak": "edited", "LuaUI/widgets.lua": "v2"})

	def test_integration_replaces_the_build_used_last(self):
		label = lambda n: f"2026.11.13-{n}-gabcdef{n}"
		for n, age in ((1, 50), (2, 5)):
			old = self.engine(self.engines / label(n), "old", f"{label(n)} macos/integration")
			self.write(old / "demos/a.sdfz", str(n))
			os.utime(old, (1_700_000_000 - age,) * 2)
		release = self.engine(self.engines / "2026.11.13", "release", "2026.11.13")
		self.package(label(3), "new", reports=f"{label(3)} macos/integration")
		out = self.install("integration", replace=True)
		self.assertEqual({e.name for e in self.engines.iterdir()}, {label(1), label(3), release.name})
		self.assertEqual((self.engines / label(3) / "demos/a.sdfz").read_text(), "2")
		self.assertIn(label(1), out)

	def test_a_failed_install_leaves_the_old_engine(self):
		old = self.engine(self.engines / "2026.09.03", "old")
		self.package("2026.09.03", "new")
		before, rename = self.tree(old), pathlib.Path.rename
		def broken(path, to):
			if path.name == "new":
				raise OSError("disk full")
			return rename(path, to)
		with mock.patch.object(pathlib.Path, "rename", broken), self.assertRaisesRegex(rm.Stop, "nothing was changed"):
			self.install("2026.09.03", replace=True)
		self.assertEqual(self.tree(old), before)
		with mock.patch.object(pathlib.Path, "rename", lambda path, to: rename(path, to) if path.name != "new" else (_ for _ in ()).throw(KeyboardInterrupt)), self.assertRaises(KeyboardInterrupt):
			self.install("2026.09.03", replace=True)
		self.assertEqual(self.tree(self.root / ".recoil-macos-install/old"), before)
		with self.assertRaisesRegex(rm.Stop, "cut off"):
			self.install("2026.09.03", replace=True)
		self.assertEqual(self.tree(self.root / ".recoil-macos-install/old"), before)

	def test_command_line(self):
		for extra, want in (([], (pathlib.Path.home() / ".spring").resolve()), (["--to", str(self.root)], self.root.resolve())):
			with mock.patch.object(rm.sys, "argv", ["recoil-macos", "install", "integration", "--replace", *extra]), \
					mock.patch.object(rm, "install") as install, contextlib.redirect_stdout(io.StringIO()):
				rm.main()
			install.assert_called_once_with("integration", want, True)

	def test_refuses_when_it_cannot_be_sure(self):
		with self.assertRaisesRegex(rm.Stop, "build 2026.09.03"):
			self.install("2026.09.03")
		self.package("2026.09.03", "new")
		old = self.engine(self.engines / "2026.09.03", "old")
		ps = mock.Mock(stdout=f"{old}/spring --config x\n")
		with mock.patch.object(rm.subprocess, "run", return_value=ps), self.assertRaisesRegex(rm.Stop, "running"):
			self.install("2026.09.03", replace=True)
		(old / rm.MANIFEST).unlink()
		with self.assertRaisesRegex(rm.Stop, "cannot be told"):
			self.install("2026.09.03", replace=True)
		self.assertTrue((old / "spring").exists())


if __name__ == "__main__":
	unittest.main()
