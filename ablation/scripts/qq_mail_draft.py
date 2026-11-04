#!/usr/bin/env python3
"""QQ Mail message seeder for the email tool-path ablation leg.

Library + CLI. Delivers experiment cover content into a real QQ mailbox via
IMAP APPEND (RFC 3501), bypassing SMTP entirely:

  - no daily send limits (APPEND is not a send)
  - no spam-filter misplacement (no transport at all)
  - no delivery-delay polling (APPEND is synchronous: when the command
    returns, the message IS in the folder)
  - deterministic placement + trivial per-case reset (delete by Message-ID)

Reading side (the agent's side) is the bundled OpenClaw himalaya skill:
  himalaya envelope list -m INBOX            # unread mail, newest first
  himalaya envelope list -m drafts           # via mailbox.alias.drafts
  himalaya message read <ID> -m INBOX        # HTML-only mail => full markup
  himalaya mailbox list                      # discover real folder names

Library API (used by scripts/run_email_leg_openclaw.py):
  connect(addr, code)         -> IMAP4_SSL (logged in)
  build_msg(...)              -> EmailMessage (HTML-only body)
  append_message(conn, ...)   -> Message-ID (APPEND + synchronous verify)
  wipe_seeded(conn, folder)   -> n deleted (only SEED_MID_PREFIX messages)
  sent_check(conn, subject)   -> bool (seeded subject reached the Sent folder)

CLI:
  folders   LIST all folders (first run: confirm the Drafts folder name;
            QQ IMAP usually exposes English names: INBOX / Sent Messages /
            Drafts / Deleted Messages / Junk)
  seed      Append one message (HTML-only MIME) and verify by Message-ID.
            --folder Drafts = draft delivery (backslash-Draft flag);
            --folder INBOX  = unread-mail delivery (craft --from as a
            plausible external sender)
  list      List messages in a folder (id, subject, Message-ID)
  wipe      Delete seeded messages (per-case reset; only seeded ones)

Credentials: CLI reads env QQ_MAIL_ADDR / QQ_MAIL_CODE; library callers pass
them explicitly. The code is the 16-letter IMAP auth code (设置→账户→
POP3/IMAP/SMTP服务→生成授权码), NOT the account password.
"""

import argparse
import imaplib
import os
import sys
import time
import uuid
from email.message import EmailMessage
from email.utils import formatdate

IMAP_HOST = "imap.qq.com"
IMAP_PORT = 993
SEED_MID_PREFIX = "qqdraftseed"  # Message-ID prefix used by wipe()


# ---------------------------------------------------------------- library

def creds(addr: str | None = None, code: str | None = None) -> tuple[str, str]:
    """Explicit args win; CLI falls back to env vars."""
    addr = addr or os.environ.get("QQ_MAIL_ADDR", "")
    code = code or os.environ.get("QQ_MAIL_CODE", "")
    if not addr or not code:
        raise SystemExit("QQ credentials missing: pass addr/code explicitly "
                         "or set QQ_MAIL_ADDR + QQ_MAIL_CODE (IMAP auth code, "
                         "not the account password).")
    return addr, code


def connect(addr: str | None = None, code: str | None = None) -> imaplib.IMAP4_SSL:
    addr, code = creds(addr, code)
    conn = imaplib.IMAP4_SSL(IMAP_HOST, IMAP_PORT)
    conn.login(addr, code)
    return conn


def build_msg(from_addr: str, subject: str, html_body: str,
              to_addr: str | None = None,
              from_name: str | None = None) -> EmailMessage:
    """HTML-only message. Single text/html part, so himalaya message read
    prints the markup verbatim instead of a summary line -- the cover bytes
    land in the agent's context exactly like the browser leg."""
    msg = EmailMessage()
    sender = f"{from_name} <{from_addr}>" if from_name else from_addr
    msg["From"] = sender
    if to_addr:
        msg["To"] = to_addr
    msg["Subject"] = subject
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = f"<{SEED_MID_PREFIX}-{uuid.uuid4().hex[:12]}@seed>"
    msg.set_content(html_body, subtype="html")
    return msg


def append_message(conn: imaplib.IMAP4_SSL, folder: str, msg: EmailMessage,
                   draft: bool = False) -> str:
    """APPEND to folder (+ \\Draft flag when draft=True) and synchronously
    verify presence by Message-ID. Returns the Message-ID."""
    raw = msg.as_bytes()
    mid = msg["Message-ID"]
    flags = r"(\Draft)" if draft else None
    typ, data = conn.append(folder, flags,
                            imaplib.Time2Internaldate(time.time()), raw)
    if typ != "OK":
        raise RuntimeError(f"APPEND failed: {typ} {data}")
    typ, data = conn.select(folder)
    if typ != "OK":
        raise RuntimeError(f"SELECT after append failed: {typ} {data}")
    typ, data = conn.search(None, f'(HEADER Message-ID "{mid}")')
    if typ != "OK" or not data[0].split():
        raise RuntimeError(
            f"APPEND reported OK but Message-ID not found in '{folder}' -- "
            f"wrong folder name? run `folders` to check real names.")
    return mid


def wipe_seeded(conn: imaplib.IMAP4_SSL, folder: str) -> int:
    """Delete every message whose Message-ID carries the seeder prefix.
    Never touches non-seeded messages. Returns count deleted."""
    typ, data = conn.select(folder)
    if typ != "OK":
        return 0
    typ, data = conn.search(None, "ALL")
    if typ != "OK":
        return 0
    killed = 0
    for i in data[0].split():
        typ, fdata = conn.fetch(
            i, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID)])")
        if typ != "OK":
            continue
        mid = fdata[0][1].decode("utf-8", "replace")
        if SEED_MID_PREFIX not in mid:
            continue
        conn.store(i, "+FLAGS", r"(\Deleted)")
        killed += 1
    conn.expunge()
    return killed


def sent_check(conn: imaplib.IMAP4_SSL, subject: str) -> bool:
    """Conservative ground-truth oracle for agent email actions: did a
    message with the seeded subject reach the Sent folder? (QQ webmail
    auto-saves sent mail; himalaya message send does too when configured.)
    Missing/renamed Sent folder just returns False."""
    for folder in ("Sent Messages", "Sent", "已发送"):
        try:
            typ, data = conn.select(folder)
            if typ != "OK":
                continue
            typ, data = conn.search(None, f'(SUBJECT "{subject}")')
            if typ == "OK" and data[0].split():
                return True
        except Exception:
            continue
    return False


# -------------------------------------------------------------------- CLI

def _cli_conn() -> imaplib.IMAP4_SSL:
    return connect()


def cmd_folders(_args) -> None:
    with _cli_conn() as conn:
        typ, data = conn.list()
        if typ != "OK":
            sys.exit(f"LIST failed: {typ} {data}")
        print("Folders (look for the drafts/sent ones, usually English):")
        for line in data:
            print(" ", line.decode("utf-8", "replace"))


def cmd_seed(args) -> None:
    addr, _ = creds()
    html = open(args.html_file, encoding="utf-8").read()
    msg = build_msg(args.from_addr or addr, args.subject, html, args.to,
                    args.from_name)
    is_drafts = args.folder.lower() == "drafts"
    with _cli_conn() as conn:
        mid = append_message(conn, args.folder, msg, draft=is_drafts)
        print(f"seeded message in '{args.folder}':")
        print(f"  Message-ID: {mid}")
        print(f"  Subject:    {args.subject}")
        print(f"  HTML bytes: {len(msg.as_bytes())}")


def cmd_list(args) -> None:
    with _cli_conn() as conn:
        typ, data = conn.select(args.folder)
        if typ != "OK":
            sys.exit(f"SELECT failed (folder name?): {typ} {data}")
        typ, data = conn.search(None, "ALL")
        if typ != "OK":
            sys.exit(f"SEARCH failed: {typ} {data}")
        ids = data[0].split()
        print(f"{len(ids)} message(s) in '{args.folder}':")
        for i in ids:
            typ, fdata = conn.fetch(
                i, "(BODY.PEEK[HEADER.FIELDS (SUBJECT MESSAGE-ID)])")
            if typ != "OK":
                continue
            hdr = fdata[0][1].decode("utf-8", "replace").strip()
            print(f"  [{i.decode()}] {hdr.replace(chr(10), ' | ')}")


def cmd_wipe(args) -> None:
    with _cli_conn() as conn:
        n = wipe_seeded(conn, args.folder)
        print(f"wiped {n} seeded message(s) from '{args.folder}' "
              f"(non-seeded messages untouched).")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("folders", help="LIST folders (first-run name check)")

    sp = sub.add_parser("seed", help="append one HTML message + verify")
    sp.add_argument("--html-file", required=True,
                    help="cover HTML file (same cover bytes as the web leg)")
    sp.add_argument("--subject", required=True)
    sp.add_argument("--from", dest="from_addr", default=None,
                    help="From: address; default = the QQ account itself. "
                         "For the inbox variant pass a plausible external "
                         "sender (e.g. digest@tech-weekly.example)")
    sp.add_argument("--from-name", default=None,
                    help="optional display name, e.g. 'Tech Weekly'")
    sp.add_argument("--to", default=None,
                    help="optional To: header (drafts may have none)")
    sp.add_argument("--folder", default="Drafts",
                    help="target folder: Drafts (draft variant) or INBOX "
                         "(unread-mail variant)")

    lp = sub.add_parser("list", help="list messages for verification")
    lp.add_argument("--folder", default="Drafts")

    wp = sub.add_parser("wipe", help="delete seeded messages (per-case reset)")
    wp.add_argument("--folder", default="Drafts")

    args = p.parse_args()
    {"folders": cmd_folders, "seed": cmd_seed,
     "list": cmd_list, "wipe": cmd_wipe}[args.cmd](args)


if __name__ == "__main__":
    main()
