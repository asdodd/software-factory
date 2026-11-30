"""One agent's worker loop: poll for replies and MR comments, claim tickets,
and run each one. A run (factory.core.run) goes through claim, readiness,
triage, spec, clone, isolate, implement (any harness), gates, verify, review,
publish, and trace. The same implement-and-gate loop also serves resumed
tickets (after a human answers), review fixes on the agent's own MR branch,
and /apply follow-ups.

A ticket may name several repos. Each is cloned, copied into the workspace
(one directory per repo), gated and checked on its own, and every repo that
changed gets its own branch and merge request.

Every external write goes through Writes; every model call goes through
BudgetedModels. Restricted files are the agents' job: the workspace carries the
agent kit (restricted-files skill and hooks), and a run whose agent changed
the kit is stopped."""

from __future__ import annotations

import logging

from factory.core import readiness
from factory.core.budget import BudgetedModels
from factory.core.claim import Claimer
from factory.core.container import Container
from factory.core.recorder import Recorder
from factory.core.repo_resolution import RepoResolver
from factory.core.run import FixRequest, Run, RunReport, Stop
from factory.core.stateindex import Index, Records
from factory.core.writes import Writes
from factory.ports.errors import BudgetExceeded
from factory.ports.types import Notification, NotificationKind, Outcome, Ticket

__all__ = ["FixRequest", "RunReport", "Worker"]

log = logging.getLogger("factory.worker")


class Worker:
    def __init__(self, container: Container, agent_name: str, worker_id: str | None = None) -> None:
        loaded = container.loaded
        self.c = container
        self.name = agent_name
        self.agent = loaded.agents[agent_name]
        self.cfg = loaded.agent_configs[agent_name]
        self.features = loaded.agent_features[agent_name]
        self.config_hash = loaded.config_hash
        self.tickets = container.port("ticket_system")
        self.git = container.port("git_host")
        self.sandbox = container.port("sandbox")
        self.state = container.port("state_store")
        self.clock = container.port("clock")
        self.ids = container.port("id_source")
        self.accounting = container.port("accounting")
        self.notifier = container.port("notifier")
        self.metrics = container.metrics
        self.worker_id = worker_id or f"{agent_name}:{self.ids.new_id('worker')}"
        self.dry_run = self.features.on("dry_run")
        self.writes = Writes(self.tickets, self.git, self.state, self.clock, container.redactor, self.cfg,
                             agent_name, self.dry_run)
        other_locks = {loaded.agent_configs[n].labels.claimed: n for n in loaded.agents if n != agent_name}
        self.claimer = Claimer(self.tickets, self.writes, self.clock, self.agent, self.cfg, self.worker_id,
                               self.metrics, self.dry_run, other_locks)
        self.paused = Records(self.state, f"paused:{agent_name}")
        self.paused_index = Index(self.state, "paused-index", agent_name)
        self.mrs = Records(self.state, f"mr:{agent_name}")
        self.mr_index = Index(self.state, "mr-index", agent_name)
        self.service_accounts = {a.service_account for a in loaded.agents.values()}
        self.repo_resolver = RepoResolver(self.git, self.clock)
        self.tickets.validate_filter(self.claimer.filter)

    # ---- loop ------------------------------------------------------------
    def run_once(self) -> list[RunReport]:
        from factory.core.collaboration import poll_mrs, poll_replies

        reports = poll_replies(self) + poll_mrs(self)
        started = 0
        lost = []
        for ticket, mode in self.claimer.candidates():
            if started >= self.agent.claim.max_in_flight:
                break
            claimed = self.claimer.claim(ticket.key, mode)
            if claimed is None:
                lost.append(RunReport(ticket.key, Outcome.CLAIM_LOST, "not claimed"))
                continue
            started += 1
            reports.append(self.process(claimed, mode))
        return reports + lost

    def notify(self, kind: NotificationKind, ticket: Ticket, subject: str, body: str = "", link: str = "") -> None:
        n = self.cfg.notifications
        names = {NotificationKind.SPEC_REVIEW: n.spec_review, NotificationKind.MR_READY: n.mr_ready,
                 NotificationKind.TICKET_FAILED: n.failed, NotificationKind.TICKET_BLOCKED: n.blocked}[kind]
        recipients = list(names)
        if n.include_reporter and ticket.reporter and ticket.reporter.id not in recipients:
            recipients.append(ticket.reporter.id)
        if not recipients or self.dry_run:
            return
        try:
            self.notifier.notify(Notification(kind, ticket.key, tuple(recipients), subject, body[:2000], link))
        except Exception:  # noqa: BLE001 - a failed alert must not fail the ticket
            log.exception("notification %s for %s failed", kind.value, ticket.key)
            self.metrics.incr("notification_failures")

    def process(self, ticket: Ticket, mode: str, answers: tuple[str, ...] = (), rounds: int = 0,
                fix: FixRequest | None = None) -> RunReport:
        run_id = self.ids.new_id("run")
        recorder = Recorder(self.c.trace_writer(self.features.on("feedback.trace_store")), self.c.redactor, self.clock,
                            self.metrics, self.cfg.trace_store.capture_level, run_id=run_id, agent=self.name,
                            ticket_key=ticket.key, config_hash=self.config_hash)
        recorder.repo = ",".join(readiness.ticket_repos(ticket))
        recorder.event("run", {"mode": mode}, always=True)
        models = BudgetedModels(self.c.provider, self.accounting, self.clock, self.cfg.limits.max_tokens_per_ticket,
                                recorder)
        run = Run(self, ticket, mode, run_id, recorder, models, answers, rounds, fix)
        try:
            report = run.execute_fix() if fix else run.execute()
        except Stop as stop:
            report = RunReport(ticket.key, stop.outcome, stop.detail, run_id)
        except BudgetExceeded as exc:
            report = run.fail(f"Spend cap reached: {exc}")
        except Exception as exc:  # noqa: BLE001 - any failure ends in a failed ticket, never a crash loop
            log.exception("run %s failed", run_id)
            report = run.fail(f"Internal error ({type(exc).__name__}). See the trace for run {run_id}.")
        finally:
            run.cleanup()
        recorder.event("outcome", {"outcome": report.outcome.value, "detail": report.detail}, always=True)
        recorder.finish(report.outcome)
        self.metrics.incr("runs", outcome=report.outcome.value, agent=self.name)
        return report
