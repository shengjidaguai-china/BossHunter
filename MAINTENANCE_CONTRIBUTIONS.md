# BossHunter 正式维护者贡献榜

> 快照：**2026-12-04 21:51:52（Asia/Shanghai）**。按正式维护者各自任期累计，项目负责人不参评。

维护贡献包括独立审核、问题定位、复现、验证、具体分诊和协调。实现另见 [项目贡献榜](CONTRIBUTORS.md)。同一个人可同时上榜；本人实现、自测、自审不重复获得维护分。

沿用 [v2.1 标准](CONTRIBUTION_CRITERIA.md)：`2E + 2I + V + P`，有效维护工作 E、已证实影响 I、验证证据 V、推进闭环 P 逐项相加，**个人不封顶**。同一问题跨 Issue / PR 合并；多轮复查提升证据等级，重复批准不加分。

## 累计维护贡献

共 **220 个个人维护事项、2389 分**。同一事项可以有不同维护者各自的独立工作，因此 PR 覆盖有交集。占比是本榜分数占比，不是工时或全部维护价值占比。

| 排名 | 维护者 | 贡献分 | 榜内占比 |
|:---:|---|---:|---:|
| 🥇 | [@yuppiez99999](https://github.com/yuppiez99999) | 1123 | 47.0% |
| 🥈 | [@bianshilong0604](https://github.com/bianshilong0604) | 574 | 24.0% |
| 🥉 | [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 355 | 14.9% |
| 4 | [@yukinoshi](https://github.com/yukinoshi) | 337 | 14.1% |

任期起点：@yukinoshi、@yuppiez99999 为 2026-08-29；@bianshilong0604、@fengziliang43-cmyk 为 2026-08-30，均从北京时间当日 00:00 起算。依据见 [MAINTAINERS.md](MAINTAINERS.md)。

## 本轮变化

| 维护者 | 上次维护分 | 本次维护分 | 增量 | 上次 → 本次名次 |
|---|---:|---:|---:|---|
| [@yuppiez99999](https://github.com/yuppiez99999) | 890 | 1123 | +233 | 1 → 1 |
| [@bianshilong0604](https://github.com/bianshilong0604) | 388 | 574 | +186 | 2 → 2 |
| [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 199 | 355 | +156 | 4 → 3 |
| [@yukinoshi](https://github.com/yukinoshi) | 337 | 337 | +0 | 3 → 4 |

新增 48 个个人维护事项；旧事项的新复现、修订复查和交接已并回原项，只增加维度差额。yuki 本期未检索到新增可计分记录，原 337 分保留；feng 新增独立复现和验证后升至第三。占比下降不代表旧工作被扣分。

## 工作量和深度

| 维护者 | 个人事项 | PR 覆盖 | Issue 覆盖 | 活跃日期数 | 有效工作 2E | 已证实影响 2I | 验证 V | 推进 P | 每事项平均分 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| [@yuppiez99999](https://github.com/yuppiez99999) | 118 | 96 | 46 | 59 | 508 | 378 | 135 | 102 | 9.52 |
| [@bianshilong0604](https://github.com/bianshilong0604) | 44 | 43 | 1 | 22 | 262 | 188 | 93 | 31 | 13.05 |
| [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 26 | 26 | 0 | 8 | 162 | 110 | 61 | 22 | 13.65 |
| [@yukinoshi](https://github.com/yukinoshi) | 32 | 32 | 2 | 11 | 162 | 100 | 56 | 19 | 10.53 |

事项与覆盖量表示处理范围，E/V 和逐项证据表示复杂度与深度。平均分受接手任务类型影响，不能单独当作能力排名。**真实工时未知**，不能把 PR 数、评审条数或活跃日期换算成小时。

一个事项只进入一个 V 档；P2 可与 V 档重叠，不能再相加成工作量。

| 维护者 | V0 分析/分诊 | V1 静态/引用 | V2 本人定向运行 | V3 复现复查/对照/多层 | P2 修订复核 |
|---|---:|---:|---:|---:|---:|
| [@yuppiez99999](https://github.com/yuppiez99999) | 8 | 92 | 11 | 7 | 13 |
| [@bianshilong0604](https://github.com/bianshilong0604) | 0 | 9 | 21 | 14 | 9 |
| [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 0 | 5 | 7 | 14 | 3 |
| [@yukinoshi](https://github.com/yukinoshi) | 0 | 19 | 2 | 11 | 2 |

## 代表性证据与去重

- [#315](https://github.com/shengjidaguai-china/BossHunter/pull/315)：三位维护者分别有本人反例或运行与修订复核，均为 **E4/I4/V3/P2 = 21 分**。这里同分有同等级证据支持；不表示三人实际耗时相同。各人的多轮工作并入同一事项，不按留言数量倍增。
- [#266](https://github.com/shengjidaguai-china/BossHunter/pull/266)：feng 从非月薪等价写法的三个实际反例到修订复查，**19 分**；0604 的定向运行为 **10 分**。yuppie 是实现作者，只记项目榜，不再记维护分。
- [#305](https://github.com/shengjidaguai-china/BossHunter/pull/305)：0604 实际复现迟到响应覆盖并复查修订，**17 分**；yuppie 原有静态检查与交接 **10 分**，复述发现和重新批准不增加分数。
- [#319](https://github.com/shengjidaguai-china/BossHunter/pull/319)：0604 指出 ambient Key/Base URL 会改变认证和目的地，**15 分**；yuppie/feng 的已证实其他检查保留，但漏检部分不获发现或闭环分。尚未完成修订，不因为“批准”就记已安全闭环。
- [#324](https://github.com/shengjidaguai-china/BossHunter/pull/324)：0604 的 Windows 编码失败/修订后通过为 **15 分**；yuppie 已提交并采用测试补丁，该 PR 的本人维护分保守排除，补丁只进项目榜。
- [#318](https://github.com/shengjidaguai-china/BossHunter/pull/318) / [#331](https://github.com/shengjidaguai-china/BossHunter/pull/331)：yuppie 对配置原子替换的同目标复核合并；#331 其余筛选/统计核对使用不重叠的原文摘录，避免换 PR 再算相同动作。

## 工作记录

记录条数只用于核对证据覆盖，不直接加分；包含同事项后续跟进，不等于独立事项数。PR 评论沿用历史账本的 Issue API 记录分类，因而“评论记录”包含 PR 会话评论。

| 维护者 | 带正文 Review | 同 PR/状态/正文去重后 | 评论记录 | 覆盖 PR：已合并 / 未合 / 关闭未合 |
|---|---:|---:|---:|---|
| [@yuppiez99999](https://github.com/yuppiez99999) | 117 | 117 | 89 | 60 / 21 / 15 |
| [@bianshilong0604](https://github.com/bianshilong0604) | 50 | 50 | 2 | 32 / 10 / 1 |
| [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 30 | 30 | 0 | 16 / 6 / 4 |
| [@yukinoshi](https://github.com/yukinoshi) | 35 | 34 | 2 | 29 / 1 / 2 |

## 精度与复算

本轮补查上次快照后更新的 60 条 PR / Issue，并比对旧证据正文，未发现已保留旧正文被修改。旧版 #280 缺证分项撤回、#202 共用交接去重等修正全部保留，不恢复已撤分。历史记录见 [10 月 31 日审计](CONTRIBUTION_AUDIT_2026-10-31.md)。

共同实现仍需有可分离证据才能补维护分；本轮 #324 未作这种补分。未合 PR 的有效诊断可以计维护贡献，不能冒充主线已采用的项目成果。未命中、删除或私下工作可能漏计；本次未重跑历史产品测试，不估算实际工时。

四项权重分别上下浮动 20% 的 16 组组合中，维护排序均为 yuppie、0604、feng、yuki。权重稳定不能消除人工分档和证据缺失的不确定性。

[评分标准](CONTRIBUTION_CRITERIA.md) · [每事项评分与原文](CONTRIBUTION_AUDIT_2026-12-04.md) · [账本](contributions/2026-12-04.json) · [计算结果](contributions/2026-12-04-results.json)

运行 `python3 contributions/recalculate.py --check` 可离线复算当前榜单。
