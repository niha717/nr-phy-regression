# 公开问题 #1189 的复现与回归

[原始报告](https://github.com/NVlabs/sionna/issues/1189)指出，量化中点向偶数取整时可能低估传输块大小。以下为本仓库对两个 PyPI 发行包的本地复测，不代表上游缺陷由本项目首次发现或修复。

## 最小复现

在仓库根目录进入 README 所述 Python 环境。两个版本都只用 CPU 计算 TBS。

```bash
python -m pip install --target .legacy --no-deps sionna-no-rt==2.1.0
PYTHONPATH="$PWD/.legacy" python -m nrqa.audit --legacy --output reports/old.json
python -m nrqa.audit --output reports/new.json
PYTHONPATH="$PWD/.legacy" python -m nrqa.trace --output reports/trace-old.json
python -m nrqa.trace --output reports/trace-new.json
```

仅检查 U05 时，可在装有任一版本的环境中执行：

```python
from sionna.phy.nr.utils import calculate_tb_size

result = calculate_tb_size(modulation_order=4, target_coderate=0.5,
                           target_tb_size=4184, num_coded_bits=20000,
                           return_cw_length=False)
assert int(result[0]) == 4224, int(result[0])
```

## 五条失败记录怎样关联

| 编号 | 输入 | 2.1.0 | 2.2.1 | 参考值（bit） |
| --- | --- | ---: | ---: | ---: |
| U05 | 4184 | 4096 | 4224 | 4224 |
| P02 | 27 PRB、MCS 8、每 PRB 12 DM-RS RE | 4864 | 4992 | 4992 |
| A08 | 4440 | 4352 | 4480 | 4480 |
| A13 | 8344 | 8192 | 8456 | 8456 |
| A23 | 27 PRB、MCS 8、每 PRB 6 DM-RS RE | 4864 | 4992 | 4992 |

**直接输入中点。** 按 [TS 38.214 §5.1.3.2 第四步](https://www.etsi.org/deliver/etsi_ts/138200_138299/138214/18.02.00_60/ts_138214v180200p.pdf#page=42)，U05 的商为 (4184 − 24) / 128 = 32.5，向上取 33 后得到 4224。旧版取 32，少算 128 bit。4183、4185 以及商为 33.5 的 4312 在两版中均符合预期。A08 在 34.5 上复现同类差异，相邻 4439 和 4441 符合预期。

**从配置进入函数。** P02 根据单层分配得到 27 × 156 × 2 × 602 / 1024 = 4952.390625。追踪显示这两个已安装发行包均传入整数 4952，从而将商变为 38.5。旧版直接传小数时返回 4992，传整数时返回 4864。新版两种输入均返回 4992。该结果验证了中点舍入的修正，不能据此推断新版已保留全部小数。A23 的可用 RE 从 162 被限制为 156，与 P02 的 TBS 预算相同。对照 A24 扣除 24 RE 后可用 144，结果为 4608。

**量化影响分段。** A13 的商为 32.5，步长为 256。旧版落入 8192，使用 1 个码块。新版量化至 8448，跨过 8424 阈值后分为 2 个码块，字节对齐后 TBS 为 8456。相差 264 bit，其中 256 bit 来自量化，另 8 bit 来自对齐。

**结论。** 旧版的五条不符记录可由同一舍入问题及其上下游影响解释。新版的 34 条回放全部通过。日常回归保留相邻值、奇偶中点和配置层入口，并单独断言历史环境确实复现指定签名。

核查依据为 [2.1.0 实际调用](../evidence/trace-old.json)、[2.2.1 实际调用](../evidence/trace-new.json)、[完整版本结果](../evidence/) 及[原始模型假设](../data/triage.json)。
