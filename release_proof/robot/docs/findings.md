# Output formats

## Result of a check

`check --json` and `verify --json` print one line of JSON instead of the text for people. The text may change at any time,
so programs should read this. The exit code is the same. With exit code 2 nothing is printed here, only the reason on
standard error, so an empty file means that there is no result.

| Field | Meaning |
|---|---|
| `schema` | `lox.check_result.v1`. New fields may be added to it; any other change gets a new number |
| `time` | UTC, from the robot's own clock |
| `check` | `verify` (before use) or `running` |
| `result` | `pass` or `fail` |
| `errors`, `warnings` | How many findings of each severity. The findings themselves go to `--findings` |
| `robot_id`, `release_id`, `release_version`, `sequence` | `null` when not known or the release was not trusted |
| `files`, `containers` | How many the release lists; `null` in the same case |
| `skipped_containers` | Running containers left out by `container_label` |
| `manifest_only` | `true` when files and images were not checked |
| `seconds` | How long the check took |

## Findings

`--findings FILE` appends one JSON object per line, only when there is something to report. The file is
created readable by its owner only. Every run reports again whatever is still wrong; nothing is de-duplicated.
Rotate it with your usual log rotation.

| Field | Meaning |
|---|---|
| `schema` | `lox.finding.v1` |
| `time` | UTC, from the robot's own clock |
| `check` | `verify` (before use) or `running` |
| `severity` | `error` means the check failed; `warning` does not |
| `code` | See below |
| `subject` | File path, container name, or part of the release |
| `expected`, `observed` | What was approved and what was found; `null` when not applicable |
| `message` | Plain explanation |
| `robot_id`, `release_id`, `sequence` | `null` when not known or the release was not trusted |

| Code | Meaning |
|---|---|
| `file-altered`, `file-missing`, `file-unexpected` | Difference from the approved files |
| `file-not-regular` | A link or special file among the approved files |
| `files-unreadable`, `files-not-checked` | Files could not be read, or no location was given |
| `image-missing` | The approved image is not on the robot |
| `container-not-approved`, `container-not-running` | Running image not approved, or approved one absent |
| `container-command-changed`, `container-duplicate` | Approved image with another command, or too many copies |
| `engine-unavailable` | The container engine did not answer |
| `release-altered`, `release-unreadable`, `release-invalid` | Changed after signing, not a release file, or signed with bad content |
| `key-unknown`, `key-revoked`, `signatures-missing` | Not signed by enough currently trusted keys |
| `root-invalid`, `root-expired` | New root keys refused, or trusted root keys expired |
| `wrong-target` | Release is for other robots |
| `release-expired`, `release-rollback`, `release-conflict` | Too old, older than the accepted one, or same sequence with different content |
| `clock-untrusted` | Clock is behind a time already proven to have passed (`warning`, or `error` with `require_trusted_clock`) |
| `state-invalid`, `no-approved-release` | Local trust state damaged, or nothing accepted yet |
