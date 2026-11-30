"""One run of one ticket: claim notes, repo resolution, readiness, triage and
spec, clone, then the implement-and-gate loop (run.implement) and publishing
(run.publish). Every external write goes through Writes; every model call goes
through BudgetedModels."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import timedelta
from typing import TYPE_CHECKING

from factory.config.schema import RepoRules
from factory.core import readiness, workspace
from factory.core.budget import BudgetedModels
from factory.core.recorder import Recorder
from factory.core.repo_resolution import repo_set
from factory.core.run.implement import ImplementMixin
from factory.core.run.publish import PublishMixin
from factory.core.run.types import FixRequest, GaveUp, RepoWork, RunReport, Stop
from factory.core.writes import Note
from factory.ports.errors import NotFound, SubmoduleFailure
from factory.ports.types import (
    Artifact,
    CallContext,
    LogicalStatus,
    Message,
    NotificationKind,
    Outcome,
    RepoRef,
    Role,
    Ticket,
    Workspace,
    WorkspaceSpec,
)

if TYPE_CHECKING:
    from factory.core.worker import Worker


class Run(ImplementMixin, PublishMixin):
    def __init__(self, worker: Worker, ticket: Ticket, mode: str, run_id: str, recorder: Recorder,
                 models: BudgetedModels, answers: tuple[str, ...] = (), rounds: int = 0,
                 fix: FixRequest | None = None) -> None:
        self.w = worker
        self.cfg = worker.cfg
        self.ticket = ticket
        self.key = ticket.key
        self.mode = mode
        self.run_id = run_id
        self.rec = recorder
        self.models = models
        self.answers = answers
        self.rounds = rounds
        self.fix = fix
        self.ws: Workspace | None = None
        self.repos: list[RepoWork] = []
        self.repo_rounds = 0
        self.checkout = None
        self.rules = RepoRules()
        self.reporter = ticket.reporter.id if ticket.reporter else ""
        self.team = str(ticket.fields.get("sponsor_team") or worker.agent.team)
        self.pending_attachments: list[tuple[str, bytes]] = []
        self.evidence: list[Artifact] = []
        self.check_logs: list[str] = []

    # ---- helpers -----------------------------------------------------------
    def say(self, milestone: str, note: Note) -> str | None:
        return self.w.writes.comment(self.key, milestone, note, f"{self.run_id}:{milestone}")

    def context(self, stage: str) -> CallContext:
        return CallContext(self.w.name, self.key, stage, self.reporter or self.w.agent.service_account, self.team)

    def ask_model(self, stage: str, system: str, user: str) -> str:
        sm = getattr(self.cfg.models.stages, stage)
        resp = self.models.complete(sm.provider, sm.model,
                                    (Message(Role.SYSTEM, system), Message(Role.USER, user)), self.context(stage))
        return resp.message.content

    def release(self) -> None:
        self.w.claimer.release(self.key)

    def renew(self) -> None:
        if self.fix is None and not self.w.dry_run:
            expires = self.w.clock.now() + timedelta(minutes=self.cfg.limits.lease_minutes)
            self.w.writes.update(self.key, {"lease_owner": self.w.worker_id, "lease_expires": expires.isoformat()})

    def labels(self, add=(), remove=()) -> None:
        self.w.writes.set_labels(self.key, add, remove)

    def reply(self, body: str, suffix: str) -> None:
        f = self.fix
        repo = RepoRef("", f.repo, self.cfg.git.branches.get(f.repo, self.cfg.git.default_branch))
        self.w.writes.mr_reply(repo, f.mr_id, f.thread_id, body, f"{f.comment_id}:{suffix}")

    def fail(self, summary: str) -> RunReport:
        failed = self.cfg.labels.failed
        self.labels(add=[failed])
        self.release()
        self.say("failed", Note("Failed", "failed", done=summary,
                                next="A human should review the ticket and the trace. To retry, remove the "
                                     f"{failed} label (and set the status back if it is in progress)."))
        self.w.notify(NotificationKind.TICKET_FAILED, self.ticket, f"{self.key} failed: {summary[:200]}")
        return RunReport(self.key, Outcome.FAILED, summary, self.run_id)

    def fail_stop(self, summary: str) -> Stop:
        report = self.fail(summary)
        raise Stop(report.outcome, report.detail)

    def blocked(self, summary: str, paths: list[str] | None = None) -> Stop:
        detail = summary + ("\nPaths: " + ", ".join(sorted(paths)) if paths else "")
        if self.fix is not None:
            self.reply(f"I could not make this change: {detail}", "blocked")
            return Stop(Outcome.FIX_FAILED, detail)
        self.labels(add=[self.cfg.labels.blocked])
        self.release()
        self.say("blocked", Note("Blocked", "blocked", done=detail,
                                 next=f"Needs a human decision. Remove the {self.cfg.labels.blocked} label to retry."))
        self.w.notify(NotificationKind.TICKET_BLOCKED, self.ticket, f"{self.key} is blocked", detail)
        return Stop(Outcome.BLOCKED, detail)

    def stalled(self, why: str) -> Stop:
        labels = self.cfg.labels
        self.labels(add=[labels.stalled], remove=[labels.needs_info])
        self.release()
        self.say("stalled", Note("Stalled", "stalled", done=why, next="A human should pick this up or clarify the ticket."))
        return Stop(Outcome.STALLED, why)

    def needs_info(self, questions: tuple[str, ...], why: str) -> Stop:
        questions = questions or ("Please clarify the ticket.",)
        if self.fix is not None:
            listed = "\n".join(f"{i}. {q}" for i, q in enumerate(questions, 1))
            self.reply(f"Before I change this, I need to know:\n{listed}", "question")
            return Stop(Outcome.REPLIED, "; ".join(questions))
        jc = self.cfg.jira_comments
        rounds = self.rounds + 1
        if rounds > jc.max_question_rounds:
            raise self.stalled(f"Still unclear after {jc.max_question_rounds} rounds of questions: {why}")
        self.labels(add=[self.cfg.labels.needs_info])
        if jc.lease_while_paused == "release":
            self.release()
        self.say("needs_info", Note("Needs more information", "paused", done=why,
                                    next="Answer the questions in a comment on this ticket.", questions=questions))
        comments = self.w.tickets.list_comments(self.key).items if not self.w.dry_run else ()
        self.w.paused.put(self.key, {
            "run_id": self.run_id, "worker": self.w.worker_id, "questions": list(questions), "rounds": rounds,
            "answers": list(self.answers), "since": self.w.clock.now().isoformat(),
            "cursor": comments[-1].id if comments else None, "last_poll": None,
        })
        self.w.paused_index.add(self.key)
        return Stop(Outcome.NEEDS_INFO, "; ".join(questions))

    def cleanup(self) -> None:
        if self.ws is not None:
            self.w.sandbox.teardown(self.ws)

    # ---- stages ------------------------------------------------------------
    def execute(self) -> RunReport:
        features = self.w.features
        if self.mode == "answer":
            self.say("resumed", Note("Resumed", "in progress", done="Answers received; continuing the work.",
                                     next="Implementing with the answers."))
        else:
            title = "Reclaimed after lease expiry" if self.mode == "reclaim" else "Claimed"
            self.say("reclaimed" if self.mode == "reclaim" else "claimed",
                     Note(title, "in progress", done=f"Claimed by {self.w.name}.", next="Checking readiness."))
        if features.on("repo_resolution") and not readiness.ticket_repos(self.ticket):
            self.resolve_repos()
        if features.on("readiness_gate"):
            self.check_ready(None)
        withheld, attach_dir = self.attachments()
        spec = ""
        if self.mode == "resume":
            self.labels(remove=[self.cfg.labels.spec_review])
        if self.mode in ("resume", "answer"):
            spec = self.w.state.get("spec", self.key) or ""
        elif features.on("triage"):
            spec = self.triage_and_spec()
        self.clone()
        if features.on("readiness_gate"):
            self.check_ready(self.rules)
        if not features.on("implement"):
            raise Stop(Outcome.BLOCKED, "implement is disabled")
        self.start_progress()
        self.say("implementation_started", Note(
            "Implementing", "in progress",
            done=f"Harness {self.cfg.models.stages.implement.harness}, model "
                 f"{self.cfg.models.stages.implement.provider}/{self.cfg.models.stages.implement.model}.",
            next="Running gates when the change is ready."))
        try:
            summary, report = self.implement(spec, withheld, attach_dir, "attempts", self.key, self.run_harness)
        except GaveUp as exc:
            return self.fail(str(exc))
        return self.publish(summary, report)

    def execute_fix(self) -> RunReport:
        f = self.fix
        self.clone(ref=f.branch)
        if f.apply:
            produce, feedback = self.apply_suggestions, []
        else:
            produce, feedback = self.run_harness, [f"A reviewer asked on the merge request: {f.request}"]
        try:
            summary, _report = self.implement(
                self.w.state.get("spec", self.key) or "", 0, "", "fix-attempts", f"{f.mr_id}:{f.comment_id}",
                produce, feedback)
        except GaveUp as exc:
            self.reply(f"I could not produce a change that passes the gates: {exc}", "gave-up")
            return RunReport(self.key, Outcome.FIX_FAILED, str(exc), self.run_id)
        r = self.repos[0]
        return self.publish_fix(r.found, r.stats, summary, r.copy)

    def start_progress(self) -> None:
        """The one status change the factory makes; humans own the rest."""
        if self.ticket.status != self.w.writes.native_status(LogicalStatus.IN_PROGRESS):
            self.w.writes.transition(self.key, LogicalStatus.IN_PROGRESS)

    def check_ready(self, rules: RepoRules | None) -> None:
        has_ci = bool(self.repos) and workspace.has_ci(self.repos[0].clone_root)
        result = readiness.evaluate(self.ticket, self.cfg.limits, self.w.agent.repos, rules, has_ci)
        if result.ready:
            return
        needs_info = self.cfg.labels.needs_info
        self.labels(add=[needs_info])
        self.release()
        self.say("bounced", Note("Not ready", "returned to requester", done="The readiness check failed.",
                                 next=f"Fix the items below, then remove the {needs_info} label.",
                                 questions=result.failures))
        raise Stop(Outcome.BOUNCED, "; ".join(result.failures))

    def resolve_repos(self) -> None:
        """The ticket names no repo: use its repo set, or infer the repos; write
        them to the repo field, and say so. Unresolved, the readiness check (or
        the clone) bounces the ticket as before."""
        scope = self.w.agent.repos
        repos = [p for p in repo_set(self.cfg.intake.repo_sets, self.ticket.issue_type, self.ticket.components)
                 if readiness.in_scope(p, scope)]
        how = "the repo set for its issue type or components"
        if not repos:
            own = {self.cfg.collaboration.factory_identity, *self.cfg.collaboration.bot_identities,
                   *self.w.service_accounts}
            comments = self.w.tickets.list_comments(self.key).items
            text = "\n\n".join([self.ticket_text(), *(c.body for c in comments if c.author.id not in own)])

            def ask(system: str, user: str) -> str:
                sm = self.cfg.models.stages.triage
                return self.models.complete(sm.provider, sm.model,
                                            (Message(Role.SYSTEM, system), Message(Role.USER, user)),
                                            self.context("repos")).message.content

            self.rec.stage("repos")
            found = self.w.repo_resolver.resolve(text, scope, ask)
            self.rec.stage_done("repos")
            repos, how = list(found.repos), found.how
        self.rec.event("repos", {"repos": repos, "how": how}, always=True)
        if not repos:
            return
        value = ", ".join(repos)
        self.w.writes.update(self.key, {"repo": value})
        self.ticket = replace(self.ticket, fields={**self.ticket.fields, "repo": value})
        self.say("repos_resolved", Note(
            "Repos chosen", "in progress", done=f"Working in {value} ({how}).",
            next="If this is wrong, correct the repo field and close any merge request opened in the wrong repo."))

    def attachments(self) -> tuple[int, str]:
        for att in self.ticket.attachments:
            self.pending_attachments.append((att.filename, self.w.tickets.get_attachment(self.key, att.id)))
        return 0, "attachments" if self.pending_attachments else ""

    def triage_and_spec(self) -> str:
        self.rec.stage("triage")
        raw = self.ask_model("triage", "Classify the ticket as easy or hard. Reply with JSON "
                             '{"difficulty": "easy"|"hard", "reason": "..."}.', self.ticket_text())
        self.rec.stage_done("triage")
        try:
            verdict = json.loads(raw)
            hard = verdict.get("difficulty") != "easy"
            reason = str(verdict.get("reason", ""))
        except (json.JSONDecodeError, AttributeError):
            hard, reason = True, "triage output was not valid JSON; treating as hard"
        self.say("triaged", Note("Triaged", "in progress", done=f"{'Hard' if hard else 'Easy'}: {reason}",
                                 next="Writing a spec for review." if hard and self.w.features.on("spec") else "Implementing."))
        if not hard or not self.w.features.on("spec"):
            return ""
        self.rec.stage("spec")
        spec = self.ask_model("spec", "Write a product spec (what) and a tech spec (how) in markdown.",
                              self.ticket_text())
        self.rec.stage_done("spec")
        self.w.state.put("spec", self.key, spec)
        self.labels(add=[self.cfg.labels.spec_review])
        self.release()
        self.say("spec_posted", Note("Spec ready for review", "spec review", done=spec,
                                     next=f"Apply the {self.cfg.labels.spec_approved} label to approve."))
        self.w.notify(NotificationKind.SPEC_REVIEW, self.ticket, f"Spec ready for review on {self.key}", spec)
        raise Stop(Outcome.SPEC_REVIEW, "spec posted for review")

    def ticket_text(self) -> str:
        return (f"{self.ticket.key}: {self.ticket.summary}\n\n{self.ticket.description}\n\nAcceptance criteria:\n"
                f"{readiness.text_field(self.ticket, 'acceptance_criteria')}")

    def clone(self, ref: str | None = None) -> None:
        paths = [self.fix.repo] if self.fix else readiness.ticket_repos(self.ticket)
        if not paths:
            raise self.blocked("The ticket names no repo.")
        for repo_path in paths:
            if not readiness.in_scope(repo_path, self.w.agent.repos):
                raise self.blocked(f"Repo {repo_path} is outside this agent's scope.")
        self.ws = self.w.sandbox.prepare(WorkspaceSpec(self.run_id, self.w.name, self.key))
        dirs = workspace.repo_dirs(paths) if len(paths) > 1 else {paths[0]: ""}
        self.rec.stage("clone")
        for repo_path in paths:
            self.clone_repo(repo_path, dirs[repo_path], ref, multi=len(paths) > 1)
        self.rec.stage_done("clone")
        primary = self.repos[0]
        self.repo, self.clone_root, self.checkout, self.rules = (primary.ref, primary.clone_root, primary.checkout,
                                                                 primary.rules)

    def clone_repo(self, repo_path: str, directory: str, ref: str | None, multi: bool = True) -> RepoWork:
        """Clone one repo into ws/clones and add it to the run."""
        base = self.cfg.git.branches.get(repo_path, self.cfg.git.default_branch)
        repo = RepoRef("", repo_path, base)
        clone_root = self.ws.root / "clones" / (directory or "repo")
        n = 1
        while clone_root.exists():  # a repo added mid-run may share a name with an earlier clone
            n += 1
            clone_root = self.ws.root / "clones" / f"{directory or 'repo'}-{n}"
        try:
            checkout = self.w.git.clone(repo, clone_root, ref or base)
        except SubmoduleFailure as exc:
            where = f" of {repo_path}" if multi else ""
            raise self.blocked(f"A submodule{where} could not be checked out: {exc.path}.", [exc.path]) from None
        except NotFound:
            return self.fail_stop(f"Repo {repo_path} could not be cloned.")
        rules = self.cfg.repos.get(repo_path, RepoRules())
        failed = [s for s in checkout.submodules if not s.ok]
        if failed:
            self.rec.event("submodules_skipped", {"repo": repo_path, "paths": [s.path for s in failed]},
                           always=True)
        work = RepoWork(repo, directory, clone_root, checkout, rules)
        self.repos.append(work)
        return work

    def standards(self) -> list[tuple[str, str]]:
        """(name, text) of each repo's standards files, for the reviewer."""
        out = []
        for r in self.repos:
            for rel in r.rules.standards:
                if (r.clone_root / rel).is_file():
                    out.append((r.shown(rel), (r.clone_root / rel).read_text(errors="replace")))
        return out

    def standards_paths(self) -> list[str]:
        """Standards files as paths in the harness's working directory. The
        agent reads them itself, through its own tools and hooks."""
        return [r.shown(rel) for r in self.repos for rel in r.rules.standards if (r.clone_root / rel).is_file()]
