"""Fixed Workspace REST operations. No caller-supplied HTTP methods, URLs or JSON patches."""

import re
from base64 import urlsafe_b64encode
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from email.policy import SMTP
from urllib.parse import quote

GMAIL = "https://gmail.googleapis.com/gmail/v1/users/me/"
CALENDAR = "https://www.googleapis.com/calendar/v3/"
PEOPLE = "https://people.googleapis.com/v1/"
TASKS = "https://tasks.googleapis.com/tasks/v1/"
DRIVE = "https://www.googleapis.com/drive/v3/files"
DOCS = "https://docs.googleapis.com/v1/documents"
SHEETS = "https://sheets.googleapis.com/v4/spreadsheets"
SLIDES = "https://slides.googleapis.com/v1/presentations"
MEET = "https://meet.googleapis.com/v2/spaces"
CHAT = "https://chat.googleapis.com/v1/spaces"


def text(size=256, pattern=None):
    spec = {"type": "string", "maxLength": size}
    if pattern:
        spec["pattern"] = pattern
    return spec


ID = text(256, r"[a-zA-Z0-9_-]+")
MAIL = text(64, r"[a-f0-9]{1,64}")
EMAIL = text(254, r"[a-zA-Z0-9_.+%-]+@[a-zA-Z0-9.-]+")
TITLE = text(500, r"[^\r\n]+")
BODY = text(16000)
IDS = {"type": "array", "items": ID, "maxItems": 30}
INDEX = {"type": "integer", "minimum": 1, "maximum": 10000000}
PAGE = {"page_token": text(512)}
TABLE = {
    "type": "array",
    "maxItems": 100,
    "items": {"type": "array", "maxItems": 50, "items": text(2000)},
}
CAL = text(512, r"[A-Za-z0-9_@+#-][A-Za-z0-9_.@+#-]*")
RANGE = text(256, r"[A-Za-z0-9_ '!:.$-]*[A-Za-z0-9]")
REGISTRY = {}


@dataclass(frozen=True)
class Operation:
    method: str
    path: str
    scope: str
    fields: dict
    required: tuple
    build: Callable[[dict], dict]
    description: str

    def url(self, args):
        return self.path.format_map(
            {k: quote(v, safe="") for k, v in args.items() if isinstance(v, str)}
        )


def register(
    name, method, path, scope, fields, build=lambda args: {}, *, optional=None, note=""
):
    REGISTRY[name] = Operation(
        method,
        path,
        scope,
        {**fields, **(optional or {})},
        tuple(fields),
        build,
        name.replace("_", " ").capitalize() + ". " + note,
    )


def page(args):
    return {
        "params": {"pageToken": args["page_token"]} if args.get("page_token") else {}
    }


def task(args):
    body = {k: args[k] for k in ("title", "notes", "due", "status") if k in args}
    if not body:
        raise ValueError("No task change supplied")
    return {"json": body}


def batch(change):
    return {"json": {"requests": [change]}}


def replace(args):
    return batch(
        {
            "replaceAllText": {
                "containsText": {"text": args["find"], "matchCase": True},
                "replaceText": args["replacement"],
            }
        }
    )


def labels(args):
    add, remove = args.get("add", []), args.get("remove", [])
    if not (add or remove) or set(add) & set(remove):
        raise ValueError("Select distinct labels")
    return {"json": {"addLabelIds": add, "removeLabelIds": remove}}


register("gmail_list_labels", "GET", GMAIL + "labels", "gmail.readonly", {})
register(
    "gmail_list_drafts",
    "GET",
    GMAIL + "drafts",
    "gmail.readonly",
    {},
    page,
    optional=PAGE,
)
register(
    "gmail_get_draft",
    "GET",
    GMAIL + "drafts/{draft_id}",
    "gmail.readonly",
    {"draft_id": ID},
)
register(
    "gmail_create_label",
    "POST",
    GMAIL + "labels",
    "gmail.modify",
    {"name": TITLE},
    lambda a: {"json": {"name": a["name"]}},
)
register(
    "gmail_modify_labels",
    "POST",
    GMAIL + "messages/{message_id}/modify",
    "gmail.modify",
    {"message_id": MAIL},
    labels,
    optional={"add": IDS, "remove": IDS},
    note="Remove INBOX to archive or UNREAD to mark read. Add STARRED to star.",
)
for action in ("trash", "untrash"):
    register(
        "gmail_" + action,
        "POST",
        GMAIL + "messages/{message_id}/" + action,
        "gmail.modify",
        {"message_id": MAIL},
    )
register(
    "gmail_attachment",
    "GET",
    GMAIL + "messages/{message_id}/attachments/{attachment_id}",
    "gmail.readonly",
    {"message_id": MAIL, "attachment_id": text(2048, r"[A-Za-z0-9_-]+")},
    note="Download a small attachment as base64url.",
)
register(
    "gmail_attachment_info",
    "GET",
    GMAIL + "messages/{message_id}",
    "gmail.readonly",
    {"message_id": MAIL},
    lambda a: {
        "params": {
            "format": "full",
            "fields": "payload(parts(filename,mimeType,body(attachmentId,size),parts(filename,mimeType,body(attachmentId,size))))",
        }
    },
)
register(
    "contacts_delete",
    "DELETE",
    PEOPLE + "people/{contact_id}:deleteContact",
    "contacts",
    {"contact_id": ID},
    note="Delete a saved contact by ID without the people/ prefix.",
)
register(
    "tasks_lists", "GET", TASKS + "users/@me/lists", "tasks", {}, page, optional=PAGE
)
register(
    "tasks_create_list",
    "POST",
    TASKS + "users/@me/lists",
    "tasks",
    {"title": TITLE},
    lambda a: {"json": {"title": a["title"]}},
)
task_path = TASKS + "lists/{list_id}/tasks"
task_fields = {"list_id": ID, "task_id": ID}
task_options = {
    "notes": text(8000),
    "due": text(40),
    "status": text(12, "completed|needsAction"),
}
register("tasks_list", "GET", task_path, "tasks", {"list_id": ID}, page, optional=PAGE)
register("tasks_get", "GET", task_path + "/{task_id}", "tasks", task_fields)
register(
    "tasks_create",
    "POST",
    task_path,
    "tasks",
    {"list_id": ID, "title": TITLE},
    task,
    optional=task_options,
)
register(
    "tasks_update",
    "PATCH",
    task_path + "/{task_id}",
    "tasks",
    task_fields,
    task,
    optional={"title": TITLE, **task_options},
)
register("tasks_delete", "DELETE", task_path + "/{task_id}", "tasks", task_fields)
register(
    "meet_create_space",
    "POST",
    MEET,
    "meetings.space.created",
    {},
    lambda a: {"json": {}},
)
register(
    "meet_get_space",
    "GET",
    MEET + "/{space_id}",
    "meetings.space.readonly",
    {"space_id": ID},
)
register(
    "meet_end_conference",
    "POST",
    MEET + "/{space_id}:endActiveConference",
    "meetings.space.created",
    {"space_id": ID},
    note="End an active meeting in an app-created space for all participants.",
)
register(
    "chat_list_spaces", "GET", CHAT, "chat.spaces.readonly", {}, page, optional=PAGE
)
register(
    "chat_list_messages",
    "GET",
    CHAT + "/{space_id}/messages",
    "chat.messages",
    {"space_id": ID},
    page,
    optional=PAGE,
)
register(
    "chat_send",
    "POST",
    CHAT + "/{space_id}/messages",
    "chat.messages",
    {"space_id": ID, "text": BODY},
    lambda a: {"json": {"text": a["text"]}},
)
CHAT_MESSAGE = text(256, r"[A-Za-z0-9_-]+(?:[.][A-Za-z0-9_-]+)*")
register(
    "chat_update",
    "PATCH",
    CHAT + "/{space_id}/messages/{message_id}",
    "chat.messages",
    {"space_id": ID, "message_id": CHAT_MESSAGE, "text": BODY},
    lambda a: {"params": {"updateMask": "text"}, "json": {"text": a["text"]}},
)
register(
    "chat_delete",
    "DELETE",
    CHAT + "/{space_id}/messages/{message_id}",
    "chat.messages",
    {"space_id": ID, "message_id": CHAT_MESSAGE},
)
file_path = DRIVE + "/{file_id}"
register(
    "drive_move",
    "PATCH",
    file_path,
    "drive",
    {"file_id": ID, "from_folder": ID, "to_folder": ID},
    lambda a: {
        "params": {"addParents": a["to_folder"], "removeParents": a["from_folder"]},
        "json": {},
    },
)
register(
    "drive_share",
    "POST",
    file_path + "/permissions",
    "drive",
    {"file_id": ID, "email": EMAIL, "role": text(10, "writer|reader|commenter")},
    lambda a: {
        "json": {"type": "user", "role": a["role"], "emailAddress": a["email"]},
        "params": {"sendNotificationEmail": "true"},
    },
    note="Grant access and email one recipient.",
)
for action in ("trash", "restore"):
    register(
        "drive_" + action,
        "PATCH",
        file_path,
        "drive",
        {"file_id": ID},
        lambda a, trash=action == "trash": {"json": {"trashed": trash}},
    )
for name, url in [("docs", DOCS), ("sheets", SHEETS), ("slides", SLIDES)]:
    register(
        name + "_create",
        "POST",
        url,
        "drive",
        {"title": TITLE},
        lambda a, sheet=name == "sheets": {
            "json": {"properties": {"title": a["title"]}}
            if sheet
            else {"title": a["title"]}
        },
    )
    register(name + "_get", "GET", url + "/{file_id}", "drive", {"file_id": ID})
    if name != "sheets":
        register(
            name + "_replace_text",
            "POST",
            url + "/{file_id}:batchUpdate",
            "drive",
            {"file_id": ID, "find": text(1000, r"[\s\S]+"), "replacement": BODY},
            replace,
            note="Replace every case-sensitive occurrence.",
        )
register(
    "docs_insert_text",
    "POST",
    DOCS + "/{file_id}:batchUpdate",
    "drive",
    {"file_id": ID, "index": INDEX, "text": BODY},
    lambda a: batch(
        {"insertText": {"location": {"index": a["index"]}, "text": a["text"]}}
    ),
)
register(
    "slides_add_slide",
    "POST",
    SLIDES + "/{file_id}:batchUpdate",
    "drive",
    {"file_id": ID},
    lambda a: batch(
        {
            "createSlide": {
                "slideLayoutReference": {"predefinedLayout": "TITLE_AND_BODY"}
            }
        }
    ),
)
register(
    "slides_insert_text",
    "POST",
    SLIDES + "/{file_id}:batchUpdate",
    "drive",
    {
        "file_id": ID,
        "object_id": text(64, r"[A-Za-z0-9_][-A-Za-z0-9_:]{4,63}"),
        "text": BODY,
    },
    lambda a: batch(
        {
            "insertText": {
                "objectId": a["object_id"],
                "text": a["text"],
                "insertionIndex": 0,
            }
        }
    ),
)
values = SHEETS + "/{file_id}/values/{range}"
register("sheets_read_range", "GET", values, "drive", {"file_id": ID, "range": RANGE})
register(
    "sheets_write_range",
    "PUT",
    values,
    "drive",
    {"file_id": ID, "range": RANGE, "values": TABLE},
    lambda a: {"params": {"valueInputOption": "RAW"}, "json": {"values": a["values"]}},
    note="Write a rectangular array of literal strings in A1 notation.",
)
register(
    "sheets_clear_range",
    "POST",
    values + ":clear",
    "drive",
    {"file_id": ID, "range": RANGE},
    lambda a: {"json": {}},
)


def validate(value, spec):
    kind = spec["type"]
    if kind == "object":
        if (
            not isinstance(value, dict)
            or set(value) - set(spec["properties"])
            or set(spec.get("required", [])) - set(value)
        ):
            raise ValueError("Invalid Google tool fields")
        for key, item in value.items():
            validate(item, spec["properties"][key])
    elif kind == "array":
        if not isinstance(value, list) or len(value) > spec["maxItems"]:
            raise ValueError("Invalid Google tool list")
        for item in value:
            validate(item, spec["items"])
    elif kind == "string":
        if (
            not isinstance(value, str)
            or len(value) > spec.get("maxLength", 512)
            or "\x00" in value
            or ("pattern" in spec and not re.fullmatch(spec["pattern"], value))
        ):
            raise ValueError("Invalid Google tool text")
    elif kind == "integer":
        if type(value) is not int or not spec["minimum"] <= value <= spec["maximum"]:
            raise ValueError("Invalid Google tool limit")
    else:
        raise ValueError("Unsupported Google tool field")


def timestamp(value):
    result = datetime.fromisoformat(value)
    if "T" not in value or result.tzinfo is None:
        raise ValueError("Use an RFC3339 time with an explicit offset")
    return result


def mail(a):
    message = EmailMessage(policy=SMTP)
    message["To"] = a["to"]
    message["Subject"] = a["subject"]
    message.set_content(a["body"])
    return {"json": {"raw": urlsafe_b64encode(message.as_bytes()).decode("ascii")}}


def event(a):
    start, end = timestamp(a["start"]), timestamp(a["end"])
    if start >= end:
        raise ValueError("Event must end after it starts")
    return {
        "json": {
            "summary": a["title"],
            "start": {"dateTime": a["start"]},
            "end": {"dateTime": a["end"]},
        }
    }


def search(a):
    return {"params": {**page(a)["params"], "q": a["query"]}}


register(
    "gmail_search",
    "GET",
    GMAIL + "messages",
    "gmail.readonly",
    {"query": text(512)},
    search,
    optional=PAGE,
)
register(
    "gmail_read",
    "GET",
    GMAIL + "messages/{message_id}",
    "gmail.readonly",
    {"message_id": MAIL},
)
register(
    "gmail_send",
    "POST",
    GMAIL + "messages/send",
    "gmail.send",
    {"to": EMAIL, "subject": TITLE, "body": BODY},
    mail,
    note="Send plain text to one address.",
)
events = CALENDAR + "calendars/{calendar_id}/events"
register(
    "calendar_events",
    "GET",
    events,
    "calendar.events",
    {"calendar_id": CAL, "after": text(40)},
    lambda a: {
        "params": {
            **page(a)["params"],
            "timeMin": timestamp(a["after"]).isoformat(),
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": 20,
        }
    },
    optional=PAGE,
    note="Use primary or a calendar ID and an RFC3339 after time.",
)
register(
    "calendar_create",
    "POST",
    events,
    "calendar.events",
    {"calendar_id": CAL, "title": TITLE, "start": text(40), "end": text(40)},
    event,
    note="Supply offset-aware RFC3339 timestamps.",
)
register(
    "calendar_rename",
    "PATCH",
    events + "/{event_id}",
    "calendar.events",
    {"calendar_id": CAL, "event_id": ID, "title": TITLE},
    lambda a: {"json": {"summary": a["title"]}},
)
register(
    "calendar_cancel",
    "DELETE",
    events + "/{event_id}",
    "calendar.events",
    {"calendar_id": CAL, "event_id": ID},
    lambda a: {"params": {"sendUpdates": "all"}},
    note="Notify guests. A recurring master ID cancels the series.",
)
register(
    "contacts_list",
    "GET",
    PEOPLE + "people/me/connections",
    "contacts",
    {},
    lambda a: {
        "params": {
            **page(a)["params"],
            "personFields": "names,emailAddresses,phoneNumbers",
            "pageSize": 30,
        }
    },
    optional=PAGE,
)
register(
    "contacts_create",
    "POST",
    PEOPLE + "people:createContact",
    "contacts",
    {"given_name": TITLE, "email": EMAIL},
    lambda a: {
        "json": {
            "names": [{"givenName": a["given_name"]}],
            "emailAddresses": [{"value": a["email"]}],
        }
    },
)
register(
    "drive_search",
    "GET",
    DRIVE,
    "drive",
    {"query": text(512)},
    search,
    optional=PAGE,
    note="Use Drive query syntax, for example trashed = false.",
)
register("drive_metadata", "GET", file_path, "drive", {"file_id": ID})
register(
    "drive_rename",
    "PATCH",
    file_path,
    "drive",
    {"file_id": ID, "name": TITLE},
    lambda a: {"json": {"name": a["name"]}},
)
records = "https://meet.googleapis.com/v2/conferenceRecords"
register(
    "meet_records", "GET", records, "meetings.space.readonly", {}, page, optional=PAGE
)
for kind in ("participants", "transcripts"):
    register(
        "meet_" + kind,
        "GET",
        records + "/{record_id}/" + kind,
        "meetings.space.readonly",
        {"record_id": ID},
        page,
        optional=PAGE,
    )
register(
    "meet_entries",
    "GET",
    records + "/{record_id}/transcripts/{transcript_id}/entries",
    "meetings.space.readonly",
    {"record_id": ID, "transcript_id": ID},
    page,
    optional=PAGE,
)
