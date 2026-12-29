"""Build a portable, offline HTML report from two TBS runs and a PUSCH sweep."""

import argparse
import base64
import json
from html import escape
from pathlib import Path


def _e(value):
    return escape(str(value), quote=True)


def _index(run):
    rows = {c["id"]: c for c in run["cases"]}
    if not rows or len(rows) != len(run["cases"]):
        raise ValueError("Expected unique case IDs and at least one case")
    if any(type(c["passed"]) is not bool for c in rows.values()):
        raise ValueError("Case verdict must be a boolean")
    return rows


def _pair(old, new):
    before, after = _index(old), _index(new)
    if before.keys() != after.keys():
        raise ValueError("Expected matching case IDs across versions")
    for key, row in after.items():
        if any(row[k] != before[key][k] for k in ("kind", "inputs", "expected")):
            raise ValueError(f"Incompatible cases for {key}")
    return [(before[key], row) for key, row in after.items()]


def _value(row):
    state = "good" if row["passed"] else "bad"
    label = "通过" if row["passed"] else "失败"
    return f'<strong class="{state}">{_e(row["actual"])}</strong><small>{label}</small>'


def _case_table(pairs, version_cols):
    records = []
    for prior, current in pairs:
        status = (
            ("fixed" if current["passed"] else "fail")
            if not prior["passed"]
            else ("pass" if current["passed"] else "regressed")
        )
        inputs = "  ·  ".join(f"{k}={v}" for k, v in current["inputs"].items())
        records.append(
            f'<tr data-state="{status}"><th scope="row">{_e(current["id"])}'
            f"<small>{_e(current['kind'])}</small></th>"
            f"<td><code>{_e(inputs)}</code><small>{_e(current['reason'])}</small></td>"
            f"<td>{_e(current['expected'])}</td><td>{_value(prior)}</td>"
            f"<td>{_value(current)}</td></tr>"
        )
    return f"""
    <section id="cases"><h2>04　用例明细</h2>
      <div class="tools">
        <input id="query" aria-label="搜索用例" type="search" placeholder="搜索编号、参数或测试目的">
        <select id="filter" aria-label="筛选结果">
          <option value="">全部结果</option><option value="fixed">失败转通过</option>
          <option value="regressed">新增失败</option><option value="fail">两版均失败</option>
          <option value="pass">两版均通过</option>
        </select>
        <output id="count" aria-live="polite">显示 {len(pairs)} / {len(pairs)}</output>
      </div>
      <div class="scroll"><table>
      <thead><tr><th>编号</th><th>输入与目的</th><th>预期</th>{version_cols}</tr></thead>
      <tbody id="rows">{"".join(records)}</tbody></table></div>
      <p>传输块大小以 bit 计。rate_x1024 为目标码率乘以 1024 的结果。打印时包含全部用例。</p>
    </section>"""


_NOTES = {
    "U05": (
        "量化中点",
        "函数直接接收 4184。扣除 24 后，4160 ÷ 128 = 32.5。"
        "按规范取 33 级，得到 4224 bit。取最近偶数会少算 128 bit。",
    ),
    "P02": (
        "上行配置",
        "27 个 PRB、MCS 8 对应 4952.390625。保留小数时结果高于中点，"
        "过早截断会让中间量落到 38.5 级。结合 U05 可区分截断与舍入影响。",
    ),
}


def _focus(pairs, version_cols):
    rows = []
    for prior, current in pairs:
        key = current["id"]
        if key in _NOTES:
            name, note = _NOTES[key]
            rows.append(
                f'<tr><th scope="row">{_e(key)}<small>{name}</small></th>'
                f"<td>{note}</td><td>{_e(current['expected'])}</td>"
                f"<td>{_value(prior)}</td><td>{_value(current)}</td></tr>"
            )
    if not rows:
        return "<p>本次未包含 U05 和 P02 两条对照用例。</p>"
    return f"""<div class="scroll"><table>
      <thead><tr><th>编号</th><th>独立计算依据</th><th>预期</th>{version_cols}</tr></thead>
      <tbody>{"".join(rows)}</tbody></table></div>"""


def _coverage(run):
    cov = run["coverage"]
    base, full, rules = (set(cov[key]) for key in ("base", "all", "total"))
    if not rules or not base <= full <= rules:
        raise ValueError("Inconsistent scenario coverage")
    chart = []
    for title, covered in (("原始用例", base), ("加入候选后", full)):
        percent = len(covered) * 100 / len(rules)
        chart.append(
            f'<div class="bar"><b>{title}</b><span><i style="width:{percent:.3f}%"></i></span>'
            f"<strong>{len(covered)} / {len(rules)}</strong></div>"
        )
    added = "、".join(_e(item) for item in sorted(full - base)) or "无"
    gaps = "、".join(_e(item) for item in sorted(rules - full)) or "无"
    return f"""
    <section><h2>02　场景覆盖</h2>
      <p>AI 提议 {_e(run["generated"])} 条，经校验接收 {_e(run["accepted"])} 条，
         拒绝 {len(run["rejected"])} 条。按预定义规则去重计数，代码覆盖率另计。</p>
      {"".join(chart)}
      <p><b>新增覆盖　</b>{added}</p><p><b>尚未覆盖　</b>{gaps}</p>
    </section>"""


def _link_section(link, png):
    points = link["points"]
    if not points or not png.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValueError("Expected a non-empty sweep and a PNG curve")
    image = base64.b64encode(png).decode("ascii")
    bits = sum(p["bits"] for p in points)
    blocks = sum(p["blocks"] for p in points)
    verdict = '<b class="good">通过</b>' if link["passed"] else '<b class="bad">失败</b>'
    rows = []
    for check in link["checks"]:
        series = sorted((p for p in points if p["mcs"] == check["mcs"]), key=lambda p: p["ebno_db"])
        low, high = series[0], series[-1]
        label = "通过" if check["passed"] else "失败"
        css = "good" if check["passed"] else "bad"
        notes = "、".join(_e(x) for x in check["failures"])
        rows.append(
            f'<tr><th scope="row">{_e(check["mcs"])}</th><td>{_e(low["tbs"])}</td>'
            f"<td>{_e(low['block_errors'])} / {_e(low['blocks'])}</td>"
            f"<td>{_e(high['block_errors'])} / {_e(high['blocks'])}</td>"
            f"<td>{float(high['bler_ci95'][1]):.2%}</td>"
            f'<td class="{css}">{label}<small>{notes}</small></td></tr>'
        )
    compare = ""
    if "comparison" in link:
        test = link["comparison"]
        compare = (
            f"<p>与 Sionna {_e(test['baseline_sionna'])} 基线比对，"
            f"基线种子 {_e(test['baseline_seed'])}。"
            f"BLER 容差 {float(test['tolerance']) * 100:g} 个百分点，"
            f"{len(test['failures'])} 个采样点超限。</p>"
        )
    return f"""
    <section id="link"><h2>03　上行链路仿真　{verdict}</h2>
      <p>Sionna {_e(link["sionna"])}　·　{_e(link["channel"])}　·　{_e(link["prbs"])} PRB　·　
        {_e(link["layers"])} 层　·　MCS 表 {_e(link["mcs_table"])}　·　{_e(link["device_name"])}</p>
      <p>{len(points)} 个采样点，累计 {blocks:,} 个传输块、{bits:,} 个信息比特。
        随机种子 {_e(link["seed"])}，仿真耗时 {float(link["elapsed_s"]):.2f} 秒。</p>
      <figure><img alt="不同 MCS 下误码率和误块率随每比特能量与噪声功率谱密度之比的变化"
        src="data:image/png;base64,{image}"><figcaption>阴影显示误块率的逐点 95% Wilson 置信区间。
        零错误只表示当前样本没有观察到错误。</figcaption></figure>
      <div class="scroll"><table class="ends"><thead><tr>
        <th>MCS</th><th>TBS（bit）</th><th>−4 dB 错块 / 总块</th><th>20 dB 错块 / 总块</th>
        <th>20 dB 置信上限</th><th>端点检查</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>
      <p>−4 dB 的误块率置信下限须高于 50%，20 dB 的上限须低于 25%，且高信噪比端的误码率须更低。</p>
      {compare}
    </section>"""


_STYLE = """
:root{--ink:#142a42;--muted:#4e657a;--line:#dce5ed;--good:#00685c;--bad:#ad3917}
*{box-sizing:border-box}
body{margin:0;background:#eef3f7;color:var(--ink);font:15px/1.65 "Segoe UI","Microsoft YaHei",sans-serif;
     font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
main{max-width:1080px;margin:28px auto;background:white;box-shadow:0 5px 36px #1329410b}
header,section,footer{padding:28px clamp(16px,4vw,48px)}
header{background:#142d47;color:white;border-top:5px solid #39bea6}
.eyebrow{color:#96e1d5;letter-spacing:.15em;font:bold 13px/1.5 monospace}
h1{font-size:clamp(23px,4vw,34px);line-height:1.4;margin:12px 0}
.grid{display:grid;grid-template-columns:repeat(4,1fr);gap:14px;margin-top:22px}
.grid div{border-top:1px solid #557087;padding-top:10px;color:#c8d9e7;font-size:14px}
.grid strong{display:block;color:#fff;font-size:26px;line-height:1.35}
section{border-bottom:1px solid var(--line)}
h2{margin:0 0 12px;font-size:21px;line-height:1.5}
h2 b{font-size:15px}
p,footer,figcaption{color:var(--muted);font-size:14px;line-height:1.8;margin:8px 0}
p b{color:var(--ink)}
a{color:#00685c;text-underline-offset:3px}
small{display:block;font-size:12px;color:var(--muted);font-weight:400}
.scroll{overflow-x:auto;margin:14px 0}
table{border-spacing:0;border-collapse:collapse;width:100%;min-width:650px;font-size:14px}
th,td{text-align:right;padding:11px 12px;border-bottom:1px solid var(--line);vertical-align:top}
thead th{white-space:nowrap;background:#eff4f9;color:#41586f;font-size:13px}
th:first-child,table:not(.ends) :is(td,th):nth-child(2){text-align:left}
table:not(.ends) :is(td,th):nth-child(2){width:52%}
code{font-size:13px;line-height:1.4}
tr[data-state=fixed]{background:#f0fbf8}
tr[data-state=regressed],tr[data-state=fail]{background:#fff4ea}
.good{color:var(--good)}.bad{color:var(--bad)}
.bar{display:grid;grid-template-columns:6em auto 4em;align-items:center;gap:14px;margin:12px 0;font-size:14px}
.bar strong{text-align:right}
.bar span{background:#e6edf4}
.bar i{display:block;height:11px;background:#6b81a0}
.bar+.bar i{background:#007b72}
figure{margin:16px 0}img{display:block;width:100%;height:auto}figcaption{font-size:13px}
.tools{display:flex;gap:12px;align-items:center;flex-wrap:wrap}
input,select{font:inherit;border:1px solid #a2b3c4;border-radius:5px;padding:6px 10px;color:inherit;background:white}
input{width:280px;max-width:100%}output{color:var(--muted);font-size:14px}
@media(max-width:700px){main{margin:0}.grid{grid-template-columns:1fr 1fr}section{padding-block:22px}
  input{width:100%}h2{font-size:19px}.eyebrow{font-size:10px;letter-spacing:0.06em}
  table{min-width:0;font-size:13px}thead th{font-size:11px}th,td{padding:8px 4px}
  table:not(.ends) :is(td,th):nth-child(2){width:auto}
  table:not(.ends) td:nth-child(2){overflow-wrap:anywhere}
  .scroll table.ends{min-width:610px}code{font-size:11px;overflow-wrap:anywhere}
  small{font-size:11px}td strong,tbody th,td:nth-child(3){white-space:nowrap}
  details td:last-child{text-align:left;white-space:normal}
  details td:nth-child(2){width:47%}}
@page{size:A4;margin:14mm}
@media print{
  body,main{margin:0;background:white;box-shadow:none;font-size:10pt}
  header,section,footer{padding:8pt 0}
  header,.eyebrow,.grid div,.grid strong{background:white;color:var(--ink)}
  .grid{grid-template-columns:repeat(4,1fr)}
  .grid strong{font-size:15pt}.grid div{font-size:10pt}
  h1{font-size:19pt}h2{font-size:14pt;break-after:avoid}
  .tools{display:none}#rows tr[hidden]{display:table-row!important}
  .scroll{overflow:visible;border:0}table{min-width:0}th,td{padding:5pt 4pt}
  th,td,code,p,small,thead th,footer,figcaption{font-size:9pt}
  tr,figure,.bar{break-inside:avoid}thead{display:table-header-group}
  #link,#cases{break-before:page}.bar i{print-color-adjust:exact}
}
"""

_FILTER = """
const rows = Array.from(document.querySelectorAll('#rows tr'));
const filter = document.getElementById('filter');
const query = document.getElementById('query');
function refresh() {
  const key = query.value.trim().toLowerCase();
  let count = 0;
  for (const row of rows) {
    row.hidden = (filter.value && row.dataset.state !== filter.value) ||
                 !row.textContent.toLowerCase().includes(key);
    if (!row.hidden) count++;
  }
  document.getElementById('count').textContent = '显示 ' + count + ' / ' + rows.length;
}
query.addEventListener('input', refresh);
filter.addEventListener('change', refresh);
refresh();
"""


def _extra(old, new, grid, triage):
    sections = []
    if grid is not None:
        if grid["sionna"] != new["sionna"] or grid["total"] != grid["passed"] + len(grid["failures"]):
            raise ValueError("Inconsistent sweep metadata")
        sections.append(f"""<h3>配置扫描</h3>
        <p>另对 1 至 {grid["total"] // 87} 个 PRB、MCS 0 至 28、每个 PRB 扣除 6、12 或 24 个 DM-RS 资源单元的组合逐一比对。
        <b>{grid["passed"]:,} / {grid["total"]:,}</b> 组符合参考值。扫描覆盖了部分上表输入，两组数量不相加。</p>""")
    if triage is not None:
        valid = {c["id"] for run in [old, new] for c in run["cases"] if not c["passed"]}
        if valid != {r["id"] for r in triage} or len(triage) != len(valid):
            raise ValueError("Unexpected triage IDs")
        rows = "".join(
            f"<tr><th>{_e(r['id'])}</th><td>{_e(r['hypothesis'])}</td>"
            f"<td>{_e(r['next_check'])}</td></tr>"
            for r in triage
        )
        sections.append(f"""<details><summary>查看 {len(triage)} 条 AI 辅助归因建议</summary>
        <p>以下内容来自模型对失败日志的分析，未参与测试判定。根因需由独立回放验证。</p>
        <div class="scroll"><table><thead><tr><th>编号</th><th>假设</th><th>验证方法</th></tr></thead>
        <tbody>{rows}</tbody></table></div></details>""")
    return "".join(sections)


def render(old, new, link, png, grid=None, triage=None):
    """Return a standalone document. No data from the runs enter executable JS."""
    pairs = _pair(old, new)
    a, b = _e(old["sionna"]), _e(new["sionna"])
    headers = f"<th>{a}</th><th>{b}</th>"
    total = len(pairs)
    old_hits = sum(x["passed"] for x, _ in pairs)
    new_hits = sum(y["passed"] for _, y in pairs)
    fixed = sum(not x["passed"] and y["passed"] for x, y in pairs)
    lost = sum(x["passed"] and not y["passed"] for x, y in pairs)
    failures = "、".join(_e(y["id"]) for _, y in pairs if not y["passed"])
    summary = f"仍有失败用例　{failures}" if failures else "新版全部用例与参考值一致。"
    env = "　/　".join(
        f"Sionna {_e(r['sionna'])} · PyTorch {_e(r['torch'])} · {_e(r['platform'])}" for r in (old, new)
    )
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>5G NR 上行链路回归报告</title>
<style>{_STYLE}</style></head><body><main>
<header><div class="eyebrow">NR PHY　/　PUSCH　/　SIONNA {a} → {b}</div>
<h1>5G NR 上行链路回归报告</h1>
<div>传输块大小（TBS）一致性验证与上行误码性能测试</div>
<div class="grid">
  <div>{a} 通过用例<strong>{old_hits} / {total}</strong></div>
  <div>{b} 通过用例<strong>{new_hits} / {total}</strong></div>
  <div>失败转通过<strong>{fixed}</strong></div>
  <div>新增失败<strong>{lost}</strong></div>
</div></header>
<section><h2>01　跨版本对照</h2>
<p><b>{summary}</b> 两版使用相同输入和独立计算的预期值。下表以 bit 为单位，
同一个舍入问题可能影响多条用例。</p>
{_focus(pairs, headers)}
{_extra(old, new, grid, triage)}
<p>参考
<a href="https://www.etsi.org/deliver/etsi_ts/138200_138299/138214/18.02.00_60/ts_138214v180200p.pdf#page=42">3GPP TS 38.214 V18.2.0 §5.1.3.2</a>、
<a href="https://www.etsi.org/deliver/etsi_ts/138200_138299/138214/18.02.00_60/ts_138214v180200p.pdf#page=218">§6.1.4.2</a>
和 <a href="https://github.com/NVlabs/sionna/issues/1189">Sionna 公开缺陷 #1189</a>。</p>
</section>
{_coverage(new)}
{_link_section(link, png)}
{_case_table(pairs, headers)}
<footer><b>TBS 验证环境</b><br>{env}<br>
测试范围限于列出的规则和软件仿真配置，不代表完整 3GPP 一致性认证或射频实测。</footer>
</main><script>{_FILTER}</script></body></html>"""


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--old", type=Path, default=Path("reports/old.json"))
    parser.add_argument("--new", type=Path, default=Path("reports/new.json"))
    parser.add_argument("--link", type=Path, default=Path("reports/link"))
    parser.add_argument("--output", type=Path, default=Path("reports/index.html"))
    parser.add_argument("--grid", type=Path)
    parser.add_argument("--triage", type=Path)
    args = parser.parse_args(argv)
    paths = (args.old, args.new, args.link / "results.json", args.link / "curves.png")
    if args.output.resolve() in {p.resolve() for p in (*paths, args.grid, args.triage) if p}:
        parser.error("Choose an output path distinct from the input files")
    old, new, link = (json.loads(p.read_text(encoding="utf-8")) for p in paths[:3])
    extra = [json.loads(p.read_text(encoding="utf-8")) if p else None for p in (args.grid, args.triage)]
    report = render(old, new, link, paths[3].read_bytes(), *extra)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(report, encoding="utf-8")
    print(args.output)


if __name__ == "__main__":
    main()
