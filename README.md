# Local Tool Gateway

Give multiple AI agents the same tools without configuring each integration in every client. LTG runs as a local [Model Context Protocol](https://modelcontextprotocol.io/) server over standard input and output. **Every tool is optional. A new installation exposes zero tools.**

[Tool reference](https://github.com/gregoryhorn/ltg/blob/reference/README.md) · [Contribute](CONTRIBUTING.md) · [Report an issue](https://github.com/gregoryhorn/ltg/issues/new/choose) · [MIT license](LICENSE)

![Local Tool Gateway: agents connect to a common catalog of optional tools](docs/ltg.png)

## Installation

With [uv](https://docs.astral.sh/uv/getting-started/installation/) and Git installed:

```sh
uv tool install --python 3.13 git+https://github.com/gregoryhorn/ltg.git
ltg list
```

Or run `pip install git+https://github.com/gregoryhorn/ltg.git` in a Python 3.11+ virtual environment. If your client cannot find `ltg`, use the full path to the installed executable.

Try one tool locally without credentials or network requests:

```sh
printf '{}' | ltg --enable gateway_status call gateway_status
```

The response lists only `gateway_status`. `ltg list` is a local configuration aid: it shows all names and whether each is on or off. Agents see only enabled tools.

## Connect an agent

Add this entry to a client that accepts MCP stdio configuration. Reuse it in other clients or choose a different set for each.

```json
{
  "mcpServers": {
    "ltg": {
      "command": "ltg",
      "args": ["--enable", "gateway_status,web-extract", "serve"]
    }
  }
}
```

For `web-extract`, install the `extract` extra first. For example, to install with all optional Python dependencies:

```sh
uv tool install --force --python 3.13 'local-tool-gateway[extract,browser,youtube] @ git+https://github.com/gregoryhorn/ltg.git'
```

Installing extras **does not grant access**. For browser automation, set `LTG_CHROME` to the absolute path of a compatible Chrome executable. Other integrations may require their own CLI, account or local service. See the [generated guide](https://github.com/gregoryhorn/ltg/blob/reference/README.md) for setup, input schemas, examples, outputs and limits.

## Select tools

Set `LTG_ENABLE` to comma-separated names or use `--enable` before the command to replace it. An empty string disables everything. Unknown names stop startup. Restart the MCP process after changes.

| Optional group | What it enables |
| --- | --- |
| `@core` | Status and local usage statistics |
| `@web` | SearXNG search, text extraction and browser automation |
| `@workspace` | Gmail, Calendar, Drive and public YouTube metadata |
| `@android` | Android device operations |
| `@compute` | Model and image operations |
| `@youtube` | Private video upload |

Use exact names to avoid automatically including new tools added to a group. For example, `ltg --enable google_youtube serve` enables public metadata without uploads or Workspace access. Workspace tools can write data. Enable them only for trusted clients.

Each client launches its own process. Only `gateway_usage` turns on the gateway’s SQLite metrics, shared under `~/.local/state/ltg` unless `LTG_STATE` is set. Adapters can maintain their own job state. There is no public listener or hosted account required by LTG itself. See [security guidance](SECURITY.md).

## Keeping docs current

`ltg docs` prints the full manual offline. GitHub Actions checks every registered tool and example on pull requests, then publishes the generated reference after successful checks on `main`. Edit the adapter guides, not the generated branch.
