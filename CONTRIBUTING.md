# Contributing to LTG

Start with a [bug report or proposal](https://github.com/gregoryhorn/ltg/issues/new/choose). Search for duplicates first. Describe one workflow, its expected result and any new access. Discuss new integrations or breaking changes before building. Small documentation fixes can go straight to a PR.

1. Fork the repository and branch from `main`. Keep one change per PR.
2. In a Python 3.11+ virtual environment, run `pip install -e '.[browser,extract,youtube]'`.
3. Add adapters under `ltg/` and register the group in `ltg/cli.py`. Provide `TOOLS` with MCP schemas, `call(owner, name, args)` returning a JSON object with a boolean `ok`, and a `GUIDES` entry per tool with `setup`, `example`, `result` and `limits`. Keep optional imports lazy. Never enable a tool by default.
4. Validate inputs, constrain external operations and describe costs and writes. Do not log payloads or credentials. Include offline tests for successful calls and refusals.
5. Run `python -m unittest discover -s tests` and `ltg docs`. Fix missing documentation or invalid examples at the source. Do not edit the generated reference branch.
6. Link the issue, explain compatibility and paste redacted results in the PR. Maintainers triage by reproducibility, usefulness and scope. Respond to review comments in the thread. Contributor PRs need passing checks, code-owner approval and resolved discussions before squash merge.

By contributing you agree to license your contribution under the [MIT license](LICENSE). Follow the [code of conduct](CODE_OF_CONDUCT.md).
