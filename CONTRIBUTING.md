# How to contribute to Lox

The same rules as in [Bagel](https://github.com/Extelligence-ai/bagel/blob/main/CONTRIBUTING.md), with what is special to Lox.

## Found a bug?

Search the [issues](https://github.com/Extelligence-ai/lox-security/issues) first, then open a new one with the template that fits.
For a security problem, follow [SECURITY.md](SECURITY.md) instead: do not open a public issue with details.

## Have a change?

First open an issue as described above. Then create a branch named "category/short-description", in
[kebab-case](https://developer.mozilla.org/en-US/docs/Glossary/Kebab_case):

- `fix/my-bug-fix` for bug fixes
- `feature/new-feature` for new features
- `doc/add-readme` for documentation
- `issue/publish-pypi` for all other changes

Then open a pull request against `main`. Write "Closes #10" in its description, so that merging it closes the issue.
A change in behaviour needs a test that fails without it. A maintainer reviews every pull request.

## Rules for Lox

- **Your own work only.** Do not copy or adapt code from other security products, whatever their licence. Permissive
  libraries are fine when their licence is recorded in the part's README; ask before adding any other kind.
- **Say what is not caught.** If a change moves a limit, update [LIMITS.md](LIMITS.md) and the part's DESIGN.md. Put
  measured numbers in, with how they were measured.
- **Lox only watches.** Changes that publish on a command topic, or stop or block something, will not be accepted.

Contributions are accepted under the licence of this repository, Apache-2.0 (its section 5). There is nothing to sign.

## Stacked pull requests: land them through one

Large work may be reviewed as a stack of small pull requests, each based on the branch before it. Do not merge those one
by one into `main`: pointing a pull request at `main` dismisses its approvals, and deleting a base branch closes the ones
built on it for good. Instead:

1. Check that the last branch of the stack merges cleanly: `git merge-tree --write-tree origin/main <branch>`.
2. Open one landing pull request from it to `main` that lists all the others. It gets the final approval.
3. After it is merged, close the others with a comment that points to it, and only then delete the branches.

## Developing Lox

You need [uv](https://docs.astral.sh/uv/), and Docker with Compose for the simulated robots. From the top folder:

```sh
uv sync                        # everything for Release Proof, and the tools below
uv run pre-commit install      # once: checks and formats what you commit
```

**Tests.** Run those of the part you changed; the commands are under "Tests" in [README.md](README.md#tests). The Docker tests
of Release Proof need `docker pull registry:2` first, or they skip themselves. If you changed what gets installed, also run
`./build_packages.sh /tmp/lox-dist` (a new folder).

**Lint.** We use [`ruff`](https://docs.astral.sh/ruff/), and [actionlint](https://github.com/rhysd/actionlint) for the workflows:

```sh
uv run ruff check
uv run ruff format --check
actionlint
scripts/check_tree.sh
```

**Agent skill.** `plugin/` is what Claude Code and Codex install, from the same `SKILL.md`. If you change a command, an option, a rule or a
finding code, change the skill too: `uv run pytest tests` compares them. After any change in `plugin/`, raise `version` in both of
its `plugin.json` files, or people keep the old copy. `python3 scripts/build_codex_zip.py NEW_FILE.zip` builds the file for OpenAI's directory.

**Checks on a pull request:**

| Check | What it runs |
|---|---|
| `quality-gate` | Passes only if all tests, demos and package builds in `ci.yaml` pass |
| `ruff` | Lint and format of the Python code |
| `workflows` | actionlint, and `scripts/check_tree.sh`: no keys, no paths of a Mac's home folder, licence copies the same |
| `pip-audit` | Fails if the change adds a dependency version with a published security advisory |

## Releases (maintainers)

- Versions follow [semver](https://semver.org). `lox-security` and `lox-bagel` always carry the same one.
- Set `version` in `pyproject.toml` and `bagel_addon/addon/pyproject.toml`, run `uv lock` in both folders, and change the
  install commands in the READMEs and in `plugin/skills/ros2-robot-security/SKILL.md`. Merge that, then push the tag `vX.Y.Z`. The `pypi-publish` workflow tests and builds
  again, and waits for a maintainer to approve each of the two packages.
- A large release goes out as a prerelease first (`X.Y.0b1`, tag `vX.Y.0b1`), with written conditions for ending the beta.
- A single risky feature is labelled experimental where it is described, with what would end that, instead of holding back
  the release. Never mark a published release as a prerelease afterwards.
