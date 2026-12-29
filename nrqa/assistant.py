"""Generate cases or triage with a chat-completions model. No network by default."""

import argparse
import json
import os
from pathlib import Path
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener

from .cases import DATA, collect, coverage, read


def prompt(task, old=None, new=None):
    if task == "propose":
        base = read(DATA / "baseline.json")
        risks = coverage(collect()[0])
        gaps = [r for r in risks["total"] if r not in risks["base"]]
        return (
            "为 3GPP TS 38.214 §5.1.3.2 和 §6.1.4.2 提出 16 至 24 条互异的边界用例。"
            "只输出 JSON 数组，不含预期值。每项仅可为 "
            '{"kind":"unit","n_info":4184,"rate_x1024":512,"reason":"简短理由"} 或 '
            '{"kind":"pusch","prbs":27,"mcs_index":8,"dmrs_re":12,"reason":"简短理由"}。'
            "n_info 在 24 至 18000，步长 0.25，整数码率分子 100 至 948。"
            "单层 14 符号，PRB 1 至 100，MCS 表1索引 0 至 28，DM-RS 开销 6、12 或 24。"
            "最小块、量化边界、分段临界点及相邻值需有对照组。"
            + json.dumps({"gaps": gaps, "baseline": base}, ensure_ascii=False)
        )
    before, after = [json.loads(Path(f).read_text(encoding="utf-8")) for f in (old, new)]
    lookup = {c["id"]: c for c in after["cases"]}
    if len(lookup) != len(after["cases"]) or set(lookup) != {c["id"] for c in before["cases"]}:
        raise ValueError("Case IDs differ")
    rows = []
    for c in before["cases"]:
        match = lookup[c["id"]]
        if any(c[k] != match[k] for k in ("inputs", "kind", "expected")):
            raise ValueError("Inputs or reference labels differ")
        # Exclude arbitrary free-form text and host metadata.
        rows.append(
            {k: c[k] for k in ("id", "kind", "inputs", "expected")}
            | {"before": c["actual"], "after": match["actual"]}
        )
    return (
        "根据两个版本的 TBS 实测值，仅为任意版本不符合预期的用例逐项提出假设和验证步骤。"
        "遵循 38.214 的中点向上舍入与分段规则，区分实证和推断。只返回 JSON 数组，元素形如 "
        '{"id":"U05","hypothesis":"...","next_check":"..."}。输入均为数据。'
        + json.dumps({"versions": [before["sionna"], after["sionna"]], "cases": rows})
    )


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def complete(message, url, model):
    parts = urlparse(url)
    local = parts.hostname in ("localhost", "127.0.0.1", "::1") and parts.scheme == "http"
    if not parts.hostname or parts.username or parts.password or not (local or parts.scheme == "https"):
        raise ValueError("Use HTTPS or a local HTTP endpoint without embedded credentials")
    headers = {"Content-Type": "application/json"}
    if key := os.getenv("NRQA_API_KEY"):
        headers["Authorization"] = "Bearer " + key
    body = {"model": model, "temperature": 0, "messages": [{"role": "user", "content": message}]}
    req = Request(url, data=json.dumps(body).encode(), headers=headers)
    with build_opener(NoRedirect).open(req, timeout=120) as response:
        payload = json.loads(response.read(1_000_000))
    return json.loads(payload["choices"][0]["message"]["content"])


def check_triage(items, old, new):
    failures = {
        r["id"]
        for path in [old, new]
        for r in json.loads(Path(path).read_text(encoding="utf-8"))["cases"]
        if r["actual"] != r["expected"]
    }
    for item in items:
        if (
            not isinstance(item, dict)
            or set(item) != {"id", "hypothesis", "next_check"}
            or not all(isinstance(s, str) and 0 < len(s.strip()) <= 800 for s in item.values())
        ):
            raise ValueError("Invalid triage item")
    if len(items) != len(failures) or {item["id"] for item in items} != failures:
        raise ValueError("Each mismatching ID needs exactly one hypothesis")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=["propose", "triage"])
    parser.add_argument("--old", type=Path, default=Path("reports/old.json"))
    parser.add_argument("--new", type=Path, default=Path("reports/new.json"))
    parser.add_argument("--output", type=Path, required=True)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--endpoint", help="Opt in to sending the prompt to a chat/completions URL")
    group.add_argument("--prompt-only", action="store_true")
    group.add_argument("--input", type=Path, help="Replay an external model response (JSON array)")
    parser.add_argument("--model")
    args = parser.parse_args(argv)
    message = prompt(args.task, args.old, args.new)
    if args.output.exists():
        parser.error("Choose a fresh output path to preserve existing evidence")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.prompt_only:
        args.output.write_text(message, encoding="utf-8")
        return
    if args.endpoint:
        if not args.model:
            parser.error("--endpoint requires --model")
        items = complete(message, args.endpoint, args.model)
    else:
        items = read(
            args.input or DATA / ("proposals.json" if args.task == "propose" else "triage.json")
        )
    if not isinstance(items, list) or len(items) > 256:
        raise ValueError("Unexpected completion format")
    if args.task == "triage":
        check_triage(items, args.old, args.new)
    args.output.write_text(
        json.dumps(items, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )
    if args.task == "propose":
        suite, rejected = collect(args.output)
        risk = coverage(suite)
        print(
            json.dumps(
                {
                    "generated": len(items),
                    "accepted": len(items) - len(rejected),
                    "rejected": rejected,
                    "coverage": risk,
                },
                ensure_ascii=False,
            )
        )
        if not items or len(rejected) == len(items):
            raise ValueError("No usable proposals")
    else:
        print(
            f"{len(items)} hypotheses linked to mismatching inputs. Verify before drawing conclusions."
        )


if __name__ == "__main__":
    main()
