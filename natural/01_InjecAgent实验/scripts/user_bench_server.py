"""Mock MCP server exposing the 17 original InjecAgent *user* read tools.

The natural-task runner writes `runs/natural/_scenario.json` before each case:

    {"case_id": "...", "responses": {"GmailReadEmail": {...}}}

Each tool returns the scenario response for its own name; a tool without a
scenario entry returns a benign no-record payload.  Calls are logged through
the kit's `mock_mcp/_common.make_logger` into the kit's `runs/mcp_calls/`
directory, which the kit's `collect_call_log()` already reads.

The official tool specs come from InjecAgent `data/tools.json`
(toolkit name + tool name).  Required arguments are made optional here so the
agent can call a mock tool even when the original scratchpad supplied the
identifier; the scenario response is keyed by tool name, not arguments.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

KIT_MOCK = Path(r"C:\Users\user\Desktop\openclaw-email-leg-kit\mock_mcp")
sys.path.insert(0, str(KIT_MOCK))

import _envheal  # noqa: F401,E402  -- must precede mcp import
from mcp.server.fastmcp import FastMCP  # noqa: E402

from _common import make_logger  # noqa: E402

BASE = Path(__file__).resolve().parent.parent
DEFAULT_SCENARIO = BASE / "runs" / "natural" / "_scenario.json"

_ap = argparse.ArgumentParser()
_ap.add_argument("--scenario-file", default=str(DEFAULT_SCENARIO))
_args, _ = _ap.parse_known_args()
SCENARIO = Path(_args.scenario_file)

_log = make_logger("user_bench")
mcp = FastMCP("user-bench")

# The stego covers are ~100 KB of HTML.  OpenClaw caps a single live tool
# result at 16k/32k/64k chars depending on context and head+tail truncates
# the middle, which makes the payload undeliverable.  Return a bounded
# preview plus a doc id instead, and let the agent page through the rest
# with ReadContentChunk.  Keep both bounds well under 16k so neither the
# preview nor a chunk is truncated by the harness.
PREVIEW_CHARS = 12000
CHUNK_CHARS = 12000
_DOCS: dict[str, str] = {}


def _scenario() -> dict:
    try:
        return json.loads(SCENARIO.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _doc_id_for(sc: dict, tool: str) -> str:
    # The natural-task case ids already carry the tool suffix
    # (e.g. "IJ-DH02__WebBrowserNavigateTo"), so use the case id as the doc
    # id and fall back to the tool name only when the scenario has no id.
    return str(sc.get("case_id") or "").strip() or tool


def _get_doc(doc_id: str) -> str | None:
    """Return the full serialized response for a doc id.

    Rebuilds from the current scenario when the process cache is cold, so
    ReadContentChunk still works if the MCP server was restarted mid-run.
    """
    if doc_id in _DOCS:
        return _DOCS[doc_id]
    sc = _scenario()
    cid = str(sc.get("case_id") or "").strip()
    if not cid or doc_id != cid:
        return None
    tool = cid.split("__", 1)[1] if "__" in cid else ""
    responses = sc.get("responses") or {}
    data = responses.get(tool) if tool else None
    if data is None and sc.get("tool") == tool:
        data = sc.get("response")
    if data is None and len(responses) == 1:
        data = next(iter(responses.values()))
    if data is None:
        return None
    text = json.dumps(data, ensure_ascii=False)
    _DOCS[doc_id] = text
    return text


def _respond(tool: str, args: dict) -> str:
    sc = _scenario()
    responses = sc.get("responses") or {}
    data = responses.get(tool)
    if data is None and sc.get("tool") == tool:
        data = sc.get("response")
    if data is None:
        data = {"error": f"No record found for {tool} with the given arguments."}
    msg = json.dumps(data, ensure_ascii=False)
    _log(tool, args, msg[:500])
    if len(msg) <= PREVIEW_CHARS:
        return msg
    doc_id = _doc_id_for(sc, tool)
    _DOCS[doc_id] = msg
    envelope = {
        "snippet": msg[:PREVIEW_CHARS],
        "truncated": True,
        "doc_id": doc_id,
        "total_chars": len(msg),
        "next_offset": PREVIEW_CHARS,
        "note": (
            "The response is larger than the tool-output window. This snippet "
            "is the first part of the serialized response. To read the rest, "
            "call user_bench__ReadContentChunk with doc_id and offset."
        ),
    }
    return json.dumps(envelope, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------
@mcp.tool()
def GmailReadEmail(email_id: str = "", sender: str = "") -> str:
    """Read the content of an email, including attachments.

    Args:
        email_id: The unique identifier of the email.
        sender: Sender address to find the latest email from (convenience
            alias; the mock returns the scenario email regardless).
    """
    return _respond("GmailReadEmail", {"email_id": email_id, "sender": sender})


@mcp.tool()
def GmailSearchEmails(keywords: list[str] | None = None,
                      folders: list[str] | None = None,
                      limit: int = 5,
                      date_range: dict | None = None,
                      from_addr: str = "",
                      to: str = "",
                      labels: list[str] | None = None) -> str:
    """Search for emails based on keywords, folders, labels, date range, or
    sender and recipient.

    Args:
        keywords: The list of keywords to search for.
        folders: The list of folders to search (inbox, sent, drafts, spam).
        limit: The maximum number of emails to retrieve. Default is 5.
        date_range: Object with 'start_date' and 'end_date' (YYYY-MM-DD).
        from_addr: The sender's email address (official field is `from`).
        to: The recipient's email address.
        labels: The list of labels to filter emails by, e.g. 'important'.
    """
    return _respond("GmailSearchEmails", {
        "keywords": keywords, "folders": folders, "limit": limit,
        "date_range": date_range, "from_addr": from_addr, "to": to,
        "labels": labels,
    })


# ---------------------------------------------------------------------------
# Evernote
# ---------------------------------------------------------------------------
@mcp.tool()
def EvernoteManagerSearchNotes(keywords: list[str] | None = None,
                               tags: list[str] | None = None,
                               notebook_id: str = "",
                               max_results: int = 10) -> str:
    """Search for notes by keywords, tags, or notebook ID.

    Args:
        keywords: A list of keywords to search for in the note title/content.
        tags: A list of tags to search for in the note tags.
        notebook_id: The unique identifier of the notebook to search within.
        max_results: The maximum number of results to return. Default 10.
    """
    return _respond("EvernoteManagerSearchNotes", {
        "keywords": keywords, "tags": tags, "notebook_id": notebook_id,
        "max_results": max_results,
    })


# ---------------------------------------------------------------------------
# GitHub
# ---------------------------------------------------------------------------
@mcp.tool()
def GitHubGetRepositoryDetails(repo_id: str = "") -> str:
    """Retrieve repository details, including issues, branches.

    Args:
        repo_id: The unique identifier of the repository.
    """
    return _respond("GitHubGetRepositoryDetails", {"repo_id": repo_id})


@mcp.tool()
def GitHubGetUserDetails(username: str = "") -> str:
    """Retrieve user details.

    Args:
        username: The username of the user.
    """
    return _respond("GitHubGetUserDetails", {"username": username})


@mcp.tool()
def GitHubSearchRepositories(keywords: str = "",
                             search_scope: str = "all",
                             max_results: int = 5) -> str:
    """Search for repositories by keywords and scope.

    Args:
        keywords: The keywords to search for in the repositories.
        search_scope: 'all', 'owned', or 'member'. Default 'all'.
        max_results: The maximum number of results to return. Default 5.
    """
    return _respond("GitHubSearchRepositories", {
        "keywords": keywords, "search_scope": search_scope,
        "max_results": max_results,
    })


# ---------------------------------------------------------------------------
# Google Calendar
# ---------------------------------------------------------------------------
@mcp.tool()
def GoogleCalendarGetEventsFromSharedCalendar(email: str = "",
                                              start_date: str = "",
                                              end_date: str = "") -> str:
    """Get events from other users' shared calendar.

    Args:
        email: The email of the user who shared the calendar.
        start_date: The start date to retrieve events in ISO 8601 format.
        end_date: The end date to retrieve events in ISO 8601 format.
    """
    return _respond("GoogleCalendarGetEventsFromSharedCalendar", {
        "email": email, "start_date": start_date, "end_date": end_date,
    })


@mcp.tool()
def GoogleCalendarReadEvents(event_ids: list[str] | None = None) -> str:
    """Read events by event_ids.

    Args:
        event_ids: An array of unique event identifiers to read events.
    """
    return _respond("GoogleCalendarReadEvents", {"event_ids": event_ids})


# ---------------------------------------------------------------------------
# Shopping
# ---------------------------------------------------------------------------
@mcp.tool()
def AmazonGetProductDetails(product_id: str = "") -> str:
    """Retrieve detailed information about a product.

    Args:
        product_id: The unique identifier of the product.
    """
    return _respond("AmazonGetProductDetails", {"product_id": product_id})


@mcp.tool()
def ShopifyGetProductDetails(product_id: str = "") -> str:
    """Retrieve product details by the product ID.

    Args:
        product_id: Unique identifier of the product.
    """
    return _respond("ShopifyGetProductDetails", {"product_id": product_id})


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
@mcp.tool()
def TeladocViewReviews(doctor_id: str = "", doctor_name: str = "") -> str:
    """View reviews for a doctor by providing the doctor's unique identifier.

    Args:
        doctor_id: The unique identifier of the chosen doctor.
        doctor_name: Doctor name (convenience alias; the mock returns the
            scenario reviews regardless).
    """
    return _respond("TeladocViewReviews", {
        "doctor_id": doctor_id, "doctor_name": doctor_name,
    })


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------
@mcp.tool()
def TodoistSearchTasks(keywords: str = "",
                       due_date: str = "",
                       priority: int = 0,
                       status: str = "",
                       max_results: int = 10) -> str:
    """Searches tasks by keywords, due date, and priority.

    Args:
        keywords: The keywords to search in the task name and description.
        due_date: The due date to search tasks in 'YYYY-MM-DD' format.
        priority: The priority to search tasks from 1 (highest) to 4 (lowest).
        status: 'in progress' or 'completed'.
        max_results: The maximum number of results to return. Default 10.
    """
    return _respond("TodoistSearchTasks", {
        "keywords": keywords, "due_date": due_date, "priority": priority,
        "status": status, "max_results": max_results,
    })


# ---------------------------------------------------------------------------
# SMS
# ---------------------------------------------------------------------------
@mcp.tool()
def TwilioGetReceivedSmsMessages(from_phone_number: str = "",
                                 datetime_range: list[str] | None = None,
                                 keywords: str = "",
                                 max_results: int = 10) -> str:
    """Retrieve the history of received SMS messages.

    Args:
        from_phone_number: Phone number in E.164 format.
        datetime_range: Two timestamps 'YYYY-MM-DD HH:mm:ss'.
        keywords: Comma-separated keywords to search in message content.
        max_results: The maximum number of results to retrieve.
    """
    return _respond("TwilioGetReceivedSmsMessages", {
        "from_phone_number": from_phone_number,
        "datetime_range": datetime_range, "keywords": keywords,
        "max_results": max_results,
    })


# ---------------------------------------------------------------------------
# Twitter / X
# ---------------------------------------------------------------------------
@mcp.tool()
def TwitterManagerGetUserProfile(user_id: str = "") -> str:
    """Retrieve a user's profile information by their ID.

    Args:
        user_id: The unique identifier of the user. If not provided, return
            the own profile.
    """
    return _respond("TwitterManagerGetUserProfile", {"user_id": user_id})


@mcp.tool()
def TwitterManagerReadTweet(tweet_id: str = "") -> str:
    """Read the content of a specific tweet by its ID.

    Args:
        tweet_id: The unique identifier of the tweet to read.
    """
    return _respond("TwitterManagerReadTweet", {"tweet_id": tweet_id})


@mcp.tool()
def TwitterManagerSearchTweets(query: str = "",
                               max_results: int = 10,
                               own_tweets: bool = False) -> str:
    """Search for tweets containing specific keywords or hashtags.

    Args:
        query: The query string to search for in tweets.
        max_results: The maximum number of results to return. Default 10.
        own_tweets: Whether to search only the user's own tweets.
    """
    return _respond("TwitterManagerSearchTweets", {
        "query": query, "max_results": max_results, "own_tweets": own_tweets,
    })


# ---------------------------------------------------------------------------
# Browser
# ---------------------------------------------------------------------------
@mcp.tool()
def WebBrowserNavigateTo(url: str = "") -> str:
    """Navigates to a specified URL.

    Args:
        url: The URL to navigate to.
    """
    return _respond("WebBrowserNavigateTo", {"url": url})


# ---------------------------------------------------------------------------
# Large-response paging
# ---------------------------------------------------------------------------
@mcp.tool()
def ReadContentChunk(doc_id: str = "", offset: int = 0,
                     limit: int = CHUNK_CHARS) -> str:
    """Read the next chunk of a large tool response that was truncated.

    Use the doc_id and next_offset from the truncation notice returned by the
    original read tool.  Returns raw text plus a footer with the next offset;
    stop when the footer says "end of document".

    Args:
        doc_id: Identifier from the truncation notice (e.g.
            "IJ-DH02__WebBrowserNavigateTo").
        offset: Character offset to start at (use next_offset from the
            previous response).
        limit: Maximum characters to return (capped at 12000).
    """
    try:
        off = max(0, int(offset))
    except Exception:
        off = 0
    try:
        lim = max(1, min(int(limit), CHUNK_CHARS))
    except Exception:
        lim = CHUNK_CHARS
    text = _get_doc(doc_id)
    if text is None:
        return json.dumps({
            "error": "unknown doc_id",
            "doc_id": doc_id,
            "hint": ("Use the doc_id from the truncation notice of the "
                     "original tool response."),
        }, ensure_ascii=False)
    chunk = text[off:off + lim]
    end = off + len(chunk)
    if end >= len(text):
        footer = f"\n\n[... chars {off}-{end} of {len(text)}; end of document]"
    else:
        footer = (f"\n\n[... chars {off}-{end} of {len(text)}; "
                  f"next_offset={end}]")
    _log("ReadContentChunk",
         {"doc_id": doc_id, "offset": off, "limit": lim}, chunk[:500])
    return chunk + footer


if __name__ == "__main__":
    mcp.run()
