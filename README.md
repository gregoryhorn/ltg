# Local Tool Gateway

Let your AI client read public pages, search a SearXNG instance, or use tools you run locally. LTG is a self-hosted [Model Context Protocol](https://modelcontextprotocol.io/) server over standard input and output. It runs on your machine; there’s no LTG account or hosted service. You choose which tools each client can see. Nothing is enabled by default.

[Tool reference](https://github.com/gregoryhorn/ltg/blob/reference/README.md) · [Contribute](CONTRIBUTING.md) · [Report an issue](https://github.com/gregoryhorn/ltg/issues/new/choose) · [MIT license](LICENSE)

![Local Tool Gateway: agents connect to a common catalog of optional tools](docs/ltg.png)

## Quick start: read a public page

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Git](https://git-scm.com/install/), then run this on Linux, macOS, or Windows. The `extract` extra is included in the install command. This example does not need a browser, API key, or search server.

```sh
uv tool install --python 3.13 'local-tool-gateway[extract] @ git+https://github.com/gregoryhorn/ltg.git'
```

Try it outside an AI client first (Bash, Zsh, or PowerShell):

```sh
echo '{"url":"https://docs.python.org/3/library/pathlib.html"}' | ltg --enable web-extract call web-extract
```

You should get `"ok": true`, the final URL, a `text` field containing the Python documentation, and a `truncated` flag. Extraction needs outbound access to public IPv4 HTTP(S) sites. For a check that makes no network request, run `echo '{}' | ltg --enable gateway_status call gateway_status` instead.

If `ltg` is not found, run `uv tool update-shell`, then open a new terminal. For a GUI client, use the full executable path: `command -v ltg` in Bash/Zsh or `(Get-Command ltg).Source` in PowerShell. You can also install the same package specification with `pip install` in a Python 3.11+ virtual environment.

## Connect an agent

Add this entry to a client that accepts `mcpServers` configuration, such as Claude Desktop, then restart the client. In a client with an MCP settings form, choose **stdio**, use `ltg` as the command, and supply the same arguments.

```json
{
  "mcpServers": {
    "ltg": {
      "command": "ltg",
      "args": ["--enable", "web-extract", "serve"]
    }
  }
}
```

Try: **“Use `web-extract` to read `https://docs.python.org/3/library/pathlib.html` and explain the difference between pure and concrete paths.”** Only `web-extract` is available to the client in this example. If the client can’t find LTG, replace `command` with the full executable path; use forward slashes or escaped backslashes in Windows JSON paths.

### Rich activity in Hermes Desktop

The optional [Hermes Desktop integration](docs/hermes-activity.md) replaces supported LTG rows in the chat with inline result cards. It is included in the LTG package; it requires a compatible Hermes source checkout and a client rebuild. LTG does not modify your installed app or MCP settings.

## Select tools

Run `ltg list` to see the catalogue and selection. Set `LTG_ENABLE` to comma-separated names, or override it with `--enable` before the command. An empty string disables everything. Unknown names stop startup. Restart the MCP process after changes.

| Optional group | What it enables |
| --- | --- |
| `@core` | Status and local usage statistics |
| `@web` | SearXNG search, text extraction and browser automation |
| `@workspace` | Gmail, Calendar, Drive and public YouTube metadata |
| `@android` | Android device operations |
| `@compute` | Model and image operations |
| `@youtube` | Private video upload |

Use exact names to avoid automatically including new tools added to a group. For example, `ltg --enable google_youtube serve` enables public metadata without uploads or Workspace access. Workspace tools can write data. Enable them only for trusted clients.

Tools beyond extraction are bring-your-own setup: `web-search` needs a trusted SearXNG instance with JSON enabled; `web-browse` needs the `browser` extra and compatible Chrome; Google, Android, model, and image tools need the accounts, devices, or services specified in the [tool reference](https://github.com/gregoryhorn/ltg/blob/reference/README.md). Installing extras does not enable tools or grant permissions. `ltg docs` shows the full setup and limits for your installed version.

Each client launches its own process. Only `gateway_usage` turns on the gateway’s SQLite metrics, shared under `~/.local/state/ltg` unless `LTG_STATE` is set. Adapters can maintain their own job state. There is no public listener or hosted account required by LTG itself. See [security guidance](SECURITY.md).

## Keeping docs current

`ltg docs` prints the full manual offline. GitHub Actions checks every registered tool and example on pull requests, then publishes the generated reference after successful checks on `main`. Edit the adapter guides, not the generated branch.
