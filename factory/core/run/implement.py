"""The implement-and-gate loop of a run: isolate the repos, run the harness,
check the agent kit, gate the result, and retry with feedback. Also adds repos
the agent asks for mid-run (status needs_repos), keeping its work so far."""

from __future__ import annotations

import shutil
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from factory import agent_kit
from factory.core import gates, instructions, quality, readiness, workspace
from factory.core.gateway import Gateway
from factory.core.repo_resolution import MAX_REPOS
from factory.core.run.types import GaveUp, RepoWork, SandboxRuntime, prefixed
from factory.core.writes import Note
from factory.ports.errors import BudgetExceeded
from factory.ports.types import (
    Artifact,
    Command,
    HarnessResult,
    HarnessStatus,
    HarnessTask,
    ModelEndpoint,
    Workspace,
)


class ImplementMixin:
    """Mixed into Run; uses its helpers (say, blocked, needs_info, renew, ...)."""

    def isolate(self) -> tuple[Path, dict[str, str]]:
        """Copy every repo into ws/work (history replaced by a baseline commit) and
        install the agent kit: inside the copy's baseline with one repo, at the
        top of ws/work with several. Returns the work root and the kit digests."""
        work = self.ws.root / "work"
        if work.exists():
            shutil.rmtree(work)
        digests: dict[str, str] = {}
        if len(self.repos) == 1:
            r = self.repos[0]
            r.copy = work
            workspace.isolate(r.clone_root, work, lambda dest: digests.update(agent_kit.install(dest)))
        else:
            for r in self.repos:
                r.copy = work / r.dir
                workspace.isolate(r.clone_root, r.copy)
            digests = agent_kit.install(work)
        return work, digests

    def implement(self, spec: str, withheld: int, attach_dir: str, attempts_ns: str, attempts_key: str,
                  produce: Callable[[Path, Path, Path, SandboxRuntime], HarnessResult],
                  feedback: list[str] | None = None) -> tuple[str, gates.GateReport]:
        work, kit = self.isolate()
        factory_dir = self.ws.root / ".factory"
        factory_dir.mkdir(exist_ok=True)
        if attach_dir:
            (self.ws.root / attach_dir).mkdir(exist_ok=True)
            for name, data in self.pending_attachments:
                (self.ws.root / attach_dir / Path(name).name).write_bytes(data)
        hook_log = factory_dir / agent_kit.HOOK_LOG_NAME
        runtime = SandboxRuntime(self.w.sandbox, self.ws, "work", {agent_kit.HOOK_LOG_ENV: str(hook_log)})
        feedback = list(feedback or [])
        initial = list(feedback)
        while True:
            used = int(self.w.state.get(attempts_ns, attempts_key) or 0)
            if used >= self.cfg.limits.max_attempts:
                reasons = "; ".join(f for f in feedback if f not in initial) or "no successful attempt"
                self.w.state.delete(attempts_ns, attempts_key)
                raise GaveUp(f"Gave up after {used} attempt(s): {reasons}")
            self.w.state.put(attempts_ns, attempts_key, str(used + 1))
            self.renew()
            task_file = factory_dir / "task.md"
            result_file = factory_dir / "result.json"
            result_file.unlink(missing_ok=True)
            agent_kit.read_blocks(hook_log)  # drop anything left from before this attempt
            multi = len(self.repos) > 1
            repos = [(r.ref.path, r.dir, r.rules) for r in self.repos] if multi else []
            task_file.write_text(instructions.render(self.ticket, self.cfg, self.rules, self.standards_paths(), spec,
                                                     feedback, withheld,
                                                     str(self.ws.root / attach_dir) if attach_dir else "",
                                                     self.answers, repos))
            self.rec.stage("implement")
            result = produce(work, task_file, result_file, runtime)
            self.rec.stage_done("implement")
            self.rec.event("harness_result", {"status": result.status.value, "summary": result.summary})
            self.record_blocks(hook_log)
            tampered = agent_kit.verify(work, kit)
            if tampered:
                self.rec.event("agent_kit_changed", {"paths": tampered}, always=True)
                raise self.blocked("The agent changed its restricted-files kit, so the run was stopped.", tampered)
            if result.status is HarnessStatus.NEEDS_INFO:
                raise self.needs_info(result.questions, result.summary)
            if result.status is HarnessStatus.BLOCKED:
                raise self.blocked(result.summary or "The harness reported the task is blocked.")
            if result.status is HarnessStatus.NEEDS_REPOS:
                # Asking for repos is not a failed attempt.
                self.w.state.put(attempts_ns, attempts_key, str(used))
                work, kit, added = self.add_repos(result.repos, result.summary)
                initial = initial + [f"The factory added {', '.join(added)} as you asked. Your changes so far are "
                                     "kept; each repo is now a directory in your working directory."]
                feedback = list(initial)
                continue
            if result.status is not HarnessStatus.DONE:
                feedback = initial + [f"harness {result.status.value}: {result.summary}"]
                continue
            report = self.gate_all()
            self.rec.event("gates", {"failures": report.failures, "flags": report.flags}, always=True)
            if not report.passed:
                feedback = initial + report.failures
                continue
            self.w.state.delete(attempts_ns, attempts_key)
            return result.summary, report

    def record_blocks(self, hook_log: Path) -> None:
        """Calls the agent kit's hook blocked during the attempt, into the trace and metrics."""
        blocks = agent_kit.read_blocks(hook_log)
        if not blocks:
            return
        self.rec.event("hook_blocked", {"count": len(blocks), "calls": blocks}, always=True)
        self.w.metrics.incr("hook_blocks", len(blocks), agent=self.w.name)

    def add_repos(self, asked: tuple[str, ...], why: str) -> tuple[Path, dict[str, str], list[str]]:
        """needs_repos: clone the repos into this sandbox, rebuild the work tree
        with every repo, and carry the agent's changes so far into it."""
        why = why or "no reason given"
        if self.fix is not None:
            raise self.blocked("The change needs other repos, which a fix on one merge request cannot add: "
                               + (", ".join(asked) or "(none named)"))
        have = [r.ref.path for r in self.repos]
        new = [p for p in dict.fromkeys(str(a).strip() for a in asked) if p and p not in have]
        if not new:
            raise self.blocked(f"The agent asked for more repos but named none it does not already have ({why}).")
        outside = [p for p in new if not readiness.in_scope(p, self.w.agent.repos)]
        if outside:
            raise self.blocked(f"The agent asked for repos outside this agent's scope ({why}).", outside)
        if self.repo_rounds >= self.cfg.limits.max_repo_rounds:
            raise self.blocked(f"The agent asked for more repos after {self.repo_rounds} round(s), the limit "
                               f"(limits.max_repo_rounds). It asked for {', '.join(new)}: {why}")
        if len(have) + len(new) > max(MAX_REPOS, len(have)):
            raise self.blocked(f"Adding {', '.join(new)} would make more than {MAX_REPOS} repos ({why}).")
        self.repo_rounds += 1

        work = self.ws.root / "work"
        carry = self.ws.root / ".factory" / "carry"
        if carry.exists():
            shutil.rmtree(carry)
        for r in self.repos:
            r.found = workspace.changes(r.copy)
        work.rename(carry)
        old_copies = {r.ref.path: (carry / r.dir if r.dir else carry) for r in self.repos}
        dirs = workspace.repo_dirs([*have, *new])
        for r in self.repos:
            r.dir = dirs[r.ref.path]
        self.rec.stage("clone")
        for path in new:
            self.clone_repo(path, dirs[path], None)
        self.rec.stage_done("clone")
        work, kit = self.isolate()
        for r in self.repos:
            if r.ref.path in old_copies and r.found:
                workspace.apply(r.found, old_copies[r.ref.path], r.copy)
            r.found = []
        shutil.rmtree(carry)

        value = ", ".join([*have, *new])
        self.w.writes.update(self.key, {"repo": value})
        self.ticket = replace(self.ticket, fields={**self.ticket.fields, "repo": value})
        self.rec.repo = ",".join([*have, *new])
        self.rec.event("repos_added", {"repos": new, "why": why, "round": self.repo_rounds}, always=True)
        self.w.writes.comment(self.key, "repos_added", Note(
            "Repos added", "in progress", done=f"The agent asked for {', '.join(new)}: {why}",
            next="Continuing with the work so far. Correct the repo field if this is wrong."),
            f"{self.run_id}:repos_added:{self.repo_rounds}")
        return work, kit, new

    def gate_all(self) -> gates.GateReport:
        """Mechanical gates per repo, the size limits over the whole ticket, then
        each changed repo's own lint, test, quality, and verify commands."""
        report = gates.GateReport()
        multi = len(self.repos) > 1
        files = lines = 0
        for r in self.repos:
            r.found = workspace.changes(r.copy)
            r.stats = workspace.line_stats(r.copy)
            if not r.found:
                continue
            files += len(r.found)
            lines += r.stats.added + r.stats.deleted
            one = gates.check_changes(r.found, r.stats, self.ticket, self.cfg, r.rules,
                                      [s.path for s in r.checkout.submodules], size=False)
            report.extend(prefixed(one, r.ref.path if multi else ""))
        changed = [r for r in self.repos if r.found]
        if not changed:
            report.failures.append("no changes were produced")
            return report
        report.extend(gates.check_size(files, lines, self.cfg))
        if not report.passed:
            return report
        self.check_logs = []
        self.evidence = []
        for r in changed:
            report.extend(prefixed(self.run_checks(r), r.ref.path if multi else ""))
            if not report.passed:
                return report
        if self.w.features.on("verify"):
            log_path = self.ws.root / ".factory" / "verify.log"
            log_path.write_text("\n\n".join(self.check_logs))
            self.evidence.insert(0, Artifact("verify.log", log_path, "text/plain"))
            for artifact in self.evidence:
                self.rec.artifact(artifact)
        return report

    def run_harness(self, work: Path, task_file: Path, result_file: Path, runtime: SandboxRuntime) -> HarnessResult:
        stage = self.cfg.models.stages.implement
        harness = self.w.c.harness(stage.harness)
        gw_cfg = self.cfg.gateway
        h_cfg = self.cfg.harnesses[stage.harness]
        with Gateway(self.models, stage.provider, stage.model, self.context("implement"), gw_cfg.bind_host,
                     tuple(gw_cfg.dialects)) as gw:
            task = HarnessTask(self.run_id, "implement", self.key, Workspace(self.ws.id, work), task_file, result_file,
                               ModelEndpoint(gw.base_url, gw.token, stage.model, tuple(gw_cfg.dialects)),
                               float(h_cfg.timeout_minutes * 60), h_cfg.max_turns)
            result = harness.run(task, runtime)
        if gw.budget_exceeded:
            raise BudgetExceeded(gw.budget_exceeded)
        return result

    def apply_suggestions(self, work: Path, task_file: Path, result_file: Path, runtime) -> HarnessResult:
        """Deterministic: apply each suggested replacement, bottom-up per file so line numbers stay valid."""
        applied = 0
        by_file: dict[str, list[dict]] = {}
        for s in self.fix.apply:
            by_file.setdefault(s["path"], []).append(s)
        for path, items in by_file.items():
            target = (work / path).resolve()
            if work.resolve() not in target.parents or not target.is_file():
                continue
            lines = target.read_text().splitlines(keepends=True)
            for s in sorted(items, key=lambda s: s["line_start"], reverse=True):
                start, end = s["line_start"] - 1, s["line_end"]
                if 0 <= start < end <= len(lines):
                    replacement = s["replacement"] if s["replacement"].endswith("\n") else s["replacement"] + "\n"
                    lines[start:end] = [replacement]
                    applied += 1
            target.write_text("".join(lines))
        if not applied:
            return HarnessResult(HarnessStatus.BLOCKED, "none of the suggestions could be applied")
        return HarnessResult(HarnessStatus.DONE, f"Applied {applied} suggestion(s).")

    def run_checks(self, r: RepoWork) -> gates.GateReport:
        report = gates.GateReport()
        commands = r.rules.commands
        timeout = float(r.rules.command_timeout_seconds)
        runtime = SandboxRuntime(self.w.sandbox, self.ws, r.subdir)
        label = f"[{r.ref.path}] " if r.dir else ""

        def run(phase: str, argv: list[str]) -> bool:
            res = runtime.run(Command(tuple(argv), ".", {}, timeout))
            self.check_logs.append(f"{label}$ {' '.join(argv)}\nexit {res.exit_code}\n"
                                   f"{res.stdout[-4000:]}{res.stderr[-4000:]}")
            if res.exit_code != 0:
                report.failures.append(f"{phase} failed: {' '.join(argv)} (exit {res.exit_code})")
            return res.exit_code == 0

        for name, argv in gates.lint_commands(r.found, self.cfg):
            if not run(f"lint ({name})", argv):
                return report
        if not (commands.setup or commands.lint or commands.test or commands.verify):
            # Nothing configured for this repo in the factory: the agent ran the
            # repo's own tooling, and the repo's CI judges the merge request.
            report.flags.append("lint and tests: run by the agent with the repo's own tooling; the repo's CI "
                                "checks the merge request (no factory commands for this repo)")
            return report
        for phase, argvs in (("setup", commands.setup), ("lint", commands.lint), ("test", commands.test)):
            for argv in argvs:
                if not run(phase, argv):
                    return report
        report.extend(self.quality(r, run))
        if not report.passed:
            return report
        if self.w.features.on("verify"):
            verify = commands.verify or commands.test
            if not verify and not readiness.text_field(self.ticket, "verify_steps"):
                report.failures.append("no verify or test command is defined")
            for argv in verify:
                if not run("verify", argv):
                    return report
            if r.rules.evidence:
                prefix = r.subdir + "/"
                found = self.w.sandbox.collect_artifacts(self.ws, [prefix + p for p in r.rules.evidence])
                if not found:
                    report.failures.append("no verification evidence was produced (rules.evidence matched nothing)")
                self.evidence += [Artifact(r.shown(a.name[len(prefix):]), a.path, a.media_type) for a in found]
        return report

    def quality(self, r: RepoWork, run) -> gates.GateReport:
        report = gates.GateReport()
        g = self.cfg.gates
        copy, rules = r.copy, r.rules
        changed = [c.path for c in r.found]
        if rules.coverage_report:
            path = copy / rules.coverage_report
            if not path.is_file():
                report.failures.append(f"coverage report {rules.coverage_report} was not produced by the tests")
            else:
                added = quality.added_lines(workspace.diff_text(copy, context=0))
                covered, instrumented = quality.changed_line_coverage(quality.load_coverage(path), added, copy)
                if instrumented:
                    ratio = covered / instrumented
                    line = f"coverage on changed lines {covered}/{instrumented} ({ratio:.0%})"
                    if ratio < g.min_changed_line_coverage:
                        report.failures.append(f"{line} is below {g.min_changed_line_coverage:.0%}")
                    else:
                        report.flags.append(line)

        m = rules.mutation
        if m.command and report.passed:
            if not run("mutation", m.command):
                return report
            path = copy / m.report
            if not path.is_file():
                report.failures.append(f"mutation report {m.report} was not produced")
                return report
            score, mutants = quality.mutation_score(path, m.format, set(changed), copy)
            if score is None:
                report.flags.append("mutation testing found no mutants in the changed files")
            elif score < g.min_mutation_score:
                report.failures.append(f"mutation score {score:.0%} on changed code is below {g.min_mutation_score:.0%}"
                                       " (tests may be tautological)")
            else:
                report.flags.append(f"mutation score {score:.0%} over {mutants} mutant(s)")
        return report
