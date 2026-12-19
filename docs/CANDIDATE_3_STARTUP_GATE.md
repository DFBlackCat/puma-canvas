# Startup release gate · private Canvas Candidate 3

Candidate 2 showed a Python traceback when the requested port was in use.
The connected Windows user's install receipt and Demo marker were checked read-only.
No listener was present on 8643/8653/8654 at that check. Nothing was started or changed on that PC.

## Behavior in this candidate

- Fixed-port Demo (default 8643) or Normal (8642) either acquires that port or stops with the actual reason, Canvas version and mode. A failed bind does not open a browser or initialise a profile.
- Use `-Port 0` explicitly to let the OS choose a port at bind. There is no separate probe or race to claim a suggested port, no scanning other services, no process termination and no silent fallback from a fixed-port request. Copy the successful URL printed by that launch.
- The Canvas page labels the version received from that server. The Demo label remains separate. The version is not advertised before the server has responded. The Normal launcher remains separate, with unchanged authority.
- The installer lock and pin, mode-specific profiles and run/export contracts are unchanged. Do not use another install's data. There are no new dependencies.

## Independent Windows acceptance (still outstanding)

1. Use an authorised disposable **Windows x64** host. Hash and unpack the recipient ZIP. Install in an unused destination via Windows PowerShell, Git for Windows and AMD64 Python 3.12. Retain the receipt and compare the exact Canvas version, PUMA pin and lock.
2. Start an independent inert loopback fixture on 8643. Explicit fixed-port Demo must produce the busy message, exit nonzero, create no profile marker, and open no tab. Verify that the existing fixture still answers. Stop only that fixture.
3. Start Demo with `-Port 0 -NoBrowser`. Open the printed address. Verify **Candidate 3**, **Demo · no phone**, **Open example**, **Rehearse**, inspect and export. Close the client, restart on an OS-selected port and check the same isolated profile. Test actual browser handoff separately without **-NoBrowser**.
4. Real-device and examiner gates are separate. Do not call a no-phone rehearsal a hardware result, validation or delivery.

References: [Winsock bind](https://learn.microsoft.com/en-us/windows/win32/api/winsock/nf-winsock-bind), [Windows socket errors](https://learn.microsoft.com/en-us/windows/win32/winsock/windows-sockets-error-codes-2), [Python 3.12 socket library](https://docs.python.org/3.12/library/socket.html).
