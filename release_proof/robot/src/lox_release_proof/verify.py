"""The two questions: may this release be used, and is it what is running now?"""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import content, trust
from .release import TIME, Release
from .store import StateError, Store


@dataclass
class Result:
    check: str
    now: datetime
    robot_id: str | None = None
    release: Release | None = None
    findings: list = field(default_factory=list)
    skipped_containers: int = 0

    @property
    def ok(self) -> bool:
        return not any(finding["severity"] == "error" for finding in self.findings)

    def add(self, code, message, subject="release", expected=None, observed=None, severity="error"):
        self.findings.append(
            {
                "schema": "lox.finding.v1",
                "time": self.now.strftime(TIME),
                "check": self.check,
                "severity": severity,
                "code": code,
                "subject": subject,
                "expected": expected,
                "observed": observed,
                "message": message,
                "robot_id": self.robot_id,
                "release_id": self.release and self.release.release_id,
                "sequence": self.release and self.release.sequence,
            }
        )

    def add_problem(self, problem, severity="error"):
        self.add(problem.code, problem.message, problem.subject, problem.expected, problem.observed, severity)

    def add_differences(self, differences):
        for code, subject, expected, observed, message in differences:
            self.add(code, message, subject, expected, observed)


def _judge(result: Result, state: dict, config: dict, metadata) -> None:
    result.release, problems = trust.judge(state, config, metadata, result.now)
    for problem in problems:
        soft = problem.code == "clock-untrusted" and not config.get("require_trusted_clock")
        result.add_problem(problem, "warning" if soft else "error")


def _files(result: Result, source) -> None:
    if source is None:
        if result.release.files:
            result.add("files-not-checked", "The release lists files but no location was given.", "files")
        return
    try:
        result.add_differences(content.compare_files(source, result.release.files))
    except OSError as error:
        result.add("files-unreadable", f"Could not check the files: {error}", "files")


def verify(
    store: Store, bundle, artifacts, *, manifest_only=False, accept=False, candidate=None, engine=None, now=None
) -> Result:
    """Decide whether a delivered release may be used. accept=True records it when it passes."""
    result = Result("verify", now or datetime.now(timezone.utc))
    engine = engine or content.Docker()
    try:
        config = store.config()
        result.robot_id = config["robot_id"]
        with store.transaction() as state:
            trust.see_clock(state, result.now)
            try:  # Inside the transaction, so new roots and the clock are kept even on failure.
                trust.advance_roots(state, Path(bundle))
                metadata = trust.read_release(bundle)
                _judge(result, state, config, metadata)
            except trust.Problem as problem:
                result.add_problem(problem)
        if not result.ok:
            return result
        if not manifest_only:
            _files(result, artifacts)
            try:
                for item in result.release.containers:
                    if not engine.has_image(item["image"]):
                        result.add(
                            "image-missing", "The approved image is not on this robot.", item["name"], item["image"]
                        )
                if candidate:
                    result.add_differences(
                        content.compare_containers(
                            [engine.container(candidate)], result.release.containers, require_all=False
                        )
                    )
            except RuntimeError as error:
                result.add("engine-unavailable", f"Could not check the containers: {error}", "containers")
        if accept and result.ok:
            with store.transaction() as state:
                trust.check_signature(trust.roots(state), metadata)  # State may have moved meanwhile.
                trust.check_floor(state, metadata)
                state.update(
                    accepted=metadata.to_dict(),
                    sequence=metadata.signed.version,
                    signed_sha256=trust.signed_digest(metadata),
                    signed_time=result.release.created.strftime(TIME),
                )
    except StateError as error:
        result.add("state-invalid", str(error), "state")
    except trust.Problem as problem:
        result.add_problem(problem)
    return result


def accepted(store: Store, now=None) -> Result:
    """The release this robot accepted, and whether it can still be trusted. Looks at no file or container."""
    result = Result("running", now or datetime.now(timezone.utc))
    try:
        config = store.config()
        result.robot_id = config["robot_id"]
        with store.transaction() as state:
            trust.see_clock(state, result.now)
        if state["accepted"] is None:
            result.add("no-approved-release", "This robot has not accepted any release.")
            return result
        try:
            metadata = trust.from_state(state["accepted"])
        except Exception as error:
            raise StateError(f"stored release is damaged: {error}") from error
        _judge(result, state, config, metadata)
    except StateError as error:
        result.add("state-invalid", str(error), "state")
    except trust.Problem as problem:
        result.add_problem(problem)
    return result


def check(store: Store, artifacts, *, engine=None, now=None) -> Result:
    """Compare what is running with the accepted release. Reports only."""
    result = accepted(store, now)
    engine = engine or content.Docker()
    if result.release is None or any(f["code"] == "state-invalid" for f in result.findings):
        return result
    _files(result, artifacts)
    try:
        running, result.skipped_containers = engine.containers(store.config().get("container_label"))
        result.add_differences(content.compare_containers(running, result.release.containers))
    except RuntimeError as error:
        result.add("engine-unavailable", f"Could not check the containers: {error}", "containers")
    return result
