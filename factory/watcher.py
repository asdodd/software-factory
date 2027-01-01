"""Polls the tracker for news on claimed tickets, and puts it in their agents' inboxes.

News is comments, edits to the ticket, failed CI runs and conflicts. It learns
how long each repo's CI takes and looks again when a run should be done. When a
repo's main branch moves, whoever merged, its tickets are looked at in that pass
instead of at their next turn. So is a ticket whose agent has just finished.

Every merge can make the repo's other MRs conflict again, so only the conflict of the
MR that is next to merge goes to its agent. The others wait until no MR is ahead of them.
"""

import hashlib
import time
from contextlib import suppress
from dataclasses import asdict

from factory import ci, found, inbox
from factory.attention import ON_REVIEWERS
from factory.driver import is_draft, person_drives
from factory.shared import Action, Shared
from factory.store import SeenMR, log_event, read_heads, read_watch, update_record, write_heads, write_watch
from factory.tracker import UNRANKED, Branch, MergeRequest, mr_repo, shown

OWN = "[factory"
EXTRA = ("mr", "where", "thread", "reviewer")
NO_CI_SECONDS = 3600
CI_AGAIN_SECONDS = 300
POLL_OVERLAP_SECONDS = 600
TIMER_JITTER_SECONDS = 15


def _event_id(event: dict) -> str:
    if event.get("id"):
        return str(event["id"])
    parts = [str(event.get(k, "")) for k in ("at", "kind", "author", "text")]
    return hashlib.sha256("\0".join(parts).encode()).hexdigest()[:16]


class Watcher:
    def __init__(self, shared: Shared, poll_minutes: float, conflict_minutes: float):
        self.shared = shared
        self.poll_every = max(0, poll_minutes * 60 - TIMER_JITTER_SECONDS)
        self.conflict_every = max(0, conflict_minutes * 60 - TIMER_JITTER_SECONDS)
        self.stamps: dict[str, str] = {}

    def _watched(self) -> dict[str, dict]:
        return {
            key: record
            for key, record in self.shared.running().items()
            if not record.get("stopped") and not is_draft(key)
        }

    def glance(self) -> set[str]:
        """The tickets to look at now: those whose stamp changed, and those whose conflicts are being worked out.
        It changes nothing, so it needs no lock."""
        mrs, unsettled = {}, set()
        for key in self._watched():
            try:
                seen = read_watch(self.shared.state, key).get("mrs", {})
            except (OSError, ValueError):
                continue
            mrs[key] = [
                MergeRequest(mr_repo(name), int(name.rsplit(" ", 1)[1]), mr["state"], mr["sha"])
                for name, mr in seen.items()
            ]
            if any(mr["state"] == "open" and mr.get("checking") for mr in seen.values()):
                unsettled.add(key)
        stamps = self.shared.tracker.glance(mrs) if mrs else {}
        changed = {key for key, stamp in stamps.items() if self.stamps.get(key, stamp) != stamp}
        self.stamps = {key: stamp for key, stamp in {**self.stamps, **stamps}.items() if key in mrs}
        return changed | unsettled

    def poll(self, apply: bool = True, now: float | None = None, only: set[str] | None = None) -> list[Action]:
        """Look at the tickets that are due. With `only`, at those now instead, whatever their turn; a repo whose
        main branch moved brings its tickets in either way."""
        now = time.time() if now is None else now
        actions = []
        watched = self._watched()
        moved = self._moved({repo for record in watched.values() for repo in record.get("repos", [])}, apply)
        for key, record in watched.items():
            try:
                watch = read_watch(self.shared.state, key)
                merged = not moved.isdisjoint(record.get("repos", []))
                just_ran = record.get("last_wake", 0) > watch.get("polled", now)
                asked = only is not None and key in only
                due = now >= watch.get("next_poll", 0) or just_ran if only is None else asked
                if not due and not merged:
                    continue
                if asked:
                    for seen in watch.get("mrs", {}).values():
                        seen["next_ci"] = now
                if merged:
                    for seen in watch.get("mrs", {}).values():
                        seen["next_conflict"] = now
                if merged or just_ran:
                    for branch in watch.get("unopened", {}).values():
                        branch["next_conflict"] = now
                news, facts = self._news(key, record, watch, now, apply)
            except Exception as e:
                self.shared.error(f"polling {key}", e, key)
                if apply:
                    self._forget_progress(key)
                    with suppress(OSError, ValueError):
                        update_record(self.shared.state, key, lambda r: r.update(unread=True))
                continue
            if news:
                actions.append(Action("deliver", key, f"{len(news)} new event(s)"))
            if apply:
                for n in news:
                    inbox.enqueue(
                        self.shared.state,
                        key,
                        n["kind"],
                        n["text"],
                        at=n["at"],
                        author=n.get("author", "?"),
                        from_person=self._trusts(n),
                        **{k: n[k] for k in EXTRA if n.get(k) and (k != "reviewer" or self._approved(n))},
                    )
                self._save_facts(key, facts)
                unsettled = any(mr["state"] == "open" and mr.get("checking") for mr in watch["mrs"].values())
                write_watch(
                    self.shared.state,
                    key,
                    {**watch, "polled": now, "next_poll": now if unsettled else now + self.poll_every},
                )
                for _ in filter(self._trusts, news):
                    log_event(self.shared.state, "correction", key)
        return actions + (self._pass_on_conflicts(set(watched), now) if apply else [])

    def _forget_progress(self, key: str) -> None:
        """A step seen before the tool stopped answering may be long over."""
        with suppress(OSError, ValueError):
            watch = read_watch(self.shared.state, key)
            if any([mr.pop("progress", None) for mr in watch.get("mrs", {}).values()]):
                write_watch(self.shared.state, key, watch)

    def _pass_on_conflicts(self, keys: set[str], now: float) -> list[Action]:
        """Tell the agent of the MR next to merge about its conflict. Note on the others what they wait for."""
        records, watches = self.shared.running(), {}
        for key in sorted(keys & records.keys()):
            with suppress(OSError, ValueError):
                watches[key] = read_watch(self.shared.state, key)
        opened = [
            (key, name, mr)
            for key, watch in watches.items()
            for name, mr in watch.get("mrs", {}).items()
            if mr["state"] == "open"
        ]
        opened.sort(key=lambda one: (watches[one[0]].get("rank", UNRANKED), records[one[0]]["started"], one[1]))
        ahead = {
            mr_repo(name): name
            for key, name, mr in reversed(opened)
            if (mr.get("told") or not mr["conflict"]) and self._can_merge(records[key], mr)
        }
        actions = []
        for key, name, mr in opened:
            if not mr["conflict"] or mr.get("told"):
                continue
            theirs = person_drives(records[key])
            asked = any(event["from_person"] for _, event in inbox.pending(self.shared.state, key))
            able = theirs or self._can_merge(records[key], mr)
            behind = "" if theirs or asked else ahead.get(mr_repo(name), "")
            if not behind:
                inbox.enqueue(
                    self.shared.state,
                    key,
                    "conflict",
                    f"{name} conflicts with its target branch. Resolve it.",
                    at=now,
                    mr=name,
                )
                actions.append(Action("deliver", key, f"the conflict of {name}"))
                mr["told"] = True
                if able and not theirs:
                    ahead[mr_repo(name)] = name
            mr["behind"] = behind
            write_watch(self.shared.state, key, watches[key])
        return actions

    def _can_merge(self, record: dict, mr: SeenMR) -> bool:
        """Whether this MR gets to a merge without a person helping its agent first."""
        waiting = record.get("waiting", "").lower()
        return not (
            person_drives(record)
            or record.get("halted")
            or record.get("failures")
            or mr["ci"] in ("failed", "stuck", "canceled")
            or (waiting and waiting not in ON_REVIEWERS)
        )

    def _moved(self, repos: set[str], save: bool) -> set[str]:
        """The repos whose main branch has a new commit since the last pass. One call each."""
        try:
            before = read_heads(self.shared.state)
        except (OSError, ValueError):
            before = {}
        heads = {}
        for repo in sorted(repos):
            try:
                heads[repo] = self.shared.tracker.head(repo)
            except Exception as e:
                self.shared.error(f"reading {repo}'s newest commit", e)
        if save and {**before, **heads} != before:
            write_heads(self.shared.state, {**before, **heads})
        return {repo for repo, sha in heads.items() if before.get(repo, sha) != sha}

    def _save_facts(self, key: str, facts: dict) -> None:
        """Keep what was seen, and log when its CI starts and ends. `whole`: the log has all of this claim's CI."""
        running = facts["ci"] == "running"
        logged: dict[str, bool] = {}

        def keep_facts(r: dict) -> None:
            if r.get("in_ci") is not running:
                logged.update(running=running, whole="ci" not in r)
            r.pop("unread", None)
            r.update(facts, in_ci=running)

        update_record(self.shared.state, key, keep_facts)
        if logged:
            log_event(self.shared.state, "ci", key, **logged)

    def _trusts(self, event: dict) -> bool:
        return self.shared.scope is not None and event.get("author") in self.shared.scope.trusted

    def _approved(self, event: dict) -> bool:
        return self.shared.scope is None or self.shared.scope.approved_reviewer(str(event.get("author", "")))

    def _bot(self, event: dict) -> bool:
        """Whether the tool marks its author as a bot. One of the person's own accounts never counts as one."""
        if "bot" not in event or self._trusts(event):
            return False
        found.saw_bot(self.shared.state, event["author"], event["bot"])
        return True

    def _news(self, key: str, record: dict, watch: dict, now: float, learn: bool) -> tuple[list[dict], dict]:
        """(what the agent should hear about, facts for the record). Updates watch in place."""
        ticket = self.shared.tracker.get(key)
        since = max(record["started"], watch.get("since", record["started"]) - POLL_OVERLAP_SECONDS)
        found = self.shared.tracker.changes(key, since)
        ignored = self.shared.scope.ignore if self.shared.scope else frozenset()
        news = [
            f
            for f in found
            if _event_id(f) not in watch.get("seen", [])
            and not f["text"].startswith(OWN)
            and f.get("author") not in ignored
            and not self._bot(f)
        ]
        if found:
            watch.update(since=max(f["at"] for f in found), seen=[_event_id(f) for f in found])
        digest = hashlib.sha256(ticket.text.encode()).hexdigest()
        if watch.setdefault("text", digest) != digest:
            watch["text"] = digest
            news.append({"kind": "ticket", "at": now, "text": "The ticket's text was edited. Fetch it and compare."})
        watch.update(shown(ticket))
        mrs = self.shared.tracker.mrs(ticket)
        with_mr = {(mr.repo, mr.branch) for mr in mrs}
        unopened = [b for b in self.shared.tracker.branches(ticket) if (b.repo, b.name) not in with_mr]
        watch["branches"] = {str(b): b.url for b in unopened}
        if learn:
            news += self._look_at_branches(key, unopened, watch, now)
        old = watch.get("mrs", {})
        watch["mrs"] = {}
        for mr in mrs:
            seen = old.get(str(mr), {})
            if mr.state == "merged" and seen.get("state") == "open" and any(m.state == "open" for m in mrs):
                news.append({"kind": "merged", "at": now, "mr": str(mr), "text": f"{mr} was merged; others are open."})
            watch["mrs"][str(mr)], events = self._look(mr, seen, now, learn)
            if learn:
                self._look_at_progress(key, mr, watch["mrs"][str(mr)])
            news += events
        facts = self._facts(watch["mrs"])
        facts["conflict"] = facts["conflict"] or any(b["conflict"] for b in watch.get("unopened", {}).values())
        return news, facts

    def _look_at_branches(self, key: str, branches: list[Branch], watch: dict, now: float) -> list[dict]:
        """The new conflicts of the branches that have no MR yet."""
        old = watch.get("unopened", {})
        watch["unopened"] = {}
        events = []
        for branch in branches:
            seen = old.get(str(branch), {"conflict": False, "next_conflict": now})
            watch["unopened"][str(branch)] = seen
            if now < seen["next_conflict"]:
                continue
            try:
                conflict = self.shared.tracker.branch_conflict(branch)
            except Exception as e:
                self.shared.error(f"checking {branch} for conflicts", e, key)
                continue
            if conflict and not seen["conflict"]:
                events.append({
                    "kind": "conflict",
                    "at": now,
                    "text": f"The branch {branch}, which has no MR yet, conflicts with its target branch. Resolve it.",
                })
            seen.update(conflict=bool(conflict), next_conflict=now + self.conflict_every)
        return events

    def _look(self, mr: MergeRequest, seen: dict, now: float, learn: bool) -> tuple[dict, list[dict]]:
        """One MR's CI and conflicts, each looked at only when it is due."""
        w = dict(seen)
        if w.get("sha") != mr.sha:
            w = {"sha": mr.sha, "since": now, "ci": "running", "next_ci": now, "conflict": False, "next_conflict": now}
        w.update(state=mr.state, url=mr.url)
        w.pop("progress", None)
        events: list[dict] = []
        if mr.state != "open":
            return w, events
        if now >= w["next_conflict"]:
            conflict = self.shared.tracker.conflict(mr)
            w["checking"] = conflict is None
            if conflict is not None:
                w.update(conflict=conflict, next_conflict=now + self.conflict_every)
                if not conflict:
                    w.update(told=False, behind="")
        if now >= w["next_ci"]:
            events += self._look_at_ci(mr, w, now, learn)
        return w, events

    def _look_at_progress(self, key: str, mr: MergeRequest, w: dict) -> None:
        if mr.state != "open" or w["ci"] not in ("running", "stuck") or w.get("queued"):
            return
        try:
            w["progress"] = [asdict(job) for job in self.shared.tracker.progress(mr)]
        except Exception as e:
            self.shared.error(f"reading the CI progress of {mr}", e, key)

    def _look_at_ci(self, mr: MergeRequest, w: dict, now: float, learn: bool) -> list[dict]:
        run = self.shared.tracker.ci(mr)
        usual = ci.typical(self.shared.state, mr.repo)
        if run is None:
            absent = now - w["since"] > NO_CI_SECONDS or self._ci_files(mr, w) is False
            w.update(ci="none" if absent else "running", queued=True, next_ci=now + CI_AGAIN_SECONDS if absent else now)
            return []
        w.update(ci=run.status, queued=run.queued)
        if run.status == "running":
            w["ci"] = "stuck" if ci.stuck(now, run.started, usual) else "running"
            w["next_ci"] = now if run.queued else ci.next_look(now, run.started, usual)
            return []
        w["next_ci"] = now + CI_AGAIN_SECONDS
        if run.status == "passed" and learn and run.finished and w.get("learned_run") != run.id:
            w["learned_run"] = run.id
            ci.learn(self.shared.state, mr.repo, run.finished - run.started)
        if run.status != "failed" or w.get("failed_run") == run.id:
            return []
        w["failed_run"] = run.id
        return [{"kind": "pipeline", "at": now, "mr": str(mr), "text": f"CI failed on {mr}: {run.detail}"}]

    def _ci_files(self, mr: MergeRequest, w: dict) -> bool | None:
        """Whether the target branch or the MR holds a CI file, asked once per commit of the MR."""
        if "ci_files" not in w:
            try:
                w["ci_files"] = self.shared.tracker.ci_files(mr)
            except Exception as e:
                self.shared.error(f"looking for CI files for {mr}", e)
                return None
        return w["ci_files"]

    def _facts(self, mrs: dict[str, dict]) -> dict:
        opened = [w for w in mrs.values() if w["state"] == "open"]
        states = {w["state"] for w in mrs.values()}
        order = ("running", "failed", "stuck", "canceled", "passed", "none")
        return {
            "mrs": "open" if opened else "merged" if "merged" in states else "closed" if states else None,
            "ci": next((s for s in order if any(w["ci"] == s for w in opened)), None),
            "conflict": any(w["conflict"] for w in opened),
        }
