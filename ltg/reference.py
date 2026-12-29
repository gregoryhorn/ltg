"""Generate the public manual from the same registrations used by MCP."""
import json
from jsonschema import Draft202012Validator
from .cli import validator
from .workspace_actions import ACTIONS, schema


def block(obj):
    return '```json\n' + json.dumps(obj, indent=2, sort_keys=True) + '\n```'


def render(entries):
    lines = ['# Local Tool Gateway · tool reference',
             '[Installation and configuration](https://github.com/gregoryhorn/ltg#installation)',
             'Every tool is optional. Choose individual names or explicit @groups. Examples show JSON input. Check `ok` before using results.']
    lines.append('\n'.join(f'- [{name}](#{name}) · @{group}' for name,(group,_,_) in entries.items()))
    for name, (group, adapter, spec) in entries.items():
        guide = adapter.GUIDES[name]
        if not all(isinstance(t, str) and t.strip() for t in (spec.description, guide['setup'], guide['result'], guide['limits'])):
            raise ValueError('Missing documentation: ' + name)
        Draft202012Validator.check_schema(spec.inputSchema)
        validator(spec.inputSchema).validate(guide['example'])
        lines.extend([f'## {name}', spec.description, f'**Enable:** `ltg --enable {name} serve` or group `@{group}`.',
                      '**Setup:** ' + guide['setup'], '**Example**', block(guide['example']),
                      '**Returns:** ' + guide['result'], '**Limits and side effects:** ' + guide['limits'],
                      '<details><summary>Input schema</summary>', block(spec.inputSchema), '</details>'])
        service = name.removeprefix('google_')
        for action in ACTIONS.get(service, {}):
            lines.extend([f'<details><summary>{action} · params</summary>', block(schema(service, action)), '</details>'])
    return '\n\n'.join(lines)
