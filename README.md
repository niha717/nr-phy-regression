# 5G NR 上行链路回归测试

[![NR regression](https://github.com/niha717/nr-phy-regression/actions/workflows/regression.yml/badge.svg)](https://github.com/niha717/nr-phy-regression/actions/workflows/regression.yml)

给定相同的上行调度参数，两个 Sionna 版本会为同一个传输块分配多少比特？本项目从 [NVlabs/sionna #1189](https://github.com/NVlabs/sionna/issues/1189) 出发，用独立计算、跨版本回放和真实 PUSCH 收发仿真回答这个问题。

**[查看缺陷复现记录](docs/issue-1189.md) · [下载单文件中文报告](https://raw.githubusercontent.com/niha717/nr-phy-regression/main/evidence/index.html) · [浏览原始测量数据](evidence/) · [查看持续集成](https://github.com/niha717/nr-phy-regression/actions)**

报告可下载后用浏览器离线打开，包含版本对照、失败筛选、AI 归因建议和误码曲线。也可在 GitHub 的 Actions 页面下载每次运行的 `nr-phy-evidence`。

## 一次实际运行

| 验证内容 | 观测结果 | 记录 |
| --- | --- | --- |
| 相同的 34 个 TBS 输入 | Sionna 2.1.0 有 5 条不符，2.2.1 全部符合 | [旧版本](evidence/old.json) · [新版本](evidence/new.json) |
| 受限配置空间的独立扫描 | 100 种 PRB 数 × 29 档 MCS × 3 种 DM-RS 开销，8,700 组均与参考模型一致 | [逐条 CSV](evidence/grid/grid.csv) |
| 生成式 AI 辅助设计 | 10 条基线加 24 条候选，覆盖项目规则清单中的 4/14 → 14/14 项 | [候选](data/proposals.json) · [判定逻辑](nrqa/cases.py) |
| 物理层误码仿真 | CPU 与 RTX 4060 Laptop GPU 各 30 个点、7,680 个传输块，均通过端点检查。相对 CPU 基线未检出超出容差的 BLER 退化 | [CPU](evidence/cpu.json) · [CUDA](evidence/link/results.json) |
| 本地 pytest | 85 项测试通过，另有 146 个子测试。自写模块语句覆盖率 93.4%，分支覆盖率 85.1% | [覆盖率明细](evidence/coverage.json) |

配置扫描包含与 34 条回放用例重合的输入，两组数量不相加。5 条偏差共用舍入逻辑。场景覆盖率只针对项目定义的 14 项检查，不能外推至整个 3GPP 标准。仿真范围为单用户、单层、普通循环前缀、MCS 表 1、无变换预编码。未执行完整 MAC 调度、射频仪表或商用网络测试。

![三档 MCS 在 AWGN 信道下的 BER 和 BLER](evidence/link/curves.png)

图中使用 NVIDIA Sionna 的 PUSCH 发射机和接收机，按传输比特和错误块原始计数计算 BER、BLER。每个点 256 个传输块，阴影为逐点 Wilson 区间。详见[仿真参数、判定阈值及重复实验](docs/link.md)。

## 复现

推荐使用 Docker，镜像构建阶段下载依赖，测试阶段可离线运行。

```bash
git clone https://github.com/niha717/nr-phy-regression.git
cd nr-phy-regression
mkdir -p reports
docker build -t nr-phy .
docker run --rm --network none -v "$PWD/reports:/lab/reports" nr-phy
```

也可以使用 Python 3.12 和 Bash。在 Linux 上运行以下命令，首次执行需要联网安装历史版本。Windows 用户可在 PowerShell 激活虚拟环境后使用下文的单步命令。

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cpu
python -m pip install -r requirements.txt
bash scripts/verify.sh
```

脚本使用 Python 独立进程加载 `.legacy` 内的历史包，两个版本共享同一套锁定的直接依赖。历史回放要求 2.1.0 的 U05 与 P02 精确复现已知差异。新版有任何 TBS 偏差，或实际版本不符，均使对应步骤失败。`reports/` 保存本轮结果，`evidence/` 是随代码发布的实测快照。

### Windows 快速复现

在仓库根目录打开 PowerShell。以下命令使用虚拟环境内的解释器，无须更改脚本执行策略。已安装依赖时从设置 `$python` 开始，跳过安装步骤即可。

```powershell
py -3.12 -m venv .venv
$python = (Resolve-Path .venv/Scripts/python.exe).Path
& $python -m pip install torch==2.11.0 --index-url https://download.pytorch.org/whl/cpu
& $python -m pip install -r requirements.txt
& $python -m pip install --no-deps --target .legacy sionna-no-rt==2.1.0
& $python -m pytest -q
& $python -m nrqa.audit --output reports/new.json
$previous = $env:PYTHONPATH
try {
    $env:PYTHONPATH = (Resolve-Path .legacy).Path
    & $python -m nrqa.audit --legacy --output reports/old.json
} finally { $env:PYTHONPATH = $previous }
& $python -m nrqa.sweep
& $python -m nrqa.link --device cpu --baseline evidence/cpu.json
& $python -m nrqa.report --grid reports/grid/summary.json --triage data/triage.json
```

### 单步运行与 CUDA

```bash
python -m pytest --cov=nrqa --cov-branch --junitxml=reports/junit.xml
python -m nrqa.audit --output reports/new.json
python -m nrqa.sweep
python -m nrqa.link --device cpu --seed 380215 --output reports/cpu
python -m nrqa.link --device cuda --baseline reports/cpu/results.json --output reports/link
```

最后一步需安装与驱动匹配的 CUDA 版 PyTorch。本次使用 `torch==2.11.0+cu128`。无 GPU 时将最后一条命令中的 `cuda` 换成 `cpu`。两次运行的随机种子不同，记录的时间包含收发机初始化，不用于推断硬件加速比。

### AI 辅助流程

[10 条基线](data/baseline.json)源于事先制定的边界向量。开发时使用 Codex 对照基线与遗漏的风险点生成 [24 条候选](data/proposals.json)，并在回放后就失败日志给出 [5 条待验证的分析](data/triage.json)。候选经字段约束、去重、独立求值和仿真验证。这个对比说明补齐指定清单的效果，没有测量人力节省或随机生成的平均收益。

默认只回放保存的模型输出，无需密钥。两个命令均要求目标文件尚不存在。

```bash
python -m nrqa.assistant propose --output reports/candidates.json
python -m nrqa.assistant triage --old evidence/old.json --new evidence/new.json --output reports/hypotheses.json
```

可用 `--prompt-only` 导出提示词，或用 `--input` 导入另一份模型输出。若本机已启动兼容 Chat Completions 的服务，可显式传入地址与模型名，例如以下命令。按需通过 `NRQA_API_KEY` 环境变量提供密钥。只向可信地址发送实验输入，禁止在仓库中保存密钥。

```bash
python -m nrqa.assistant propose --endpoint http://localhost:8000/v1/chat/completions --model YOUR_MODEL --output reports/fresh.json
python -m nrqa.audit --proposals reports/fresh.json --output reports/fresh-audit.json
```

模型输出不能携带预期值，也不能改变测试结论。`nrqa.oracle` 使用有理数和整数运算独立计算结果。`nrqa.trace` 记录 PUSCH 接口实际传入的参数，验证假设。[版本对比说明](docs/issue-1189.md)列出了支持和限制每条推断的证据。

## 参考资料

- [3GPP TS 38.214 V18.2.0，§5.1.3.2](https://www.etsi.org/deliver/etsi_ts/138200_138299/138214/18.02.00_60/ts_138214v180200p.pdf#page=41) 定义 TBS 量化、查表和分段规则。[§6.1.4](https://www.etsi.org/deliver/etsi_ts/138200_138299/138214/18.02.00_60/ts_138214v180200p.pdf#page=211) 定义上行调制、码率和资源计算。
- [NVIDIA Sionna PUSCH 教程](https://nvlabs.github.io/sionna/phy/tutorials/notebooks/5G_NR_PUSCH.html) 说明上行配置与收发链路接口。
- 本项目属于个人测试实践，与 NVIDIA 无隶属关系。公开问题归原报告者，仓库提供独立回放和扩展验证。
