"""Fixed native Workspace actions. No arbitrary CLI options, paths or account selection."""
import json
from pathlib import Path
import tempfile
import subprocess

from jsonschema import Draft202012Validator

# Input names from installed gwscli help. ! required, [] repeat, ? boolean, # integer.
ACTIONS = {
    'gmail': {
        'apply_sensitive_message_label': '!labelOption !messageId',
        'apply_sensitive_thread_label': '!labelOption !threadId',
        'create_draft': 'attachments[] bcc[] body cc[] htmlBody includeSignature? replyToMessageId subject to[]',
        'create_filter': '!action !criteria',
        'create_label': 'autoCreateParentLabels? color colorPreset !displayName labelListVisibility messageListVisibility',
        'forward': 'attachments[] bcc[] cc[] forwardText htmlBody includeSignature? !messageId to[]',
        'get_draft': '!draftId messageFormat',
        'get_message': 'messageFormat !messageId',
        'get_thread': 'messageFormat !threadId',
        'label_message': '!labelIds[] !messageId',
        'label_thread': '!labelIds[] !threadId',
        'list_drafts': 'pageSize# pageToken query view',
        'list_filters': 'pageSize# pageToken',
        'list_labels': '',
        'mark_message_spam': '!messageId',
        'mark_thread_spam': '!threadId',
        'reply': 'attachments[] bcc[] body cc[] htmlBody includeSignature? !messageId replyAll? to[]',
        'search_threads': 'includeTrash? pageSize# pageToken query view',
        'send_message': 'attachments[] bcc[] body cc[] draftId htmlBody includeSignature? replyThreadId replyToMessageId subject to[]',
        'trash_message': '!messageId',
        'trash_thread': '!threadId',
        'unlabel_message': '!labelIds[] !messageId',
        'unlabel_thread': '!labelIds[] !threadId',
        'unmark_message_spam': '!messageId',
        'unmark_thread_spam': '!threadId',
        'untrash_message': '!messageId',
        'untrash_thread': '!threadId',
        'update_draft': 'attachments[] bcc[] body cc[] !draftId htmlBody subject to[]',
        'update_label': 'color colorPreset displayName !labelId labelListVisibility messageListVisibility',
        'update_message_labels': 'addLabelIds[] !messageId removeLabelIds[]',
    },
    'calendar': {
        'create_event': 'addGoogleMeetUrl? allDay? attachments[] attendeeEmails[] attendees[] availability calendarId colorId description !endTime eventType googleMeetUrl guestPermissions location notificationLevel overrideReminders[] recurrenceData[] !startTime !summary timeZone useDefaultReminders? visibility workingLocationProperties',
        'delete_event': 'calendarId !eventId notificationLevel',
        'get_event': 'calendarId !eventId',
        'list_calendars': 'pageSize# pageToken',
        'list_events': 'calendarId endTime eventType[] eventTypeFilter[] fullText orderBy pageSize# pageToken startTime timeZone',
        'respond_to_event': 'calendarId !eventId notificationLevel responseComment !responseStatus',
        'search_events': 'pageSize# pageToken !query',
        'suggest_time': '!attendeeEmails[] durationMinutes# !endTime preferences !startTime timeZone',
        'update_event': 'addGoogleMeetUrl? addedAttachments[] addedAttendeeEmails[] addedAttendees[] allDay? availability calendarId colorId description endTime !eventId googleMeetUrl guestPermissions location notificationLevel overrideReminders[] removedAttachmentFileUrls[] removedAttendeeEmails[] startTime summary timeZone useDefaultReminders? visibility',
    },
    'drive': {
        'add_comment_reply': '!commentId !fileId !replyContent',
        'copy_file': '!fileId parentId pregeneratedId title',
        'create_file': 'addAppProperties[] base64Content contentMimeType disableConversionToGoogleType? filePath inheritedPermissionsDisabled? mimeType parentId pregeneratedId textContent !title',
        'download_file_content': 'exportMimeType !fileId revisionId',
        'get_file_metadata': 'excludeContentSnippets? !fileId includeExternalityState? includeRichMetadata? snippetVerbosity',
        'get_file_permissions': '!fileId',
        'get_shared_drive_metadata': '!sharedDriveId',
        'list_file_revisions': '!fileId',
        'list_recent_files': 'excludeContentSnippets? includeExternalityState? orderBy pageSize# pageToken snippetVerbosity',
        'list_shared_drives': 'pageSize# pageToken query',
        'read_file_content': '!fileId includeComments?',
        'request_access': 'emailMessage !fileId !role',
        'resolve_comment_thread': '!commentId !fileId !operation',
        'search_files': 'excludeContentSnippets? includeExternalityState? includeRichMetadata? orderBy pageSize# pageToken query snippetVerbosity',
        'share_file': 'chatSpaceId emailAddress expirationTime !fileId permissionId !role',
        'trash_file': '!fileId',
        'update_file': 'description downloadRestriction etag !fileId folderColorRgb inheritedPermissionsDisabled? parentId readOnly? readOnlyReason removeAppProperties[] starred? title upsertAppProperties[] writersCanShare?',
        'upload_file_revision': 'base64Content !contentMimeType etag !fileId filePath textContent',
    },
}
TRANSFER = Path.home() / 'Downloads' / 'LTG'


def schema(service, action):
    fields, required = {}, []
    for spec in ACTIONS[service][action].split():
        key = spec.lstrip('!').rstrip('[]?#')
        if spec.startswith('!'):
            required.append(key)
        if spec.endswith('[]'):
            field = dict(type='array', minItems=1, items={'type': ['string', 'object']})
        elif spec.endswith('?'):
            field = dict(type='boolean')
        elif spec.endswith('#'):
            field = dict(type='integer', minimum=1)
        else:
            field = dict(type='string')
        if key == 'filePath':
            field.update(pattern=r'^[^/\\]+$', description='Filename in ~/Downloads/LTG on Linux')
        fields[key] = field
    return dict(type='object', properties=fields, required=required, additionalProperties=False)


def arguments(service, action, params):
    if not Draft202012Validator(schema(service, action)).is_valid(params):
        raise ValueError
    argv = []
    for key, raw in params.items():
        if key == 'filePath':
            path = TRANSFER / raw
            if TRANSFER.is_symlink() or path.is_symlink() or not path.is_file() or path.resolve().parent != TRANSFER.resolve():
                raise ValueError
            raw = str(path)
        for value in raw if isinstance(raw, list) else [raw]:
            text = value if isinstance(value, str) else json.dumps(value, separators=(',', ':'))
            if chr(0) in text or len(text.encode()) > 125000:
                raise ValueError
            argv.append(f'--{key}={text}')
    return argv


def execute(service, args, binary, config):
    action = args['action']
    try:
        if action == 'describe' and set(args) == {'action', 'operation'}:
            return dict(ok=True, data=schema(service, args['operation']))
        if set(args) - {'action', 'params', 'preview'}:
            raise ValueError
        flags = arguments(service, action, args.get('params', {}))
    except (KeyError, TypeError, ValueError, OSError):
        return dict(ok=False, error='Invalid arguments or file. Use describe with operation.')
    if args.get('preview'):
        return dict(ok=True, preview=True, submitted=False, operation=action, fields=sorted(args.get('params', {})))
    download = action == 'download_file_content'
    try:
        with tempfile.TemporaryDirectory(prefix='ltg-workspace-') as tmp:
            env = dict(HOME=str(Path.home()), PATH='/usr/bin:/bin', TMPDIR=tmp, XDG_CONFIG_HOME=str(config))
            if download:
                if TRANSFER.is_symlink():
                    raise ValueError
                TRANSFER.mkdir(parents=True, exist_ok=True, mode=0o700)
                destination = Path(tempfile.mkdtemp(dir=TRANSFER, prefix='drive-')) / 'download.bin'
                flags.append('--destinationPath=' + str(destination))
            proc = subprocess.run([str(binary), service, action, *flags], env=env, cwd=tmp,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  timeout=35, check=True)
            if download:
                return dict(ok=True, path=str(destination), bytes=destination.stat().st_size)
            if len(proc.stdout) > 512 * 1024:
                raise ValueError
            data = json.loads(proc.stdout)
            if not isinstance(data, dict) or data.get('isError') or 'error' in data:
                raise ValueError
            return dict(ok=True, data=data)
    except (ValueError, OSError, subprocess.SubprocessError):
        if download and 'destination' in locals():
            destination.unlink(missing_ok=True)
            destination.parent.rmdir()
        return dict(ok=False, error='Workspace result unconfirmed. Check permissions and current state before retrying. Do not repeat automatically.')
