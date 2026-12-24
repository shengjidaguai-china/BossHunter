# BossHunter 维护贡献榜

> 截至 **2026-12-24 19:25:21（北京时间）**，按各自正式任期累计。项目负责人和机器人不参评。

按 [v2.1 标准](CONTRIBUTION_CRITERIA.md) 逐项计算 `2E + 2I + V + P`。同一问题跨 Issue 和 PR 合并，后续验证只补分档差额。本人实现、自测和自审不计维护分。已采用实现另见 [项目贡献榜](CONTRIBUTORS.md)。

<a id="现任维护者贡献详情"></a>

## 现任维护者贡献榜

**207 项个人维护记录，共 2328 分**。各人独立处理同一事项时，覆盖范围会有交集。

| 排名 | 维护者 | 贡献分 | 榜内占比 |
|:---:|---|---:|---:|
| 🥇 | [@yuppiez99999](https://github.com/yuppiez99999) | 1204 | 51.7% |
| 🥈 | [@bianshilong0604](https://github.com/bianshilong0604) | 608 | 26.1% |
| 🥉 | [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 516 | 22.2% |

[维护者任期](MAINTAINERS.md) · [历史维护记录](#历史维护记录)

## 本轮变化

按现任三人比较，[上期](CONTRIBUTION_AUDIT_2026-12-04.md)至本期从 2052 分升至 2328 分，增加 **276 分**。新增 19 项，23 项旧记录有后续证据，其中 13 项提高分档。三人排名不变。

| 人员 | 上期分数 | 本期分数 | 增减 | 名次变化 | 上期 → 本期占比 | 变化（百分点） |
|---|---:|---:|---:|---|---:|---:|
| [@yuppiez99999](https://github.com/yuppiez99999) | 1123 | 1204 | +81 | 1 → 1 | 54.7% → 51.7% | -3.0 |
| [@bianshilong0604](https://github.com/bianshilong0604) | 574 | 608 | +34 | 2 → 2 | 28.0% → 26.1% | -1.9 |
| [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 355 | 516 | +161 | 3 → 3 | 17.3% → 22.2% | +4.9 |

## 本期工作量

| 维护者 | 新增事项 | 旧项升档 | 复核后维持 | 新增事项分 | 旧项补分 | 逐项证据 |
|---|---:|---:|---:|---:|---:|---|
| [@yuppiez99999](https://github.com/yuppiez99999) | 5 | 6 | 10 | 73 | 8 | [原始记录](CONTRIBUTION_AUDIT_2026-12-24.md#maintenance-yuppiez99999) |
| [@bianshilong0604](https://github.com/bianshilong0604) | 4 | 2 | 0 | 30 | 4 | [原始记录](CONTRIBUTION_AUDIT_2026-12-24.md#maintenance-bianshilong0604) |
| [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 10 | 5 | 0 | 145 | 16 | [原始记录](CONTRIBUTION_AUDIT_2026-12-24.md#maintenance-fengziliang43-cmyk) |

## 工作量和深度

| 维护者 | 个人事项 | PR 覆盖 | Issue 覆盖 | 活跃日期数 | 有效工作 2E | 已证实影响 2I | 验证 V | 推进 P | 每事项平均分 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| [@yuppiez99999](https://github.com/yuppiez99999) | 123 | 101 | 47 | 65 | 542 | 402 | 146 | 114 | 9.79 |
| [@bianshilong0604](https://github.com/bianshilong0604) | 48 | 47 | 1 | 25 | 278 | 200 | 97 | 33 | 12.67 |
| [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 36 | 36 | 0 | 9 | 228 | 162 | 88 | 38 | 14.33 |

事项与覆盖量表示处理范围，E/V 和逐项证据表示复杂度与深度。平均分受接手任务类型影响，不能单独当作能力排名。**真实工时未知**，不能把 PR 数、评审条数或活跃日期换算成小时。

一个事项只进入一个 V 档。P2 可与 V 档重叠，不能再相加成工作量。

| 维护者 | V0 分析/分诊 | V1 静态/引用 | V2 本人定向运行 | V3 复现复查/对照/多层 | P2 修订复核 |
|---|---:|---:|---:|---:|---:|
| [@yuppiez99999](https://github.com/yuppiez99999) | 8 | 92 | 15 | 8 | 16 |
| [@bianshilong0604](https://github.com/bianshilong0604) | 0 | 13 | 21 | 14 | 11 |
| [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 0 | 6 | 8 | 22 | 8 |

## 代表性证据与去重

- [#282](https://github.com/shengjidaguai-china/BossHunter/pull/282) 中，@fengziliang43-cmyk 先复现启动器误用其他工作区，再用两个目录复查修订，原项 14 → 19 分。[#334](https://github.com/shengjidaguai-china/BossHunter/pull/334) 的学历与地址复查使原项 14 → 17 分。前者已合入，后者仍在审。
- [#319](https://github.com/shengjidaguai-china/BossHunter/pull/319) 中，@bianshilong0604 跟进授权环境隔离直至复核，15 → 18 分。@fengziliang43-cmyk 整合配置页冲突并验证，12 → 16 分。@yuppiez99999 核对修订并合并，14 → 15 分。实现归原作者。
- [#333](https://github.com/shengjidaguai-china/BossHunter/pull/333) 中，批量预览与水印漏筛的运行记录分段取证。候选补丁和自测不计入。[#342](https://github.com/shengjidaguai-china/BossHunter/pull/342) 的两位复核者分别给出了主线或撤销修复时的失败及修订后的运行证据。
- [#299](https://github.com/shengjidaguai-china/BossHunter/pull/299) 与 [#294](https://github.com/shengjidaguai-china/BossHunter/pull/294) 合并为同一 macOS 启动器事项。@fengziliang43-cmyk 在 Bash 3.2 上检查空前缀和空格路径，11 → 14 分。@yuppiez99999 的静态复核维持 10 分。
- [#296](https://github.com/shengjidaguai-china/BossHunter/pull/296) 中，@fengziliang43-cmyk 用临时数据库和页面替身复现“实际提交 0 次却增加 1 条成功记录”，计 15 分。本人候选补丁和自测排除，未计修复闭环。
- [#336](https://github.com/shengjidaguai-china/BossHunter/pull/336) 和 [#343](https://github.com/shengjidaguai-china/BossHunter/pull/343) 的最终合并人与技术审核者不同。同步分支和点击合并未提供额外的冲突分析或验证证据，不单列分数。

## 工作记录

记录条数只用于核对证据覆盖，不直接加分；包含同事项后续跟进，不等于独立事项数。PR 评论沿用历史账本的 Issue API 记录分类，因而“评论记录”包含 PR 会话评论。

| 维护者 | 带正文 Review | 同 PR/状态/正文去重后 | 评论记录 | 覆盖 PR：已合并 / 未合 / 关闭未合 |
|---|---:|---:|---:|---|
| [@yuppiez99999](https://github.com/yuppiez99999) | 143 | 143 | 118 | 72 / 6 / 23 |
| [@bianshilong0604](https://github.com/bianshilong0604) | 57 | 57 | 2 | 37 / 4 / 6 |
| [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 42 | 42 | 3 | 24 / 5 / 7 |

## 精度与复算

本轮核对 45 条有更新的 PR 和 Issue，逐字比对其中 89 条已入账的旧证据，未发现正文变更。历史撤分与去重修正保留。未公开、删除或缺少可分离证据的事项仍可能漏计。

四项权重各上下浮动 20% 的 16 种组合中，维护榜名次均未变化。

[评分标准](CONTRIBUTION_CRITERIA.md) · [逐项证据](CONTRIBUTION_AUDIT_2026-12-24.md) · [评分账本](contributions/2026-12-24.json) · [计算结果](contributions/2026-12-24-results.json)

运行 `python3 contributions/recalculate.py --check` 可离线核对本期结果。使用 `python3 contributions/recalculate.py --ledger contributions/2026-12-04.json --check` 可复算上期。

## 历史维护记录

| 历任维护者 | 任期 | 任内维护分 | 记录 |
|---|---|---:|---|
| [@yukinoshi](https://github.com/yukinoshi) | 2026-08-29 至 2026-12-24 | 337 | [32 项原始记录](CONTRIBUTION_AUDIT_2026-12-24.md#maintenance-yukinoshi) |
