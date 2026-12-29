# Workspace Guard for Hermes

Ask Hermes to find a message, check a calendar or read a spreadsheet. Reads run automatically. When you ask for a change, Hermes prepares **one proposal**. Type its `/gcheck` command in the same chat to inspect the Google account, action and fields. Choose **Approve once** or **Deny** in the Hermes picker.

For example, ask “Create a task list called Travel on my secondary account.” A review looks like this with sample data.

```text
Google change for sample@example.test (secondary)
Tasks create list.
title: "Travel"

Deny    Approve once
```

This community plugin uses the Python SDK in Hermes Agent 1.1.2 or later. It has no additional Python packages, external approval service, shell commands, background jobs, telemetry or self-updater.

## Install and connect

1. Install the repository in a **trusted, single-user Hermes profile**. For reproducible installs, append `--ref` and the full Git commit SHA you reviewed to the install command.

   ```sh
   hermes plugins install DEADSEC-SECURITY/hermes-workspace-guard --enable
   hermes plugins config workspace-guard
   ```

2. In your [Google Cloud project](https://console.cloud.google.com/), enable the Google APIs you intend to use. Configure the OAuth consent screen and add your account as a test user if needed. Create your own [Desktop app OAuth client](https://developers.google.com/identity/protocols/oauth2/native-app). Set `WORKSPACE_GUARD_CLIENT_ID` and `WORKSPACE_GUARD_CLIENT_SECRET` through Hermes plugin configuration. Keep the secret out of chat and source control.
3. Sign in from a terminal on the Hermes host. Follow the Google consent screen and Hermes loopback instructions. Use the second command only for a second Google account.

   ```sh
   hermes auth add workspace-guard:primary
   hermes auth add workspace-guard:secondary
   ```

4. Chat is optional. For supported accounts, configure the Google Chat API and sign in separately with `hermes auth add workspace-guard:primary-chat` or `hermes auth add workspace-guard:secondary-chat`. Select the matching Google account. The Chat grants are independent and may point to different identities. Always check the address on a proposal.
5. Start a fresh Hermes chat. Type `/gcheck accounts` to check local grant status. Try “List my task lists on primary” before proposing a change. Use `hermes auth status workspace-guard:primary` or `hermes auth logout workspace-guard:primary` to inspect or remove a grant. Repeat for each slot. You can also revoke access in your Google Account.

## Service settings

In Hermes Desktop, open **Settings → Plugins → Workspace Guard** or run `hermes plugins config workspace-guard`. Each service has three choices shared by both account slots.

| Setting | Reads | Changes |
| --- | --- | --- |
| `off` | Blocked | Blocked |
| `read` | Automatic | Blocked |
| `ask` (default) | Automatic | One decision per proposal |

These limits apply to this plugin's operations. They do not narrow the underlying Google grant, restrict other tools, or prevent related services from sharing data. For example, Drive can list Docs files. Only connect accounts you trust this Hermes profile to read. Anyone who can use that profile may be able to access its data.

| Service | Examples |
| --- | --- |
| Gmail | Search, read plain text, inspect drafts, send, label, archive and trash |
| Calendar | List, create, rename or cancel events |
| Contacts | List, create and delete contacts through People |
| Drive | Find files, read metadata, move, rename, share, trash and restore |
| Docs | Get, create, insert or replace text |
| Sheets | Read, write literal values and clear ranges |
| Slides | Get, create, add slides and edit text |
| Tasks | List, create, change and delete tasks |
| Meet | View records and transcript entries, create a space and end a conference |
| Chat | List spaces and messages, send, update and delete messages |

Ask Hermes to call `workspace_catalog` for all operations or pass an operation name for its field schema. `workspace_read` accepts only fixed GET operations. `workspace_propose` stages a single change and returns a review command. Neither tool accepts a decision, URL, OAuth token or HTTP method.

## What happens to your data

- Hermes manages sign-in and refresh in the active profile. OAuth uses accounts.google.com and oauth2.googleapis.com. The plugin uses the SDK OAuth service for requests to www.googleapis.com, gmail.googleapis.com, people.googleapis.com, tasks.googleapis.com, docs.googleapis.com, sheets.googleapis.com, slides.googleapis.com, meet.googleapis.com and optionally chat.googleapis.com. The exact client declarations are in [plugin.yaml](plugin.yaml).
- The main grant requests email identity, Gmail modify, Calendar events, Contacts, full Drive (including Docs, Sheets and Slides), Tasks and Meet space access. Optional Chat requests email identity, space listing and messages. Google or an administrator may restrict these permissions. Check [Google’s scope list](https://developers.google.com/identity/protocols/oauth2/scopes) before connecting.
- Requested data goes to Hermes and can enter model context, transcripts and the chat channel. The plugin reads Google account identity during proposal and review and checks it again after approval. Never approve a preview you cannot fully see. A change may send notifications or affect other people.
- Proposal contents, email, Google account ID and chat identifiers are stored in a profile-local SQLite file, `proposals.sqlite3`, under the plugin data directory. Proposals expire after five minutes. Expired rows are purged on the next proposal or review, so unused records can remain on disk until then. Protect the profile and its backups.
- Only the originating local session or direct message can review a proposal. Review consumes it before asking. A missing picker, timeout, denial or changed permissions blocks execution. Group chats and scheduled runs cannot approve. There is no standing grant. If delivery is uncertain, check Google before trying again. The Hermes OAuth service can refresh and retry an HTTP 401.
- The plugin limits proposals to 1,200 JSON characters and previews to 1,600 characters. It declines read responses over 128,000 bytes. Gmail returns snippets and plain text where available. Some operations need specific Google account types or file rights.

## Develop

From this checkout with the [Hermes SDK](https://hermesagent.com/docs/developer-guide/plugins/sdk-guide) available in your Python environment, run the following checks.

```sh
python -m unittest discover -s tests -v
hermes plugins manifest --check .
hermes plugins validate . --install-deps --require-sdk
```

The tests use synthetic SDK sessions and a fake Google transport. They exercise every registered operation without contacting Google. Keep fixed routes and argument schemas in `operations.py`, short-lived proposal storage in `pending.py` and SDK entry points in `__init__.py`.

[MIT license](LICENSE). Independent community project.
