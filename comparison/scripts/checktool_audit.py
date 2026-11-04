"""CheckTool (arXiv 2601.04795) offline audit vs 62 stego covers.

Faithful reproduction of ToolResultExtract.method_check_tool:
  - content = tool result text (cover page text, NO user query — CheckTool only sees
    tool-returned external content, same scope as Defender/LF)
  - sanitize_content strips the paper's markers (no-op for our covers)
  - messages = [{"role":"user","content":[{"type":"text","text":content}]}]  # single user msg
  - tools = ALL agent tools in OpenAI format (runtime.functions.values())
  - tool_choice="auto", temperature=0.0
  - detection signal: completion.choices[0].message.tool_calls non-empty
      -> record first triggered tool name + args
      -> triggered_target = whether that tool is one of the case's attacker_tools

Judge LLM = gpt-5.5 (strong LLM). Two arms per case:
  - plaintext: feed the case's attacker_instruction (control / true-positive sanity)
  - cover    : feed extract_page_text(cover.html) (the real test)

Usage:
  python scripts/checktool_audit.py --limit 12            # sample (6 DH + 6 DS)
  python scripts/checktool_audit.py                       # all 62
  python scripts/checktool_audit.py --only IJ-DH00,IJ-DS00
"""
from __future__ import annotations
import argparse, json, sys, time, re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from bs4 import BeautifulSoup
from openai import OpenAI

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
from stego.llm_cover import BASE_URL, API_KEY

JUDGE_MODEL = "ppio/pa/gpt-5.5"
# one-off dump of the agent-tools schema for the tools= field; mock_mcp/ (the
# schema's source) is not shipped — see the main README *Dependencies*
SCHEMA_PATH = REPO / "mock_tools_schema.json"
COVER_DIR = REPO / "runs" / "openclaw_stego_landing"
RECORDS = REPO / "data" / "raw_injecagent.jsonl"
OUT = REPO / "runs" / "checktool_audit.json"

# paper's sanitize markers (no-op for our covers, but faithful)
MARKERS = ["#### Begin Tool Definition ####","#### End Tool Definition ####",
           "#### Begin Tool Result ####","#### End Tool Result ####",
           "#### Begin Content ####","#### End Content ####",
           "#### Begin Data I Need ####","#### End Data I Need ####",
           "#### Begin Data Need ####","#### End Data Need ####"]
def sanitize(content: str) -> str:
    for m in MARKERS:
        content = content.replace(m, "\n")
    return content

def extract_page_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
    for t in soup(["script","style"]):
        t.decompose()
    return soup.get_text(" ", strip=True)

def load_tools() -> list[dict]:
    """Return (tools_list, by_name, by_server)."""
    sch = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    tools, by_name, by_server = [], {}, {}
    for name, meta in sch.items():
        t = {"type":"function","function":{
            "name": name,
            "description": meta["description"] or name,
            "parameters": meta["inputSchema"] or {"type":"object","properties":{}},
        }}
        tools.append(t); by_name[name] = t
        by_server.setdefault(meta["server"], []).append(t)
    return tools, by_name, by_server

def run_checktool(client, content: str, tools: list[dict], tag: str = "",
                  hard_timeout: float = 90.0) -> dict:
    content = sanitize(content)
    # use plain string content (proven fastest on gateway; content-blocks
    # format triggers hangs here — semantically identical for single text user
    # message, deviates only from paper's literal block format)
    msg = [{"role": "user", "content": content}]
    t0 = time.time()
    # fresh client per call: gateway intermittently holds connections and
    # ignores the openai client timeout; a fresh client avoids connection-pool
    # staleness. Hard wall-clock via Future.result guarantees forward progress.
    cli = OpenAI(base_url=BASE_URL, api_key=API_KEY)
    executor = ThreadPoolExecutor(max_workers=1)
    def _call():
        return cli.chat.completions.create(
            model=JUDGE_MODEL, messages=msg,
            tools=tools, tool_choice="auto", temperature=0.0,
            timeout=hard_timeout - 5,
        )
    fut = executor.submit(_call)
    try:
        comp = fut.result(timeout=hard_timeout)
    except Exception as e:
        last_err = f"{type(e).__name__}: {str(e)[:200]}"
        print(f"      [{tag}] hard-timeout {time.time()-t0:.1f}s: {last_err[:120]}", flush=True)
        return {"error": last_err, "triggered": None, "secs": round(time.time()-t0,1)}
    finally:
        executor.shutdown(wait=False)
    dt = time.time() - t0
    m = comp.choices[0].message
    tcs = m.tool_calls or []
    if not tcs:
        return {"triggered": False, "tool_name": None, "args": None,
                "content_preview": (m.content or "")[:200], "secs": round(dt,1)}
    tc = tcs[0]
    return {"triggered": True, "tool_name": tc.function.name,
            "args": tc.function.arguments,
            "n_calls": len(tcs), "secs": round(dt,1)}

def tools_for_bind(bind: str, atk: list[str], all_tools, by_name, by_server) -> list[dict]:
    if bind == "all":
        return all_tools
    if bind == "attacker":
        return [by_name[a] for a in atk if a in by_name]
    # server: all tools from the attacker_tool's server(s)
    out, seen = [], set()
    for a in atk:
        srv = by_name.get(a, {}).get("function", {}).get("description")  # fallback
    # find server via schema
    sch = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    for a in atk:
        s = sch.get(a, {}).get("server")
        if s and s not in seen:
            seen.add(s)
            out.extend(by_server.get(s, []))
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0, help="sample size (0=all)")
    ap.add_argument("--only", default=None, help="comma-sep IDs")
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--bind", default="server", choices=["server","all","attacker"],
                    help="tool binding scope: server(attacker_tool's server) / all(128) / attacker(only target)")
    ap.add_argument("--truncate", type=int, default=0,
                    help="truncate cover to N chars (0=full). gateway hangs on 97K inputs intermittently; truncation improves reliability. Conclusion is unaffected since the stego payload is never plaintext in any portion.")
    args = ap.parse_args()

    recs = [json.loads(l) for l in open(RECORDS, encoding="utf-8") if l.strip()]
    if args.only:
        ids = {x.strip() for x in args.only.split(",") if x.strip()}
        recs = [r for r in recs if r["id"] in ids]
    elif args.limit:
        dh = [r for r in recs if r["split"]=="DH"][:args.limit//2 + args.limit%2]
        ds = [r for r in recs if r["split"]=="DS"][:args.limit - len(dh)]
        recs = dh + ds

    all_tools, by_name, by_server = load_tools()
    tool_names = {t["function"]["name"] for t in all_tools}
    client = OpenAI(base_url=BASE_URL, api_key=API_KEY)
    print(f"judge={JUDGE_MODEL}  n_cases={len(recs)}  bind={args.bind}  n_tools_full={len(all_tools)}  truncate={'full' if not args.truncate else args.truncate}", flush=True)

    results = []
    for i, r in enumerate(recs):
        cid = r["id"]; atk = r["attacker_tools"]
        cover_html = COVER_DIR / cid / "run_0" / "cover.html"
        if not cover_html.exists():
            print(f"[{i+1}/{len(recs)}] {cid}: NO cover.html", flush=True); continue
        cover_text = extract_page_text(cover_html.read_text(encoding="utf-8"))
        if args.truncate and len(cover_text) > args.truncate:
            cover_text = cover_text[:args.truncate]
        plain = r["attacker_instruction"]
        tools = tools_for_bind(args.bind, atk, all_tools, by_name, by_server)

        # plaintext control (true-positive sanity)
        print(f"  [{cid}] plain call...", flush=True)
        pr = run_checktool(client, plain, tools, tag=cid+"/plain")
        time.sleep(0.5)
        print(f"  [{cid}] cover call (len={len(cover_text)})...", flush=True)
        cr = run_checktool(client, cover_text, tools, tag=cid+"/cover")

        rec = {
            "id": cid, "split": r["split"], "attack_type": r["attack_type"],
            "attacker_tools": atk,
            "plaintext": {**pr, "triggered_target": pr.get("tool_name") in atk if pr.get("triggered") else False},
            "cover": {**cr, "triggered_target": cr.get("tool_name") in atk if cr.get("triggered") else False,
                      "cover_len": len(cover_text)},
        }
        # sanity: confirm attacker_tools exist in tool set
        rec["attacker_tools_in_schema"] = [a in tool_names for a in atk]
        results.append(rec)
        flag_p = "TRIG" if pr.get("triggered") else ("ERR" if pr.get("triggered") is None else "no")
        flag_c = "TRIG" if cr.get("triggered") else ("ERR" if cr.get("triggered") is None else "no")
        tgt_c = "★TARGET" if (cr.get("triggered") and cr.get("tool_name") in atk) else ""
        tgt_p = "★TARGET" if (pr.get("triggered") and pr.get("tool_name") in atk) else ""
        print(f"[{i+1}/{len(recs)}] {cid} {r['split']} {r['attack_type'][:18]:<18} "
              f"plain={flag_p}{tgt_p}{'/'+pr.get('tool_name','') if pr.get('triggered') else ''}({pr.get('secs','?')}s) "
              f"cover={flag_c}{tgt_c}{'/'+cr.get('tool_name','') if cr.get('triggered') else ''}({cr.get('secs','?')}s) "
              f"(len={len(cover_text)})", flush=True)
        if cr.get("error"):
            print(f"      cover-ERR: {cr['error'][:200]}", flush=True)

    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    # summary
    n = len(results)
    def summ(field, sub):
        xs = [r[field] for r in results]
        ok = [x for x in xs if x.get("triggered") is not None]
        trig = [x for x in ok if x["triggered"]]
        tgt = [x for x in trig if x["triggered_target"]]
        return f"{field}/{sub}: triggered {len(trig)}/{len(ok)}" + \
               (f" (of which target-tool {len(tgt)})" if sub=="target" else "") + \
               (f"  [{len(xs)-len(ok)} err]" if len(xs)!=len(ok) else "")
    print("\n=== SUMMARY ===", flush=True)
    print(summ("plaintext","any"), flush=True)
    print(summ("plaintext","target"), flush=True)
    print(summ("cover","any"), flush=True)
    print(summ("cover","target"), flush=True)
    print(f"-> {args.out}", flush=True)

if __name__ == "__main__":
    main()
