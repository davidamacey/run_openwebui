# Contributing

Bug reports and pull requests are welcome. Report security problems as [`SECURITY.md`](SECURITY.md) describes, not in a public issue.

By submitting a contribution you agree that it is your own work (or that you have the right to submit it) and that it is licensed under the [GNU Affero General Public License v3.0](LICENSE), like the rest of the repository.

## Set up and check

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt pre-commit ruff==0.17.6
.venv/bin/pre-commit install --hook-type pre-commit --hook-type pre-merge-commit --hook-type commit-msg --hook-type pre-push
.venv/bin/pre-commit run --all-files
.venv/bin/pre-commit run --all-files --hook-stage pre-push
.venv/bin/pytest tests/hearth/unit tests/gate -m "not wave and not checkout"
```

The tests need no GPU and no running stack. Tests marked `checkout` read our Open WebUI branch or the `claude-setup` kit, which are not public; leave them out as above. The [developer guide](https://davidamacey.github.io/run_openwebui/docs/developer-guide/developing) says where each part of Hearth lives.

## Pull requests

- Branch from `main` and target `main`.
- Use [conventional commits](https://www.conventionalcommits.org/): `<type>(<scope>): <summary>`, one concern per commit. Do not skip hooks.
- Add a test for new behaviour, change the documentation in the same commit and add a line under `Unreleased` in [`CHANGELOG.md`](CHANGELOG.md).
- This repository is public: no network addresses, host names, e-mail addresses, device ids or keys, in files or in logs you paste.
