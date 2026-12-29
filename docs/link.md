# 5G NR 上行链路回归实验

在仓库根目录、已安装项目依赖的 Python 环境中运行。CPU 快速检查覆盖 3 档 MCS、每档 3 个噪声点、每点 16 个传输块。完整实验每档 10 个点、每点 256 个传输块，共 7,680 块。

```bash
python -m nrqa.link --quick --device cpu --output reports/smoke
python -m nrqa.link --device cpu --output reports/reference
python -m nrqa.link --device cpu --seed 380215 --baseline reports/reference/results.json --output reports/candidate
```

安装支持 CUDA 的 PyTorch 后，可把 `--device cpu` 改为 `--device cuda`。程序选择第一块 CUDA 设备，设备不可用时直接报错。固定软件版本、硬件、批大小和种子可以复现实验条件。Sionna 在不同设备上使用各自的随机流，CPU 与 GPU 的误块数可能不同。

## 实验设计

按 [NVIDIA Sionna PUSCH 教程](https://nvlabs.github.io/sionna/phy/tutorials/notebooks/5G_NR_PUSCH.html) 搭建单用户、单天线、单层、4 PRB 的频域链路。使用 MCS 表 1 中的 6、14、20，分别对应 QPSK、16-QAM、64-QAM。发射机生成随机信息比特，完成编码、调制和资源映射。AWGN 模型加入复高斯白噪声，默认 PUSCH 接收机利用 DMRS 估计信道并恢复信息比特。由 `ebnodb2no` 根据目标码率、每符号比特数和资源网格换算噪声方差，包括导频和循环前缀的影响。

每个点固定样本量，独立设置种子。将接收端硬判决与发射比特逐位比较，一个传输块中任意一位错误即记为一个错误块。BER 是错误信息比特数除以信息比特总数，BLER 是错误块数除以传输块总数。这里不涉及 HARQ 合并、移动衰落、基站调度或实测射频设备。

## 结果与判定

- `results.json` 记录软件版本、设备、MCS、TBS、噪声、种子、原始计数、BER、BLER、区间和判定。总耗时包含链路构造与执行，同步读取统计结果后计时结束，排除导入和绘图。该耗时不能直接视作基站吞吐量。
- `curves.png` 采用线性纵轴保留实测零值。阴影是每个点单独计算的 95% Wilson 误块率区间。零误块表示在这些样本中未观察到错误，16 块全对时上界仍约为 19.4%。
- 每档 MCS 都要满足三个工程检查。−4 dB 下 BLER 区间下限大于 50%，20 dB 下上限小于 25%，且首点 BER 大于末点 BER。这些人为设定的阈值用于发现信道被旁路、接收机失效等严重问题，不是 3GPP 合规阈值。相邻点允许抽样波动。
- `--baseline` 可检测中间点退化。只接受通过检查且使用相同物理参数与采样网格的参考报告。对每点的候选与基准 BLER 分别计算单侧 Clopper–Pearson 下界与上界。若有 K 个点，每个界使用 0.05/(2K) 的尾部概率，控制整轮多重比较误报风险。候选下界超过基准上界 2 个百分点以上时报告退化。小样本检验能力有限，通过只表示没有检出显著退化。
- 通过时命令返回 0，检查失败时返回 1 并保留结果和曲线。请将不同实验写入独立目录，保护参考数据。
