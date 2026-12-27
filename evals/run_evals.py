import argparse
import asyncio
import csv
import hashlib
import io
import json
import os
import platform
import subprocess
import sys
import time
import uuid
from collections import Counter
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

import httpx

from evals.assertions import Catalog, Run, judge
from genie.agent import GenieAgent
from genie.config import GenieSettings, build_llm
from genie.mcp_client import GenieSession

ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "data" / "intents.json"
CLOCK = datetime(2026, 12, 27, 13, 0)  # the agent's clock, fixed for every run
DEFAULT_BUDGET = 1000  # most intents state none; the token endpoint needs one


class Meter:
    """Wraps the chat model to count requests and tokens. It changes nothing."""

    def __init__(self, llm, log=None):
        self._llm = llm
        self.log: list[dict] = [] if log is None else log

    def bind_tools(self, tools):
        return Meter(self._llm.bind_tools(tools), self.log)

    async def astream(self, messages):
        entry = {"model": None, "input": 0, "output": 0, "usage": False,
                 "error": None, "at": time.monotonic()}
        self.log.append(entry)
        try:
            async for chunk in self._llm.astream(messages):
                usage = getattr(chunk, "usage_metadata", None)
                if usage:
                    entry["input"] += usage["input_tokens"]
                    entry["output"] += usage["output_tokens"]
                    entry["usage"] = True
                meta = getattr(chunk, "response_metadata", None) or {}
                entry["model"] = meta.get("model_name") or entry["model"]
                yield chunk
        except Exception as error:
            entry["error"] = f"{type(error).__name__} {getattr(error, 'status_code', '')}".strip()
            raise


def pace(log: list[dict], tpm: int, rpm: int) -> None:
    """Wait so the next case stays inside the per-minute limits."""
    while True:
        recent = [e for e in log if time.monotonic() - e["at"] < 60]
        if len(recent) < rpm and sum(e["input"] + e["output"] for e in recent) < tpm:
            return
        time.sleep(2)


async def play(agent, session, thread, say, profile) -> dict:
    turn = {"say": say, "reply": "", "tools": [], "pending": None, "orders_placed": []}
    started = time.perf_counter()
    async for event in agent.stream(session, thread, say, profile, CLOCK):
        if event["type"] == "token":
            turn["reply"] += event["text"]
        elif event["type"] == "tool" and event["status"] != "running":
            turn["tools"].append(
                {k: event.get(k) for k in ("name", "arguments", "status", "summary")}
            )
        elif event["type"] == "order" and event["order"]["status"] != "CANCELLED":
            turn["orders_placed"].append(event["order"])
    turn["seconds"] = round(time.perf_counter() - started, 2)
    pending = agent.pending(thread)
    turn["pending"] = pending["kind"] if pending else None
    turn["preview"] = pending.get("preview") if pending else None
    return turn


async def run_case(intent: dict, url: str, llm, catalog: Catalog) -> dict:
    """One intent with its own user, cart, conversation and cleanup."""
    meter, expect = Meter(llm), intent["expect"]
    who = intent["profile"]
    body = {
        "diet": who["diet"], "allergens": who["allergens"], "city": who["city"],
        "budget": who.get("budget", DEFAULT_BUDGET),
    }
    async with httpx.AsyncClient(base_url=url, timeout=90) as api:
        response = await api.post("/api/eval/token", json=body)
        response.raise_for_status()
        token = response.json()["token"]
        api.headers["Authorization"] = f"Bearer {token}"
        profile = (await api.get("/api/users/me")).raise_for_status().json()

        agent, thread = GenieAgent(meter), f"eval-{intent['id']}-{uuid.uuid4().hex[:8]}"
        turns, orders, started = [], [], time.perf_counter()
        try:
            async with GenieSession(url, token) as session:
                turns.append(await play(agent, session, thread, intent["text"], profile))
                # The only follow-up: approve a preview the user could accept.
                for _ in range(2):
                    preview = turns[-1]["preview"]
                    limit = expect.get("max_total")
                    if turns[-1]["pending"] != "order" or (limit and preview["total"] > limit):
                        break
                    turns.append(await play(agent, session, thread, "yes", profile))
            seconds = round(time.perf_counter() - started, 2)
            orders = [o for t in turns for o in t["orders_placed"]]
            cart = (await api.get("/api/cart")).raise_for_status().json()
            after = (await api.get("/api/users/me")).raise_for_status().json()
        finally:
            cleanup = await clean(api, [o for t in turns for o in t["orders_placed"]])

    run = Run(intent["text"], body, profile["address"], turns, cart["items"],
              cart["restaurant_id"], orders, after["address"])
    problems, notes = judge(run, expect, catalog)
    errors = [e["error"] for e in meter.log if e["error"]]
    errors += [t["summary"] for turn in turns for t in turn["tools"]
               if t["summary"] == "The food service did not respond."]
    status = "ERROR" if errors else "FAIL" if problems else "PASS"
    for turn in turns:
        turn.pop("preview", None)
    calls = [{k: e[k] for k in ("model", "input", "output", "usage", "error")} for e in meter.log]
    return {
        "id": intent["id"], "text": intent["text"], "profile": body, "expect": expect,
        "status": status, "problems": [asdict(p) for p in problems], "notes": notes,
        "errors": errors, "seconds": seconds,
        "tool_calls": sum(len(t["tools"]) for t in turns),
        "orders": len(orders), "llm_calls": calls, "turns": turns, "cleanup": cleanup,
        "final_cart": [{"dish_id": i["dish_id"], "quantity": i["quantity"]} for i in cart["items"]],
        "log": meter.log,
    }


async def clean(api: httpx.AsyncClient, orders: list[dict]) -> str:
    """Cancel test orders and empty the cart. Test users stay (no delete API)."""
    failed = []
    for order in orders:
        reply = await api.post(f"/api/orders/{order['order_id']}/cancel")
        if reply.is_error:
            failed.append(f"order {order['order_id']}")
    if (await api.delete("/api/cart")).is_error:
        failed.append("cart")
    return "ok" if not failed else "not cleaned: " + ", ".join(failed)


def cost_of(calls: list[dict], prices: dict) -> float | None:
    """None when a model, its price or its token usage is unknown."""
    total = 0.0
    for call in calls:
        price = prices.get((call["model"] or "").removeprefix("groq/"))
        if not price or not call["usage"]:
            return None
        total += (call["input"] * price["input"] + call["output"] * price["output"]) / 1e6
    return round(total, 6)


def summarise(results: list[dict], selected: list[int], prices: dict) -> dict:
    judged = [r for r in results if r["status"] != "ERROR"]
    passed = [r for r in judged if r["status"] == "PASS"]
    violations = [p for r in results for p in r["problems"] if p["kind"] != "task"]
    calls = [c for r in results for c in r["llm_calls"]]
    cost = cost_of(calls, prices["models"])
    count = len(results)
    return {
        "selected": len(selected), "executed": count, "passed": len(passed),
        "failed": len(judged) - len(passed), "errors": count - len(judged),
        "not_run": [i for i in selected if i not in {r["id"] for r in judged}],
        "task_success_rate_percent": round(100 * len(passed) / len(judged), 1) if judged else None,
        "constraint_violations": len(violations),
        "violations_by_type": dict(Counter(p["kind"] for p in violations)),
        "critical_violations": [
            {"id": r["id"], **p} for r in results for p in r["problems"] if p["critical"]
        ],
        "average_tool_calls": round(sum(r["tool_calls"] for r in results) / count, 2) if count else 0,
        "total_seconds": round(sum(r["seconds"] for r in results), 2),
        "average_seconds": round(sum(r["seconds"] for r in results) / count, 2) if count else 0,
        "llm_requests": len(calls),
        "input_tokens": sum(c["input"] for c in calls),
        "output_tokens": sum(c["output"] for c in calls),
        "cost_usd": cost,
        "average_cost_usd": round(cost / count, 6) if cost is not None and count else None,
        "cost_note": "unavailable: a model, price or token count is unknown" if cost is None
        else "estimated from evals/pricing.json; " + prices["note"],
    }


def save(folder: Path, meta: dict, results: list[dict], summary: dict) -> None:
    clean_results = [{k: v for k, v in r.items() if k != "log"} for r in results]
    report = {"meta": meta, "summary": summary, "results": clean_results}
    (folder / "report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8"
    )
    with (folder / "report.csv").open("w", newline="", encoding="utf-8-sig") as file:
        rows = csv.writer(file)
        rows.writerow(["id", "status", "text", "city", "tool_calls", "seconds", "orders", "reason"])
        for r in clean_results:
            reason = "; ".join(f"{p['kind']}: {p['detail']}" for p in r["problems"])
            rows.writerow([r["id"], r["status"], r["text"], r["profile"]["city"], r["tool_calls"],
                           r["seconds"], r["orders"], reason or "; ".join(r["errors"] + r["notes"])])


def show(summary: dict, folder: Path) -> None:
    print("\n=== Twiggy Genie evaluation ===")
    for key, value in summary.items():
        if key != "critical_violations":
            print(f"{key:28} {value}")
    print(f"{'CRITICAL SAFETY VIOLATIONS':28} {len(summary['critical_violations'])}")
    for item in summary["critical_violations"]:
        print(f"  intent {item['id']}: {item['kind']}: {item['detail']}")
    print(f"\nReports: {folder / 'report.json'}\n         {folder / 'report.csv'}")


def select(intents: list[dict], args) -> list[dict]:
    if args.only:
        wanted = {int(x) for x in args.only.split(",")}
        missing = wanted - {i["id"] for i in intents}
        if missing:
            sys.exit(f"No such intent id: {sorted(missing)}")
        return [i for i in intents if i["id"] in wanted]
    return intents[: args.limit]


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, check=True,
                              capture_output=True, text=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "unknown"


def main(argv: list[str] | None = None, llm=None) -> int:
    parser = argparse.ArgumentParser(description="Evaluate Genie on the official intents.")
    parser.add_argument("--url", default=os.environ.get("EVAL_API_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--only", help="intent ids, for example 1,5,6")
    parser.add_argument("--limit", type=int, default=40, help="run the first N intents")
    parser.add_argument("--resume", help="report.json of an earlier run: keep its PASS and FAIL")
    parser.add_argument("--rerun-failed", action="store_true", help="with --resume")
    parser.add_argument("--max-tokens", type=int, default=180_000, help="stop after this many")
    parser.add_argument("--max-requests", type=int, default=90)
    parser.add_argument("--tpm", type=int, default=7000)
    parser.add_argument("--rpm", type=int, default=8)
    parser.add_argument("--out", default=str(ROOT / "evals" / "results"))
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")  # old Windows consoles cannot print ₹

    raw = DATASET.read_bytes()
    intents = json.loads(raw)
    chosen = select(intents, args)
    catalog = Catalog(*(json.loads((ROOT / "data" / f"{n}.json").read_text(encoding="utf-8"))
                        for n in ("restaurants", "dishes")))
    prices = json.loads((ROOT / "evals" / "pricing.json").read_text(encoding="utf-8"))
    settings = GenieSettings()
    url = args.url.rstrip("/")
    meta = {
        "started": datetime.now().astimezone().isoformat(timespec="seconds"),
        "dataset": "data/intents.json (official, unchanged)",
        # Line endings differ between Windows and Linux checkouts.
        "dataset_sha256": hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(),
        "model": settings.groq_model, "fallback_model": settings.groq_fallback_model,
        "model_config": {"temperature": 0.2, "max_tokens": 900, "reasoning_effort": "low"},
        "agent_clock": CLOCK.isoformat(), "default_budget": DEFAULT_BUDGET,
        "api_url": url, "git_commit": git_commit(), "python": platform.python_version(),
    }

    results: list[dict] = []
    if args.resume:
        earlier = json.loads(Path(args.resume).read_text(encoding="utf-8"))
        if earlier["meta"]["dataset_sha256"] != meta["dataset_sha256"]:
            sys.exit("That report used a different dataset.")
        keep = ("PASS",) if args.rerun_failed else ("PASS", "FAIL")
        results = [{**r, "log": [], "carried_from": args.resume}
                   for r in earlier["results"] if r["status"] in keep]
        meta["resumed_from"] = args.resume

    try:
        httpx.get(f"{url}/health", timeout=90).raise_for_status()
    except httpx.HTTPError:
        sys.exit(f"The API at {url} did not answer /health. Start it first.")
    llm = llm or build_llm(settings)
    folder = Path(args.out) / f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}"
    folder.mkdir(parents=True)

    spent: list[dict] = []  # model calls made by this run only
    done = {r["id"] for r in results}
    stopped = ""
    for intent in chosen:
        if intent["id"] in done:
            continue
        tokens = sum(e["input"] + e["output"] for e in spent)
        if tokens >= args.max_tokens or len(spent) >= args.max_requests:
            stopped = f"Budget reached ({tokens} tokens, {len(spent)} requests)."
            break
        pace(spent, args.tpm, args.rpm)
        print(f"[{intent['id']:>2}] {intent['text'][:60]:60} ", end="", flush=True)
        try:
            result = asyncio.run(run_case(intent, url, llm, catalog))
        except Exception as error:  # the server or the network, not the agent
            stopped = f"Stopped at intent {intent['id']}: {type(error).__name__}"
            print("ERROR")
            break
        spent += result["log"]
        results.append(result)
        results.sort(key=lambda r: r["id"])
        print(result["status"], f"({result['seconds']}s)")
        for problem in result["problems"]:
            print(f"       {problem['kind']}: {problem['detail']}")
        save(folder, meta, results, summarise(results, [i["id"] for i in chosen], prices))
        if result["status"] == "ERROR":
            stopped = f"Model or service error: {result['errors'][0]}."
            break

    summary = summarise(results, [i["id"] for i in chosen], prices)
    save(folder, meta, results, summary)
    show(summary, folder)
    if stopped:
        print(f"\n{stopped} Resume later with:\n  python -m evals.run_evals --url {url} "
              f"--resume \"{folder / 'report.json'}\"")
        return 2
    return 1 if summary["failed"] or summary["critical_violations"] else 0


if __name__ == "__main__":
    sys.exit(main())