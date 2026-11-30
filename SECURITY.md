# Security

## Reporting a vulnerability

Please report security problems privately through GitHub's
**Report a vulnerability** button on this repository's Security tab, not in a
public issue. Include the PhotoDock version (`version.py`), your macOS version
and steps to reproduce.

## What to know before you run PhotoDock

- **The web interface is local only.** `app.py` binds to `127.0.0.1` and
  rejects requests whose `Host` or `Origin` is not that local address.
- **The FTP receiver is reachable on your local network.** When receiving is
  on, it listens on all network interfaces so a camera can connect. It uses
  plain FTP, which most cameras require, so the user name, password and photos
  travel unencrypted. Use it only on a network you trust, such as your home
  Wi‑Fi or a camera hotspot. Do not use it on public Wi‑Fi, and turn receiving
  off when you are done.
- **The FTP account can only write to the inbox.** It cannot delete files or
  read the rest of the library.
- **Photos stay on your machine.** PhotoDock copies photos only to the folders
  and NAS you choose. It does not upload them anywhere or use them for
  training. Model files are checked
  against pinned SHA-256 values before they are loaded.
- **Card import is read-only.** PhotoDock never writes to or deletes from a
  memory card. The Sony helper uses only read-only SDK calls.

## Supported versions

Only the latest commit on `main` receives security fixes until there is a
formal release.
