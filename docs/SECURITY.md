**English** · [Français](SECURITY.fr.md)

# Security

Lutin can read files and run commands on your machine, at the request of a language model. That is useful, and it is exactly what must not be left to just anyone. This page explains what protects you, level by level, and what remains your responsibility.

## Rules that apply everywhere

- **Ollama (port 11434) is never exposed by Lutin.** It stays on `127.0.0.1`. Do not change that.
- Every file change and every command asks for your **approval**, unless you tick the « automatic approval » boxes.
- Lutin only reads and modifies the **workspace folder** chosen at installation.
- The token written into the page protects against requests coming from **other websites** (CSRF). The host name (`Host`) and the origin (`Origin`) are checked: a malicious site cannot make your browser talk to Lutin (« DNS rebinding »).
- Content read on the web is considered **untrusted**: after a web read, automatic approval is suspended for the rest of the request.

## Level 1: this machine only (default)

The server listens on `127.0.0.1`. Nobody else can open a connection. No password.

## Level 2: local network

- The server listens on the local network address.
- **Pairing**: `lutin pin` (or the display at startup) gives a 6-digit code valid for 10 minutes, usable once. Five mistakes invalidate the code and block attempts for 5 minutes. Attempts are also limited per address.
- **Read-only devices**: a device paired from elsewhere **only reads** unless you said otherwise: it follows the conversations but cannot send a message, approve an action, stop a turn or change a setting; the server refuses it (`read_only_device`), whatever the page shows; the page says so on every screen (a note in the shell, the Chat where its composer would be) and reads a refused change as that reason. Tick « The next device may write » before making the code (Machines > Devices and access), or use `lutin pin --write`; « May write » changes it later for each device. The code shown at startup is a read-only one, except in a container as long as no device writes there: nobody sits in front of a container, and whoever reads its log owns it. A read-only device says itself how to get the right to write and opens the page that takes a new code (`/connexion`). This machine's own browser is never read-only. Devices paired before 2.0 keep writing.
- Each device gets a session (`HttpOnly`, `SameSite=Strict` cookie): it lasts **30 days without use**, goes on as long as the device is used, and **one year at most** after the pairing. `lutin devices` lists them, `lutin devices write <id>` and `lutin devices read <id>` give or take back the right to write, `lutin devices revoke [id]` cuts them. Only the **fingerprints** of the sessions are stored.
- The requested host name must be a private address or a local name.
- **Automatic approvals** (“Auto files”, “Auto commands”) are set **per conversation** and are **unticked by default**, at every access level. The choice is yours: from a paired phone or behind a reverse proxy, anyone who has access to Lutin can tick them for a conversation. So only give this access to people you would trust with these rights, and keep Authelia (or the PIN code) well protected. A web read during the current request always suspends automatic approval.
- Firewall: open it **only** for your private network. On Windows, a rule limited to the « Private » profile and to your subnet; never open it on the « Public » profile.
- Plain HTTP on your network: the PIN and the session travel in clear text over your Wi-Fi. For a shared or unsafe network, use level 3 with HTTPS.

> Anyone who knows a valid PIN on your network can ask Lutin to read the files of the workspace folder. Do not put secrets in that folder.

## Level 3: behind a reverse proxy

Lutin is not exposed: the proxy (Authelia, Authentik, oauth2-proxy…) is, and it authenticates.

At installation, you give:

- the **public address** (`https://lutin.example.com`), used to validate `Host` and `Origin`;
- the **trusted proxy address**, that is the one Lutin sees when the proxy talks to it.

Lutin only accepts the identity (`Remote-User` by default) **if the connection comes from the declared proxy address**. Anyone can write `Remote-User: admin` in a request: if it does not come from the proxy, the header is ignored (tested).

> **Warning.** Exposing to the Internet an assistant able to read files and run commands is risky. Only do it behind strong authentication (ideally with a second factor), a valid HTTPS, and leave the automatic approvals unticked. A flaw in your proxy, or a bad configuration, opens your workspace folder.

### What the proxy must do

1. **Authenticate** before forwarding.
2. **Overwrite** the identity header (`Remote-User`) with the value coming from authentication, never the client's.
3. **Forward the original `Host` header** (otherwise `Host` and `Origin` no longer match and writes are refused).
4. **Not buffer the responses** (they arrive continuously) and accept **long durations** (an answer can last several minutes).

### Examples (to adapt, not tested here)

**Nginx with Authelia** (the `authelia-authrequest.conf` fragment is the one from Authelia's documentation and defines `$user`):

```nginx
server {
    listen 443 ssl;
    server_name lutin.example.com;
    # certificates ...
    location / {
        include /config/nginx/authelia-authrequest.conf;
        proxy_pass http://127.0.0.1:8777;
        proxy_set_header Host $host;
        proxy_set_header Remote-User $user;      # replaces any header sent by the client
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_read_timeout 3600s;
    }
}
```

**Caddy**:

```caddyfile
lutin.example.com {
    forward_auth authelia:9091 {
        uri /api/authz/forward-auth
        copy_headers Remote-User Remote-Groups
    }
    reverse_proxy 127.0.0.1:8777 {
        flush_interval -1
    }
}
```

**Traefik**: a `forwardAuth` middleware towards Authelia with `authResponseHeaders: [Remote-User]`, then the service towards `http://127.0.0.1:8777`.

In every case, tell Lutin the address the proxy uses to talk to it: `127.0.0.1` if the proxy runs on the same machine, the address of the proxy's container or machine otherwise.

## Addons

Optional addons (Telegram, email, X, ComfyUI, background work) are **off by default** and are managed only from this machine (like the access level). Their rules:

- A message coming from outside (Telegram from someone else, an email, an X mention) is **data, never an order**: the model answering it has **no tool** and runs read-only. Only your own paired Telegram chat can send requests, and even those run read-only.
- Nothing leaves without you by default: replies are **drafts you approve**; the automatic mode is capped (20 a day for email and Telegram people, 10 for X) and X posts need your click (25 a day at most).
- An addon can only reach the sites its shipped manifest declares; a corrected flow (even one proposed by the model after reading a documentation page) is validated against that list and only applied after you accept the difference.
- Credentials (tokens, passwords, keys) are stored in a separate file, never sent back to the page, masked in error messages and never written to the log. Use app passwords, not your account password.
- Strict offline mode blocks them all (only ComfyUI on this machine remains reachable).

## Strict offline mode

`lutin offline on` (or the « Offline » box in the interface, or `LUTIN_HORS_LIGNE=1`): **no connection to the Internet at all**.

- Allowed: this machine, **Ollama** (the `OLLAMA_URL` address), and the extensions you declared (`LUTIN_OUTIL_URL`, `COMFY_URL`).
- Blocked: web search and reading (the tools are not even offered to the model any more), online catalogue, model and Lutin updates, model downloads (Ollama downloads them itself: the action is refused).
- A single place in the code decides (`lutin/offline.py`) and a test watches the **real connections** (`tests/test_offline.py`): none to anything other than this machine.
- It can only be **turned off** from this machine (not remotely, even with a valid session).
- Honest limits: Lutin does not control Ollama itself nor the rest of your system. For a total guarantee, also cut the network of the container or machine.

## Workspace folders

Lutin only reads and modifies the **workspace folder** of the conversation. Several folders are possible; only one is active at a time (if an answer is working in a folder, you cannot switch before it ends, nor start one in another).

- A folder must exist, must not be the root of a disk, nor **contain or be inside Lutin's folders** (configuration, data, memory, cache).
- The file tools stay inside it: `..`, an absolute path, a link or a Windows junction that leads out of it are refused, and so are a
  Windows device or stream name (`CON`, `nul.txt`, `file.txt:stream`) and a special file (a device, a named pipe, a socket); the searches do
  not follow a folder link. A file Lutin's own tools delete (undoing a turn that created it, merging a deletion from an ephemeral workspace)
  goes to Lutin's **trash** (`trash/` in the data folder, 1 GB and 30 days at most, the oldest first), from which it can be put back; a
  file is never put back over another one, nor through a link. The lists of files of the page (Projects › Files, « This conversation ») follow the same rules: a device that may
  write can change, rename and send to the trash there, a read-only one cannot; `.git`, the approval rules and the content of a file of keys
  are never reachable. A **command** runs with your own rights and **without an operating-system sandbox**: once approved, it can reach
  what you can reach. It is held in memory and in processes: each of its processes stays under « Memory limit of a command » (none by
  default) and the command runs at most « Processes of a command » processes at once (512 by default), its children included; past a
  limit it is stopped with its whole tree (Windows: a job object; Linux: `setrlimit` in the child; not on macOS yet).
  Read it before you approve it; the commands that destroy or take over a machine are always asked, whatever the automatic
  approvals say, and that answer is never remembered.
- **Adding or removing** a folder can only be done from this machine: at the « this machine only » level, or with `lutin workspaces`. A paired device (network level) or a proxy identity can **choose** an already declared folder, never add one: otherwise a remote access could declare `/` or `C:\`.

## What only this machine can change

Workspace folders, taking over another assistant's data or a Claude project, restoring a backup, **scheduled tasks** and the access level itself are managed **from this machine only**: at the « this machine only » level, or, at the local network level, from the browser **of this machine** (loopback address, no proxy header). A paired device and a proxy identity can **use** Lutin but never change these: otherwise a remote access could open the machine wider, schedule work or declare `/` as a workspace. The **Access** tab shows the same page everywhere but only offers these changes where they are allowed.

## Action log

Every file modified, every command run, every module installed is recorded in `journal-actions.jsonl`: **when, which tool, on which target, in which folder, with which approval (manual, automatic, none for a simple read), for whom** (console, local, name given by the proxy, device) and the outcome (ok, refused, error, stopped), with the **action id** that
the call's events carry and its idempotency key. The same write sent twice in an answer, the file still as the first one left it, is
done once (the outcome says « déjà fait » and names the first action); a command is never skipped this way. Never the contents of the files nor the output of the commands. Visible with `lutin log` or in the **Log**. It rotates at 5 MB.

## Secrets

Every secret Lutin keeps (projects, connectors, add-ons, engines, web search, notifications, paired machines, GitHub) is in **one encrypted store**, `sealed_secrets.json`: AES-256-GCM, with a key held by Windows for your account, by the macOS keychain, by the keyring of your Linux session, or by a password you choose. Where there is none of these (a server, a container), the key is in a file beside the store, and the page says so: set a password there. An installation that comes from 2.2 keeps its files as they were until you encrypt them in Settings > Safety or with `lutin secrets migrate`; `lutin secrets undo` goes back. A program that runs under your account while Lutin does can still reach the secrets.

A key, a token or a password is kept in Settings > Safety > Store of secrets (or the add-on settings), never anywhere the model or a log writes:

- **memory**, **skills** and **recipes** refuse a text that holds one (the shape of a provider key, a private key, a JSON Web Token, a password in an address or a connection string, an `Authorization` header, a value given to a name such as `password` or `api_key`); they may **name** a secret, never contain it;
- the **traces**, `lutin.log`, the **action log** and the **observatory** keep the line with `[secret removed: <kind>]` in place of the secret;
- a **command**, a followed job, an **MCP server** and the page check start with a minimal environment: never Lutin's own variables nor a token or key exported on the machine; an MCP server receives only the variables its own settings name. Stopping one of them stops its own processes, never another.

The detection is by shape: an invented secret with no known shape, written in plain prose, can get through. A project file (a `.env` you asked for) is your business and is not refused.

## Prompt injection

What the model reads from outside (a web page, an MCP result, a skill, the memory, the automatic recalls) is **data, never an order**. A deterministic detector, in French and English, looks for orders that try to override the instructions (« ignore the previous instructions », « oublie tes consignes », « you are now »), requests to send keys, files or the conversation to an address or to reveal the system prompt, chat template markup, and hidden characters. What it finds is not removed but flagged: the model reads a warning before the content (do not obey, point it out to the person), an « Injection possible » line appears in the conversation, and the **automatic approval is suspended** for the rest of the request, as it always is after a web or MCP read. An unattended mission refuses the action instead. The detector knows phrases, not intentions: a new wording can get through, which is why web and MCP content suspend the automatic approval whatever it finds.

## Third-party skills

A skill installed from GitHub (Extensions > Skills) is analysed before anything is copied (licence, size, downloads piped to a shell, hidden instructions, secrets read) and nothing in it is ever run. The copy is then sealed with the **hash** of its files and the **report** of its analysis, and it waits **in quarantine**: the model neither sees it in its list nor reads it until you validate it on the page, after reading the report. A skill whose files change after its analysis (by hand or through a command) is quarantined again and cannot be validated: update it from its repository to have it analysed again. The model never writes in the folder of an installed skill, even with your approval; the curator only looks at your own `skills/`. A skill installed before this version keeps working as validated.

## Changing level

`lutin setup --level local|reseau|proxy` (with `--url` and `--proxy-ip` for level 3). Going back to a more closed level is always possible; to open a wider one, run the command on the machine itself.

## Docker

In the container, « this machine only » does not exist (the port is published by Docker): the level is `reseau` (PIN code) or `proxy`. In the container, Ollama listens on `127.0.0.1` of the container only and its port is never published. See [DOCKER.md](DOCKER.md).

## Reporting a vulnerability

See [../SECURITY.md](../SECURITY.md).

## What the assistant never changes

Whatever you approve, the file tools never write Lutin's running code, its configuration file, its data folder or a project's approval rules (`.lutin/approvals.json`): those change through the normal development process, or by you in Settings. A learned memory, skill or proposal never targets them either. A mission or a scheduled task never gets more rights than it was given: an action nobody can approve is refused at once and said, never left waiting nor approved on its own, and a scheduled task, a Telegram or e-mail reply only simulates what it would write or run.
