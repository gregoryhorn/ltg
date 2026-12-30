"""One allowlist for discovery, MCP calls and the local CLI."""
import argparse
import asyncio
import inspect
import json
import os
import sys
import time
from importlib import import_module
from jsonschema import Draft202012Validator, FormatChecker
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server
from . import core

GROUPS = dict(core='core', web='web', workspace='google_tools', android='android', compute='compute', youtube='youtube')


def catalog():
    entries = {}
    for group, module in GROUPS.items():
        adapter = import_module('.' + module, __package__)
        for name, spec in adapter.TOOLS.items():
            if name in entries or name != spec['name']:
                raise ValueError(f'Invalid registration: {name}')
            entries[name] = (group, adapter, types.Tool(**spec))
    return entries


def select(entries, config):
    keys = {s.strip() for s in config.split(',') if s.strip()}
    if keys - set(entries) - {'@' + g for g in GROUPS}:
        raise ValueError('Unknown tool or group. Run ltg list for valid names.')
    return {k:v for k,v in entries.items() if k in keys or '@' + v[0] in keys}


def validator(schema):
    return Draft202012Validator(schema, format_checker=FormatChecker())


async def invoke(enabled, name, args):
    if name not in enabled:
        return dict(ok=False, error='Unknown or disabled tool')
    group, adapter, spec = enabled[name]
    start = time.monotonic()
    try:
        if not validator(spec.inputSchema).is_valid(args):
            result = dict(ok=False, error='Invalid arguments. See ltg docs for the schema.')
        elif name == 'gateway_status':
            result = dict(ok=True, enabled=sorted(enabled))
        elif name == 'gateway_usage':
            result = dict(ok=True, usage=await asyncio.to_thread(core.metrics))
        elif inspect.iscoroutinefunction(adapter.call):
            result = await adapter.call('local', name, args)
        else:
            result = await asyncio.to_thread(adapter.call, 'local', name, args)
    except ImportError:
        result = dict(ok=False, error='Missing dependency. Check the installation extras in ltg docs.')
    except Exception:
        result = dict(ok=False, error='Tool failed. Check setup and verify state before retrying.')
    if 'gateway_usage' in enabled:
        try:
            await asyncio.to_thread(core.metrics, (name, bool(result.get('ok')), (time.monotonic()-start)*1000))
        except (OSError, core.sqlite3.Error):
            result['warning'] = 'Metrics unavailable'
    return result


async def serve(enabled):
    server = Server('ltg')

    @server.list_tools()
    async def tools():
        return [spec for _, _, spec in enabled.values()]

    @server.call_tool(validate_input=False)
    async def run(name, arguments):
        result = await invoke(enabled, name, arguments)
        return types.CallToolResult(isError=not result.get('ok'),
            content=[types.TextContent(type='text', text=json.dumps(result))])

    async with stdio_server() as (reader, writer):
        await server.run(reader, writer, server.create_initialization_options())


async def execute(options, enabled):
    try:
        if options.command == 'serve':
            await serve(enabled)
            return 0
        result = await invoke(enabled, options.name, json.load(sys.stdin))
        print(json.dumps(result, indent=2))
        return 0 if result.get('ok') else 1
    finally:
        browser = sys.modules.get('ltg.browser')
        if browser:
            await browser.shutdown()


def main():
    parser = argparse.ArgumentParser(description='Local Tool Gateway. No tools enabled by default.')
    parser.add_argument('--enable', default=os.getenv('LTG_ENABLE', ''), help='Comma-separated tool names or @groups; replaces LTG_ENABLE')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('serve', help='Start an MCP stdio server')
    sub.add_parser('list', help='Show available tools and selection')
    sub.add_parser('docs', help='Print complete Markdown reference')
    sub.add_parser('call', help='Read a JSON object from stdin').add_argument('name')
    activity = sub.add_parser('hermes-activity', help='Apply the inline activity integration to Hermes source')
    activity.add_argument('checkout', help='Path to the Hermes Agent Git checkout')
    activity.add_argument('--check', action='store_true', help='Check without writing files')
    activity.add_argument('--revert', action='store_true', help='Remove the unchanged integration')
    options = parser.parse_args()
    if options.command == 'hermes-activity':
        from .hermes_activity import apply
        try:
            return apply(options.checkout, check=options.check, revert=options.revert)
        except ValueError as error:
            parser.error(str(error))
    entries = catalog()
    if options.command == 'docs':
        from .reference import render
        print(render(entries))
        return
    try:
        enabled = select(entries, options.enable)
        if options.command == 'list':
            for name, (group, _, _) in entries.items():
                print('on ' if name in enabled else 'off', '@' + group, name)
            return
        return asyncio.run(execute(options, enabled))
    except ValueError as error:
        parser.error(str(error))


if __name__ == '__main__':
    sys.exit(main())
