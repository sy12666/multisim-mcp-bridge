# Multisim MCP Bridge 中文说明

面向 Windows 上已有合法授权的 NI Multisim 14.3，将 Codex 等支持 MCP 的工具连接到本机电路仿真软件。项目不包含 Multisim 软件、厂商 DLL、授权文件或商业示例。

## 如何使用

- 电脑需要 Python 3.12+、已安装并激活的 Multisim 14.3 及其 32 位 COM 自动化接口。
- 下载源码后，在项目根目录运行离线测试：

  ```powershell
  python -B -X utf8 -m unittest -v test_protocol test_safety test_independent_regressions
  ```

- 先执行 `python -B -X utf8 multisim_mcp_server.py --doctor` 检查安装环境（不会启动 Multisim），`--print-config` 可输出本机配置片段（不会改配置）。
- 按 [英文 README](README.md#quick-start) 设置自己的 Codex MCP 配置。保持默认审批，不自动授权所有调用。配置路径要改为自己的路径，SPICE 临时目录使用个人可控、无空格且只含 ASCII 字符的目录。
- 首先列出工具，确认通过后再连接 Multisim。可以用自带的 `fixtures/voltage-divider.cir` 运行直流工作点和 `print $out`，理论值 2.5 V。

## 已验证功能

| 工具 | 用途 |
|---|---|
| multisim_connect | 连接本机 Multisim，读取版本。可能启动软件。 |
| multisim_export_circuit | 打开原理图的独立副本，导出图片、网表和元件/探针信息。 |
| multisim_run_ac_single_frequency | 对指定探针运行单频 AC 分析。 |
| multisim_run_spice_netlist | 运行受限、自包含的 SPICE 网表，支持 op、有界直流扫描与命名变量输出。 |

2026-12-27：47 项离线测试通过；官方 Python MCP SDK 1.26.0 成功协商 2025-11-25 协议；真实 Multisim 14.3 的连接、样例副本导出、1kHz AC 和自建 2.5V 分压器均通过。两个原始输入文件测试前后 SHA-256 相同。

**边界**：尚不支持自动摆放元件及拉线、任意 SPICE 命令、其他版本全面兼容或原生工程设计保证。这里只验证上述环境和样例。每次运行独立保存输入副本及结果，不自动上传。请勿公开私人原理图、网表或日志。

追加验证：在一个独立的自动化实例 A 中，把测试副本的 R1 从 1kΩ 改为 1123Ω 且不保存；另一实例 B 完成四项仿真操作后，A 仍然保持原电路和 1123Ω，原文件哈希不变。这证明了本机 Multisim 14.3 的独立自动化实例隔离，不代表任何版本或交互模式都安全。实际使用前先保存其他工作。

新增真实验证：自建分压器执行 `dc V1 0 5 1` 和 `print $out`，6 个输入点 0 至 5V 对应 0、0.5、1、1.5、2、2.5V。直流扫步方向、范围与点数受限，非法命令在进入仿真前拒绝。

结构化扫描表 `dcSweep` 会从完整日志提取、去重、验证所有请求点，缺点或冲突时明确报错；101点（0～5V、步长0.05V）真实仿真同样全部正确。

新版 AC 结果提供频率、实部、虚部、幅值、相位和相对单位值的 dB（探针值不是自动算出的增益）。可选 `MULTISIM_MCP_INPUT_ROOT` 仅授权指定目录内电路，拒绝解析到外部的路径与扩展名变换。实测 SDK 对根目录外输入拒绝且没有生成运行目录；允许范围内的合成电路正常得到2.5V。

提供可复现的隔离测试 `verify_isolation.ps1`，必须确认使用一次性测试副本，详见 [验证说明](docs/verification.md)。

[101点真实仿真曲线与数据](docs/evidence/divider-dc-sweep.json) · [快速开始](docs/quickstart.md)。新增独立问题复现：极小步长引起坐标折叠、超时异常里的编码参数、临时目录解析不一致及复制期间修改输入，均加入回归测试。
