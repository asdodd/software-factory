"""Review and publish for a run: the reviewer model, commits, pushes, merge
requests (or compare links), suggestions, and the MR descriptions. Also
publishes fixes on the agent's own MR branch and /apply follow-ups."""

from __future__ import annotations

import json
from pathlib import Path

from factory import agent_kit
from factory.core import architecture, gates, workspace
from factory.core.run.types import RepoWork, RunReport
from factory.core.writes import Note
from factory.ports.types import MergeRequestDraft, NotificationKind, Outcome, Suggestion
from factory.vcs.git import Git, GitOptions


class PublishMixin:
    """Mixed into Run; uses its helpers (say, labels, release, fail, reply, ...)."""

    def review(self, diff: str) -> dict:
        if not self.w.features.on("review"):
            return {}
        self.rec.stage("review")
        standards = "\n\n".join(text for _, text in self.standards())
        raw = self.ask_model(
            "review",
            "You are reviewing a change you did not write. Check it against the standards. Reply with JSON "
            '{"summary": "...", "blast_radius": "...", "merge_danger": "low"|"medium"|"high", '
            '"findings": [{"note": "...", "path": "...", "line_start": n, "line_end": n, "replacement": "..."}], '
            '"architecture_diff": "..."}. Give path, lines, and replacement only for concrete suggested changes.',
            f"Standards:\n{standards}\n\nDiff:\n{diff}")
        self.rec.stage_done("review")
        try:
            doc = json.loads(raw)
            return doc if isinstance(doc, dict) else {"summary": raw}
        except json.JSONDecodeError:
            return {"summary": raw}

    def commit(self, r: RepoWork, branch: str, message: str) -> str:
        account = self.w.agent.service_account
        git = Git(GitOptions(clone_depth=0, submodules_enabled=False, author_name=account,
                             author_email=f"{account}@factory.invalid", allow_protocols="file"))
        git.run(["checkout", "-q", "-B", branch], cwd=r.clone_root)
        paths = workspace.apply(r.found, r.copy, r.clone_root)
        workspace.stage_all(git, r.clone_root, paths)
        git.run(["commit", "-q", "-m", message], cwd=r.clone_root)
        self.commit_sha = git.head(r.clone_root)
        return self.commit_sha

    def publish(self, harness_summary: str, report: gates.GateReport) -> RunReport:
        changed = [r for r in self.repos if r.found]
        multi = len(self.repos) > 1
        diff = "".join(workspace.diff_text(r.copy, prefix=f"{r.dir}/" if r.dir else "") for r in changed)
        review = self.review(diff)
        if review:
            self.say("review_done", Note("Review done", "in progress", done=str(review.get("summary", "")),
                                         next="Publishing."))
        if self.w.features.on("verify"):
            self.say("verification_done", Note("Verified", "in progress",
                                               done=f"{len(self.evidence)} evidence artifact(s).", next="Publishing."))
        branch = self.cfg.output.branch_pattern.format(agent=self.w.name, ticket_key=self.key)
        summary = harness_summary
        self.renew()
        descriptions = {}
        for r in changed:
            tracked = [p for p in workspace.tracked_files(r.copy) if p not in agent_kit.PATHS]
            arch = architecture.diagram([(c.status, c.path) for c in r.found], r.copy, tracked)
            self.commit(r, branch, f"{self.key}: {self.ticket.summary}\n\n{summary}")
            others = [o.ref.path for o in changed if o is not r] if multi else []
            descriptions[r.ref.path] = self.mr_description(r, summary, review, report, arch, others)
            template = gates.check_template(descriptions[r.ref.path])
            if not template.passed:
                return self.fail("; ".join(template.failures))
        for r in changed:
            self.w.writes.push_branch(r.clone_root, branch)
        links: dict[str, str] = {"Branch": branch}
        mr_urls = []
        for r in changed:
            suffix = f" ({r.ref.path})" if multi else ""
            if self.cfg.output.mode == "merge_request":
                key = f"{self.run_id}:mr" if r is changed[0] else f"{self.run_id}:mr:{r.ref.path}"
                mr = self.w.writes.open_merge_request(MergeRequestDraft(
                    r.ref, branch, r.ref.default_branch, f"{self.key}: {self.ticket.summary}",
                    descriptions[r.ref.path], key))
                mr_urls.append(mr.url)
                links["Merge request" + suffix] = mr.url
                suggestions = self.post_suggestions(r, mr.id, review)
                if self.w.features.on("mr.read_comments") and not self.w.dry_run:
                    record = self.key if r is changed[0] else f"{self.key}#{r.ref.path}"
                    self.w.mrs.put(record, {
                        "ticket": self.key, "record": record, "repo": r.ref.path, "id": mr.id, "branch": branch,
                        "cursor": None, "run_id": self.run_id, "run_started": self.rec.started.isoformat(),
                        "last_poll": None, "last_activity": self.w.clock.now().isoformat(), "fix_rounds": 0,
                        "suggestions": suggestions, "applies": 0})
                    self.w.mr_index.add(record)
            else:
                compare = self.w.git.compare_url(r.ref, r.ref.default_branch, branch)
                if compare:
                    links["Compare" + suffix] = compare
        outcome = Outcome.MR_OPENED if self.cfg.output.mode == "merge_request" else Outcome.BRANCH_PUSHED
        self.labels(add=[self.cfg.labels.in_review])
        self.release()
        done = "\n\n".join(descriptions.values()) if self.cfg.output.mode == "branch_only" else summary
        self.say("finished", Note("Ready for human review", "in review", done=done, links=links,
                                  next="A human reviews and merges. The factory never merges."))
        first_link = mr_urls[0] if mr_urls else next((v for k, v in links.items() if k.startswith("Compare")), branch)
        self.w.notify(NotificationKind.MR_READY, self.ticket, f"{self.key} is ready for review", summary, first_link)
        return RunReport(self.key, outcome, summary, self.run_id, mr_urls[0] if mr_urls else "", branch)

    def post_suggestions(self, r: RepoWork, mr_id: str, review: dict) -> list[dict]:
        posted = []
        for i, f in enumerate(review.get("findings") or []):
            if not isinstance(f, dict) or not all(k in f for k in ("path", "line_start", "line_end", "replacement")):
                continue
            path = str(f["path"])
            if r.dir:
                if not path.startswith(r.dir + "/"):
                    continue
                path = path[len(r.dir) + 1:]
            s = Suggestion(path, int(f["line_start"]), int(f["line_end"]), str(f["replacement"]),
                           str(f.get("note", "")))
            key = f"{self.run_id}:suggestion:{i}" if not r.dir else f"{self.run_id}:suggestion:{r.ref.path}:{i}"
            self.w.writes.mr_suggestion(r.ref, mr_id, s, key)
            posted.append({"path": s.path, "line_start": s.line_start, "line_end": s.line_end,
                           "replacement": s.replacement, "note": s.note})
        return posted

    def publish_fix(self, found, stats, summary: str, copy: Path) -> RunReport:
        f = self.fix
        r = self.repos[0]
        if f.apply:
            info = self.w.mrs.get(f.record or self.key) or {}
            n = int(info.get("applies", 0)) + 1
            branch = f"{f.branch}-apply-{n}"
            self.commit(r, branch, f"{self.key}: apply review suggestions\n\n{summary}")
            self.w.writes.push_branch(r.clone_root, branch)
            mr = self.w.writes.open_merge_request(MergeRequestDraft(
                r.ref, branch, f.branch, f"{self.key}: apply review suggestions",
                self.apply_description(found, stats, summary), f"{f.comment_id}:apply"))
            self.reply(f"Opened {mr.url} with the remaining suggestions applied.", "applied")
            return RunReport(self.key, Outcome.FIX_PUSHED, summary, self.run_id, mr.url, branch)
        self.commit(r, f.branch, f"{self.key}: address review feedback\n\n{summary}")
        sha = self.w.writes.push_branch(r.clone_root, f.branch)
        changed = ", ".join(c.path for c in found)
        self.reply(f"Pushed {sha[:12]} to {f.branch}: {summary}\nChanged: {changed}", "fixed")
        return RunReport(self.key, Outcome.FIX_PUSHED, summary, self.run_id, "", f.branch)

    def apply_description(self, found, stats, summary: str) -> str:
        changed = "\n".join(f"- {c.status} {c.path}" for c in found)
        return "\n\n".join([f"## What changed\n{summary}\n\n{changed}\n\n+{stats.added} / -{stats.deleted} lines",
                            f"## Why\nReview suggestions on !{self.fix.mr_id} ({self.key})",
                            "## Blast radius\nLimited to the suggested lines.",
                            "## How verified\nSame gates as the original change.",
                            "## Architecture diff\nNo structural change."])

    def mr_description(self, r: RepoWork, summary: str, review: dict, report: gates.GateReport, arch: str,
                       others: list[str]) -> str:
        changed = "\n".join(f"- {c.status} {c.path}" for c in r.found)
        evidence = "\n".join(f"- {a.name}" for a in self.evidence) or "- (verify disabled)"
        flags = "\n".join(f"- {f}" for f in report.flags)
        findings = "\n".join(f"- {f.get('note', f)}" if isinstance(f, dict) else f"- {f}"
                             for f in review.get("findings") or [])
        reviewer_arch = review.get("architecture_diff", "")
        related = ("\n\nThis ticket also changes: " + ", ".join(others) + " (same branch name in each repo).") \
            if others else ""
        return "\n\n".join([
            f"## What changed\n{summary or '(no summary)'}\n\n{changed}\n\n"
            f"+{r.stats.added} / -{r.stats.deleted} lines{related}",
            f"## Why\n{self.key}: {self.ticket.summary}",
            f"## Blast radius\n{review.get('blast_radius', 'Not reviewed.')}\n\n"
            f"Merge danger: {review.get('merge_danger', 'unknown')}"
            + (f"\n\nReview findings:\n{findings}" if findings else "") + (f"\n\nGate notes:\n{flags}" if flags else ""),
            f"## How verified\n{evidence}",
            f"## Architecture diff\n```plantuml\n{arch}\n```" + (f"\n\n{reviewer_arch}" if reviewer_arch else ""),
        ])
