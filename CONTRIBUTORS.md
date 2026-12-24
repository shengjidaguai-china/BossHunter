# BossHunter 项目贡献榜

项目榜只统计主线已采用的功能、修复、测试和文档实现。独立审核、排查和验证进入 [维护贡献榜](MAINTENANCE_CONTRIBUTIONS.md)。同一个人可同时上榜，同一人的同一项工作只进入一个榜。

> 快照：**2026-12-04 21:51:52（Asia/Shanghai）**；主线 [`f6ea3d2`](https://github.com/shengjidaguai-china/BossHunter/commit/f6ea3d248f24898a3c18d3159f030d9796fa4a06)。项目负责人和机器人不参评。

沿用 [逐项累计 v2.1](CONTRIBUTION_CRITERIA.md)：每项按有效实现 E、使用价值 U、可靠性 R、可维护交付 Q 评分，`2E + 3U + 2R + Q`；**个人总分不封顶**。相同目标跨 PR 合并，只计新采用范围。全部分档及理由见 [逐项复核明细](CONTRIBUTION_AUDIT_2026-12-04.md)。

## 近 30 天贡献榜

窗口：**2026-11-05 00:00 至 2026-12-04 21:51:52（Asia/Shanghai）**，按更新日向前 30 个自然日计算。按实际采用日期计入，继承旧成果不重新获得全额分。本期 **9 位，合计 314 分**；同分并列，后续名次顺延。

| 排名 | 贡献者 | 贡献分 | 榜内占比 | 主要贡献 | 证据 |
|:---:|---|---:|---:|---|---|
| 🥇 | [@QC514227](https://github.com/QC514227) | 67 | 21.3% | HR 活跃度在采集与评分共用过滤；BOSS 全国城市编码及缓存刷新保留；今日投递按发送事件自然日计数；配置原子替换短暂占用时有界重试 | [#331](https://github.com/shengjidaguai-china/BossHunter/pull/331) |
| 🥈 | [@AvaliableEndless](https://github.com/AvaliableEndless) | 51 | 16.3% | 有期限持续采集与恢复工作台；BOSS 低产城市切换与剩余关键词跳过 | [#298](https://github.com/shengjidaguai-china/BossHunter/pull/298) |
| 🥉 | [@wanliii428-ui](https://github.com/wanliii428-ui) | 45 | 14.3% | 独立评分停止恢复与岗位引用锁一致性；招呼语保留用户明确提供的可信网址 | [#324](https://github.com/shengjidaguai-china/BossHunter/pull/324) |
| 4 | [@yuppiez99999](https://github.com/yuppiez99999) | 39 | 12.4% | 非月薪报价按未知薪资处理；BOSS 空壳页与真实空结果诊断；评分生命周期测试夹具明确 UTF-8 | [#266](https://github.com/shengjidaguai-china/BossHunter/pull/266) · [#281](https://github.com/shengjidaguai-china/BossHunter/pull/281) · [#324](https://github.com/shengjidaguai-china/BossHunter/pull/324) |
| 5 | [@Alessmorelab](https://github.com/Alessmorelab) | 37 | 11.8% | 搜索与筛选导出按字面匹配关键词；七日趋势的日期窗口与跨年排序 | [#322](https://github.com/shengjidaguai-china/BossHunter/pull/322) · [#327](https://github.com/shengjidaguai-china/BossHunter/pull/327) |
| 6 | [@modifiMou](https://github.com/modifiMou) | 28 | 8.9% | 实习卡片证据持久化与跨入口保护 | [#315](https://github.com/shengjidaguai-china/BossHunter/pull/315) |
| 7 | [@tlbk1](https://github.com/tlbk1) | 21 | 6.7% | 历史岗位迁移回填一次性标记 | [#309](https://github.com/shengjidaguai-china/BossHunter/pull/309) |
| 8 | [@ok-dqt](https://github.com/ok-dqt) | 14 | 4.5% | 侧栏折叠与本地偏好记忆 | [#330](https://github.com/shengjidaguai-china/BossHunter/pull/330) |
| 9 | [@CHNERUI](https://github.com/CHNERUI) | 12 | 3.8% | macOS 跳过 Chrome 启动时免安装检查 | [#294](https://github.com/shengjidaguai-china/BossHunter/pull/294) |

## 贡献总榜

累计保留 **59 位**贡献者署名：**58 位已评分，共 2828 分**；另 1 位联合方案贡献暂缓量化。榜内占比只表示本次模型和已核实范围内的分数占比，不能解释为实际工时或项目全部价值占比。两榜分母独立，不能相加。

| 排名 | 贡献者 | 贡献分 | 榜内占比 | 主要贡献 | 证据 |
|:---:|---|---:|---:|---|---|
| 🥇 | [@yuppiez99999](https://github.com/yuppiez99999) | 377 | 13.3% | 智联可选 API-fetch 框架；前端产物按需构建与打包交付；智联配置、时间窗及硬过滤接入；三平台城市快照与加载回退等 | [#81](https://github.com/shengjidaguai-china/BossHunter/pull/81) · [#95](https://github.com/shengjidaguai-china/BossHunter/pull/95) · [#97](https://github.com/shengjidaguai-china/BossHunter/pull/97) · [#98](https://github.com/shengjidaguai-china/BossHunter/pull/98) · [全部来源](CONTRIBUTION_AUDIT_2026-12-04.md#project-yuppiez99999) |
| 🥈 | [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 189 | 6.7% | 真实对话轮次同步与安全操作；Agent API 本机访问及确认/任务保护；外包精确匹配、一致性重算及回归；智联普通登录提示与真实登录墙区分等 | [#119](https://github.com/shengjidaguai-china/BossHunter/pull/119) · [#124](https://github.com/shengjidaguai-china/BossHunter/pull/124) · [#134](https://github.com/shengjidaguai-china/BossHunter/pull/134) · [#145](https://github.com/shengjidaguai-china/BossHunter/pull/145) · [全部来源](CONTRIBUTION_AUDIT_2026-12-04.md#project-fengziliang43-cmyk) |
| 🥉 | [@yukinoshi](https://github.com/yukinoshi) | 159 | 5.6% | AI 错误分类传播与空响应重试；暂停评分自愈与失败落库；配置凭据优先级一致；Windows 保留端口自动回退等 | [#25](https://github.com/shengjidaguai-china/BossHunter/pull/25) · [#28](https://github.com/shengjidaguai-china/BossHunter/pull/28) · [#48](https://github.com/shengjidaguai-china/BossHunter/pull/48) · [#62](https://github.com/shengjidaguai-china/BossHunter/pull/62) · [全部来源](CONTRIBUTION_AUDIT_2026-12-04.md#project-yukinoshi) |
| 4 | [@shuaigechz-cloud](https://github.com/shuaigechz-cloud) | 148 | 5.2% | 可编辑、预览并人工确认的定制简历；原文和优化预览、显式选择；对应会话的发送送达验证；HR、自身与系统消息方向等 | [#49](https://github.com/shengjidaguai-china/BossHunter/pull/49) · [#50](https://github.com/shengjidaguai-china/BossHunter/pull/50) · [#51](https://github.com/shengjidaguai-china/BossHunter/pull/51) · [#62](https://github.com/shengjidaguai-china/BossHunter/pull/62) · [全部来源](CONTRIBUTION_AUDIT_2026-12-04.md#project-shuaigechz-cloud) |
| 5 | [@D1822787566](https://github.com/D1822787566) | 115 | 4.1% | 采集统计及有界错误明细持久化；手动岗位状态和历史入口；岗位池多选筛选与导出一致性；首次使用跨页交互引导等 | [#259](https://github.com/shengjidaguai-china/BossHunter/pull/259) · [#261](https://github.com/shengjidaguai-china/BossHunter/pull/261) · [#272](https://github.com/shengjidaguai-china/BossHunter/pull/272) · [#273](https://github.com/shengjidaguai-china/BossHunter/pull/273) · [全部来源](CONTRIBUTION_AUDIT_2026-12-04.md#project-d1822787566) |
| 6 | [@zhenian-666](https://github.com/zhenian-666) | 109 | 3.9% | 统一采集架构与智联只读采集；独立 AI 评分与恢复流程；岗位回收站和恢复边界；多范围 CSV/XLSX 导出与城市目录 | [#40](https://github.com/shengjidaguai-china/BossHunter/pull/40) · [#41](https://github.com/shengjidaguai-china/BossHunter/pull/41) · [#42](https://github.com/shengjidaguai-china/BossHunter/pull/42) · [#43](https://github.com/shengjidaguai-china/BossHunter/pull/43) · [全部来源](CONTRIBUTION_AUDIT_2026-12-04.md#project-zhenian-666) |
| 7 | [@yuj-029](https://github.com/yuj-029) | 76 | 2.7% | 51job 只读采集核心与页面研究；51job API 采样、分页及断点核心；51job 共享薪资预筛及标题空白兼容 | [#62](https://github.com/shengjidaguai-china/BossHunter/pull/62) · [#81](https://github.com/shengjidaguai-china/BossHunter/pull/81) · [#142](https://github.com/shengjidaguai-china/BossHunter/pull/142) · [#270](https://github.com/shengjidaguai-china/BossHunter/pull/270) |
| 8 | [@GioiaZheng](https://github.com/GioiaZheng) | 71 | 2.5% | 凭据脱敏、统一安全读取；限定可发送的 ready 岗位；PDF 依赖可选降级；人工确认与招呼语使用说明等 | [#6](https://github.com/shengjidaguai-china/BossHunter/pull/6) · [#7](https://github.com/shengjidaguai-china/BossHunter/pull/7) · [#8](https://github.com/shengjidaguai-china/BossHunter/pull/8) · [#9](https://github.com/shengjidaguai-china/BossHunter/pull/9) · [全部来源](CONTRIBUTION_AUDIT_2026-12-04.md#project-gioiazheng) |
| 9 | [@QC514227](https://github.com/QC514227) | 67 | 2.4% | HR 活跃度在采集与评分共用过滤；BOSS 全国城市编码及缓存刷新保留；今日投递按发送事件自然日计数；配置原子替换短暂占用时有界重试 | [#331](https://github.com/shengjidaguai-china/BossHunter/pull/331) |
| 10 | [@Lvan826199](https://github.com/Lvan826199) | 60 | 2.1% | 岗位自动刷新及迟到响应隔离；reasoning effort 参数拒绝的限定兼容恢复；独立评分进度持续展示 | [#303](https://github.com/shengjidaguai-china/BossHunter/pull/303) · [#305](https://github.com/shengjidaguai-china/BossHunter/pull/305) |
| 11 | [@modifiMou](https://github.com/modifiMou) | 56 | 2.0% | 招呼语后台生成、编辑和重生成；实习卡片证据持久化与跨入口保护 | [#90](https://github.com/shengjidaguai-china/BossHunter/pull/90) · [#211](https://github.com/shengjidaguai-china/BossHunter/pull/211) · [#315](https://github.com/shengjidaguai-china/BossHunter/pull/315) |
| 12 | [@pikachuprogrammer01](https://github.com/pikachuprogrammer01) | 53 | 1.9% | 简历拖放、原件保留与双预览；macOS 启动器及安装指南 | [#176](https://github.com/shengjidaguai-china/BossHunter/pull/176) · [#238](https://github.com/shengjidaguai-china/BossHunter/pull/238) |
| 12 | [@zepengfan145-netizen](https://github.com/zepengfan145-netizen) | 53 | 1.9% | 拒绝招呼语编造的未提供网址；招呼语队列进度与真实任务状态；失败招呼语复用直接发送通道 | [#86](https://github.com/shengjidaguai-china/BossHunter/pull/86) · [#88](https://github.com/shengjidaguai-china/BossHunter/pull/88) · [#145](https://github.com/shengjidaguai-china/BossHunter/pull/145) |
| 14 | [@AvaliableEndless](https://github.com/AvaliableEndless) | 51 | 1.8% | 有期限持续采集与恢复工作台；BOSS 低产城市切换与剩余关键词跳过 | [#298](https://github.com/shengjidaguai-china/BossHunter/pull/298) |
| 14 | [@haohao-fly](https://github.com/haohao-fly) | 51 | 1.8% | 岗位查询、筛选、分页与运行统计；投递队列与任务冲突保护 | [#38](https://github.com/shengjidaguai-china/BossHunter/pull/38) · [#39](https://github.com/shengjidaguai-china/BossHunter/pull/39) |
| 16 | [@hdfhssg](https://github.com/hdfhssg) | 49 | 1.7% | 学历与招聘类型配置、筛选和评分上下文；岗位池排序分页、队列与额度提示 | [#54](https://github.com/shengjidaguai-china/BossHunter/pull/54) · [#55](https://github.com/shengjidaguai-china/BossHunter/pull/55) · [#62](https://github.com/shengjidaguai-china/BossHunter/pull/62) · [#64](https://github.com/shengjidaguai-china/BossHunter/pull/64) · [全部来源](CONTRIBUTION_AUDIT_2026-12-04.md#project-hdfhssg) |
| 17 | [@Hr18798895295](https://github.com/Hr18798895295) | 48 | 1.7% | 发送时间窗口严格校验与最终边界检查；Windows 新手安装引导 | [#280](https://github.com/shengjidaguai-china/BossHunter/pull/280) |
| 17 | [@Rainmemery](https://github.com/Rainmemery) | 48 | 1.7% | 按实际字体轮廓重建薪资映射；评分弹窗与启动回调错误传播增量；测试恢复 Python 3.10 兼容 | [#220](https://github.com/shengjidaguai-china/BossHunter/pull/220) · [#225](https://github.com/shengjidaguai-china/BossHunter/pull/225) · [#226](https://github.com/shengjidaguai-china/BossHunter/pull/226) |
| 19 | [@meixiaoxie](https://github.com/meixiaoxie) | 46 | 1.6% | 结构化评分及可靠请求处理；配置原子保存及下载脱敏 | [#37](https://github.com/shengjidaguai-china/BossHunter/pull/37) · [#39](https://github.com/shengjidaguai-china/BossHunter/pull/39) |
| 20 | [@EricKingWhy](https://github.com/EricKingWhy) | 45 | 1.6% | 城市多选及中文查询参数解码；Windows 启动器复用仓库虚拟环境 | [#263](https://github.com/shengjidaguai-china/BossHunter/pull/263) · [#269](https://github.com/shengjidaguai-china/BossHunter/pull/269) |
| 20 | [@wanliii428-ui](https://github.com/wanliii428-ui) | 45 | 1.6% | 独立评分停止恢复与岗位引用锁一致性；招呼语保留用户明确提供的可信网址 | [#324](https://github.com/shengjidaguai-china/BossHunter/pull/324) |
| 22 | [@CHNERUI](https://github.com/CHNERUI) | 42 | 1.5% | HR 名称和中文活跃标签解析；macOS 跳过 Chrome 启动时免安装检查；浏览器测试隔离真实标签页 | [#292](https://github.com/shengjidaguai-china/BossHunter/pull/292) · [#294](https://github.com/shengjidaguai-china/BossHunter/pull/294) · [#295](https://github.com/shengjidaguai-china/BossHunter/pull/295) |
| 23 | [@Nourishman](https://github.com/Nourishman) | 40 | 1.4% | 岗位恢复和确认交接竞态；文字层 PDF 与模型 ID 规范化 | [#29](https://github.com/shengjidaguai-china/BossHunter/pull/29) · [#44](https://github.com/shengjidaguai-china/BossHunter/pull/44) |
| 23 | [@Spades6](https://github.com/Spades6) | 40 | 1.4% | 猎聘面板配置、筛选和导出入口；简历相对路径按配置目录解析 | [#139](https://github.com/shengjidaguai-china/BossHunter/pull/139) · [#215](https://github.com/shengjidaguai-china/BossHunter/pull/215) |
| 25 | [@Alessmorelab](https://github.com/Alessmorelab) | 37 | 1.3% | 搜索与筛选导出按字面匹配关键词；七日趋势的日期窗口与跨年排序 | [#322](https://github.com/shengjidaguai-china/BossHunter/pull/322) · [#327](https://github.com/shengjidaguai-china/BossHunter/pull/327) |
| 26 | [@Hebuyu688](https://github.com/Hebuyu688) | 35 | 1.2% | 薪资区间与招呼语事实边界；AI 请求诊断与模型别名兼容 | [#172](https://github.com/shengjidaguai-china/BossHunter/pull/172) |
| 26 | [@Pototoooo](https://github.com/Pototoooo) | 35 | 1.2% | 仅实习模式及配置/详情/发送保护 | [#256](https://github.com/shengjidaguai-china/BossHunter/pull/256) |
| 28 | [@kai04072911-sudo](https://github.com/kai04072911-sudo) | 32 | 1.1% | 本机 Agent 受控工作流 API | [#218](https://github.com/shengjidaguai-china/BossHunter/pull/218) |
| 28 | [@zeroTwo0617](https://github.com/zeroTwo0617) | 32 | 1.1% | 简历生成失败重试、放弃与历史处理；岗位池打开 BOSS 原职位入口 | [#92](https://github.com/shengjidaguai-china/BossHunter/pull/92) · [#112](https://github.com/shengjidaguai-china/BossHunter/pull/112) · [#123](https://github.com/shengjidaguai-china/BossHunter/pull/123) |
| 28 | [@zh-hanlabs](https://github.com/zh-hanlabs) | 32 | 1.1% | 智联和猎聘共享薪资预筛；开发安装指引与平台说明校正 | [#250](https://github.com/shengjidaguai-china/BossHunter/pull/250) · [#251](https://github.com/shengjidaguai-china/BossHunter/pull/251) · [#252](https://github.com/shengjidaguai-china/BossHunter/pull/252) |
| 31 | [@atticus-zhou](https://github.com/atticus-zhou) | 30 | 1.1% | 评分、招呼语及发送可靠性的代码实现 | [#27](https://github.com/shengjidaguai-china/BossHunter/pull/27) · [#28](https://github.com/shengjidaguai-china/BossHunter/pull/28) |
| 32 | [@gaogao34](https://github.com/gaogao34) | 29 | 1.0% | BOSS 搜索筛选与配置传递；保留人工或已有招呼语 | [#104](https://github.com/shengjidaguai-china/BossHunter/pull/104) · [#125](https://github.com/shengjidaguai-china/BossHunter/pull/125) |
| 33 | [@1028huli](https://github.com/1028huli) | 28 | 1.0% | AI 模型列表草稿查询与选择 | [#212](https://github.com/shengjidaguai-china/BossHunter/pull/212) |
| 33 | [@likris588-ux](https://github.com/likris588-ux) | 28 | 1.0% | 猎聘只读采集器原始实现 | [#89](https://github.com/shengjidaguai-china/BossHunter/pull/89) · [#121](https://github.com/shengjidaguai-china/BossHunter/pull/121) · [#127](https://github.com/shengjidaguai-china/BossHunter/pull/127) |
| 35 | [@bianshilong0604](https://github.com/bianshilong0604) | 26 | 0.9% | 持久化评分解释及只读 API | [#77](https://github.com/shengjidaguai-china/BossHunter/pull/77) |
| 35 | [@miaomiao636](https://github.com/miaomiao636) | 26 | 0.9% | 本地面试准备交接与 Markdown 降级 | [#217](https://github.com/shengjidaguai-china/BossHunter/pull/217) |
| 35 | [@PetalEcho](https://github.com/PetalEcho) | 26 | 0.9% | 公司屏蔽预览确认及历史隐藏 | [#271](https://github.com/shengjidaguai-china/BossHunter/pull/271) |
| 35 | [@xinGeeks](https://github.com/xinGeeks) | 26 | 0.9% | 外包判定接入、持久化和初版徽标 | [#164](https://github.com/shengjidaguai-china/BossHunter/pull/164) |
| 39 | [@c4002159](https://github.com/c4002159) | 24 | 0.9% | 51job 空响应有界重试与降速 | [#288](https://github.com/shengjidaguai-china/BossHunter/pull/288) |
| 39 | [@fenghuangyuan1412](https://github.com/fenghuangyuan1412) | 24 | 0.9% | 元/千/万及年薪的预筛解析 | [#241](https://github.com/shengjidaguai-china/BossHunter/pull/241) |
| 39 | [@qingmuy](https://github.com/qingmuy) | 24 | 0.9% | 仅 WebSocket 的 Chrome 调试发现 | [#249](https://github.com/shengjidaguai-china/BossHunter/pull/249) |
| 42 | [@solplum](https://github.com/solplum) | 23 | 0.8% | 浏览器导航、连接及卡片重试 | [#233](https://github.com/shengjidaguai-china/BossHunter/pull/233) |
| 42 | [@txz990](https://github.com/txz990) | 23 | 0.8% | 真实发送失败原因与关闭岗位诊断 | [#161](https://github.com/shengjidaguai-china/BossHunter/pull/161) |
| 44 | [@1115yt](https://github.com/1115yt) | 21 | 0.8% | salary=403 不再误触安全暂停 | [#247](https://github.com/shengjidaguai-china/BossHunter/pull/247) |
| 44 | [@Henry369-0](https://github.com/Henry369-0) | 21 | 0.8% | Windows 一键启动器和桌面快捷方式 | [#57](https://github.com/shengjidaguai-china/BossHunter/pull/57) · [#62](https://github.com/shengjidaguai-china/BossHunter/pull/62) |
| 44 | [@lau0708](https://github.com/lau0708) | 21 | 0.7% | 浅色、深色及系统主题 | [#221](https://github.com/shengjidaguai-china/BossHunter/pull/221) |
| 44 | [@tlbk1](https://github.com/tlbk1) | 21 | 0.7% | 历史岗位迁移回填一次性标记 | [#309](https://github.com/shengjidaguai-china/BossHunter/pull/309) |
| 48 | [@lujie-cmd](https://github.com/lujie-cmd) | 20 | 0.7% | XLSX 外部字符串防公式解释 | [#300](https://github.com/shengjidaguai-china/BossHunter/pull/300) |
| 49 | [@CaoJun1015](https://github.com/CaoJun1015) | 19 | 0.7% | AI 运行环境异常独立诊断 | [#179](https://github.com/shengjidaguai-china/BossHunter/pull/179) |
| 50 | [@cangyuyi](https://github.com/cangyuyi) | 18 | 0.6% | 趋势、高分公司及最近活动工作台 | [#202](https://github.com/shengjidaguai-china/BossHunter/pull/202) |
| 50 | [@heroims](https://github.com/heroims) | 18 | 0.6% | macOS TCC 静态资源 403 修复 | [#175](https://github.com/shengjidaguai-china/BossHunter/pull/175) |
| 52 | [@Changxin-YR](https://github.com/Changxin-YR) | 17 | 0.6% | 失效 CDP 端口校验 | [#229](https://github.com/shengjidaguai-china/BossHunter/pull/229) |
| 52 | [@Jinxuans](https://github.com/Jinxuans) | 17 | 0.6% | BOSS 全职/兼职/实习编码修正 | [#264](https://github.com/shengjidaguai-china/BossHunter/pull/264) |
| 54 | [@ok-dqt](https://github.com/ok-dqt) | 14 | 0.5% | 侧栏折叠与本地偏好记忆 | [#330](https://github.com/shengjidaguai-china/BossHunter/pull/330) |
| 55 | [@AcNHong](https://github.com/AcNHong) | 11 | 0.4% | 标签失焦提交与输入法兼容 | [#69](https://github.com/shengjidaguai-china/BossHunter/pull/69) |
| 55 | [@HanmmJade](https://github.com/HanmmJade) | 11 | 0.4% | 前置全流程预检与关键词提示 | [#171](https://github.com/shengjidaguai-china/BossHunter/pull/171) |
| 55 | [@kgleonc](https://github.com/kgleonc) | 11 | 0.4% | 安装指南补前端构建步骤 | [#197](https://github.com/shengjidaguai-china/BossHunter/pull/197) |
| 58 | [@Colin-Cai0318](https://github.com/Colin-Cai0318) | 10 | 0.4% | Markdown 上传 UTF-8 校验 | [#61](https://github.com/shengjidaguai-china/BossHunter/pull/61) · [#62](https://github.com/shengjidaguai-china/BossHunter/pull/62) |

**待分项署名：** [@elowenzhouyb-source](https://github.com/elowenzhouyb-source) 的可靠性方案由 [#27](https://github.com/shengjidaguai-china/BossHunter/pull/27) → [#28](https://github.com/shengjidaguai-china/BossHunter/pull/28) 采用，当前材料仍无法把方案份额与代码实现分开。保留署名，暂不评分、不进入百分比分母。

## 本轮更新

- 相较 10 月 31 日，新增主线采用的 13 条外部 PR，按独立范围记录 20 条实现分项，增加 **374 分**；**2454 → 2828 分**。
- 新增 7 位已采用成果作者。`bactdt` 已改名为 [@modifiMou](https://github.com/modifiMou)，原 28 分与本次 28 分合并为 **56 分**，不新增一个人，也不把旧成果重计。
- [#331](https://github.com/shengjidaguai-china/BossHunter/pull/331) 的配置重试、全国搜索、HR 活跃度过滤和今日投递统计有独立实现范围；[#298](https://github.com/shengjidaguai-china/BossHunter/pull/298) 的城市切换与持续会话、[#305](https://github.com/shengjidaguai-china/BossHunter/pull/305) 的进度展示与自动刷新、[#324](https://github.com/shengjidaguai-china/BossHunter/pull/324) 的评分生命周期与可信链接亦按实际目标分开。共享验证只归一个主事项。
- [#324](https://github.com/shengjidaguai-china/BossHunter/pull/324) 额外采用的 yuppie UTF-8 测试补丁为 **6 分**，只计该三处编码参数；本人接管、自测、自审不再进入维护榜。
- 尚未采用的功能不因审核通过而取得项目分；如 [#318](https://github.com/shengjidaguai-china/BossHunter/pull/318)、[#319](https://github.com/shengjidaguai-china/BossHunter/pull/319)、[#320](https://github.com/shengjidaguai-china/BossHunter/pull/320)、[#334](https://github.com/shengjidaguai-china/BossHunter/pull/334)。[#331](https://github.com/shengjidaguai-china/BossHunter/pull/331) 的重试实现并未完整采用 #318 的读句柄/错误分类方案，不能替 #318 作者直接补整份分。

权重各上下浮动 20% 的 16 组组合中，**累计前六名顺序稳定**；第 7/8 名可互换。见 [敏感性记录](CONTRIBUTION_AUDIT_2026-12-04.md#权重敏感性)。

## 历史口径说明

以下月度记录保留旧口径，未用 v2 回写，不能把旧排名或旧分数直接与当前榜比较。8 月归档原文保留；9 月按此前旧口径补录。

## 历月快照

自然月快照从 **2026-08** 开始建立。每次归档应记录统计区间、榜单、证据和合并该快照的治理 PR；旧快照只追加更正说明，不覆盖原始记录。

### 2026-08

统计区间：**2026-08-01 00:00 至 2026-08-31 23:59（Asia/Shanghai）**。归档日：**2026-09-01**。归档治理 PR：[#149](https://github.com/shengjidaguai-china/BossHunter/pull/149)。

| 排名 | 贡献者 | 本月主要贡献 | 证据 |
|:---:|---|---|---|
| 🥇 | [@zhenian-666](https://github.com/zhenian-666) | 可恢复岗位工具与智联统一采集架构 | [#41](https://github.com/shengjidaguai-china/BossHunter/pull/41)–[#43](https://github.com/shengjidaguai-china/BossHunter/pull/43) · [#45 → #62](https://github.com/shengjidaguai-china/BossHunter/pull/62) |
| 🥈 | [@yukinoshi](https://github.com/yukinoshi) | 多 AI 兼容、评分恢复、错误可见性和凭据优先级 | [#25 → #28](https://github.com/shengjidaguai-china/BossHunter/pull/28) · [#114](https://github.com/shengjidaguai-china/BossHunter/pull/114)–[#118](https://github.com/shengjidaguai-china/BossHunter/pull/118) |
| 🥉 | [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 监测会话闭环、安全操作、本地凭据迁移和面板交互 | [#119 → #124](https://github.com/shengjidaguai-china/BossHunter/pull/124) · [#134](https://github.com/shengjidaguai-china/BossHunter/pull/134) |
| 4 | [@yuppiez99999](https://github.com/yuppiez99999) | 平台采集回归、能力边界、注册模型和运行存储测试 | [#122](https://github.com/shengjidaguai-china/BossHunter/pull/122) · [#126](https://github.com/shengjidaguai-china/BossHunter/pull/126) · [#127](https://github.com/shengjidaguai-china/BossHunter/pull/127) · [#130](https://github.com/shengjidaguai-china/BossHunter/pull/130)–[#132](https://github.com/shengjidaguai-china/BossHunter/pull/132) |
| 5 | [@atticus-zhou](https://github.com/atticus-zhou) | AI 与招呼语可靠性、送达验证 | [#27 → #28](https://github.com/shengjidaguai-china/BossHunter/pull/28) |
| 6 | [@haohao-fly](https://github.com/haohao-fly) | 岗位筛选、评分与投递队列 | [#38 → #39](https://github.com/shengjidaguai-china/BossHunter/pull/39) |
| 7 | [@meixiaoxie](https://github.com/meixiaoxie) | 配置安全、公司屏蔽与城市查询 | [#37 → #39](https://github.com/shengjidaguai-china/BossHunter/pull/39) |
| 7 | [@shuaigechz-cloud](https://github.com/shuaigechz-cloud) | 会话送达、消息方向与招呼语约束 | [#49/#50/#51 → #62](https://github.com/shengjidaguai-china/BossHunter/pull/62) |
| 7 | [@hdfhssg](https://github.com/hdfhssg) | 学历、招聘类型与岗位池增强 | [#54/#55/#64/#65 → #62](https://github.com/shengjidaguai-china/BossHunter/pull/62) |
| 10 | [@zepengfan145-netizen](https://github.com/zepengfan145-netizen) | 招呼语队列体验与虚构网址防护 | [#86](https://github.com/shengjidaguai-china/BossHunter/pull/86) · [#88](https://github.com/shengjidaguai-china/BossHunter/pull/88) |

### 2026-09（旧口径补录）

统计区间：**2026-09-01 00:00 至 2026-09-30 23:59（Asia/Shanghai）**。本次补录，按主线采用日整体评估本月四维影响，共 **29 位**；下列展示前 10 名。归档与本次贡献榜更新一并补录，合并记录见本页提交历史。10 月尚未结束，本次不提前归档。

| 排名 | 贡献者 | 本月主要贡献 | 证据 |
|:---:|---|---|---|
| 🥇 | [@yuppiez99999](https://github.com/yuppiez99999) | 多平台续采、智联 API 与过滤、城市快照和构建交付；薪资失败策略、任务弹窗与招呼语面板适配；城市快照时间元数据 | [#147](https://github.com/shengjidaguai-china/BossHunter/pull/147) · [#151](https://github.com/shengjidaguai-china/BossHunter/pull/151) · [#153](https://github.com/shengjidaguai-china/BossHunter/pull/153) · [#155](https://github.com/shengjidaguai-china/BossHunter/pull/155) · [#156](https://github.com/shengjidaguai-china/BossHunter/pull/156) · [#157](https://github.com/shengjidaguai-china/BossHunter/pull/157) · [#158](https://github.com/shengjidaguai-china/BossHunter/pull/158) · [#159](https://github.com/shengjidaguai-china/BossHunter/pull/159) · [#162](https://github.com/shengjidaguai-china/BossHunter/pull/162) · [#170](https://github.com/shengjidaguai-china/BossHunter/pull/170) · [#200](https://github.com/shengjidaguai-china/BossHunter/pull/200) · [#205](https://github.com/shengjidaguai-china/BossHunter/pull/205) · [#206](https://github.com/shengjidaguai-china/BossHunter/pull/206) · [#211](https://github.com/shengjidaguai-china/BossHunter/pull/211) · [#219](https://github.com/shengjidaguai-china/BossHunter/pull/219) · [#262](https://github.com/shengjidaguai-china/BossHunter/pull/262) |
| 🥈 | [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk) | 本地凭据与猎聘保护；Agent API 人工确认/访问安全共同实现；智联登录墙误判修复 | [#158](https://github.com/shengjidaguai-china/BossHunter/pull/158) · [#145](https://github.com/shengjidaguai-china/BossHunter/pull/145) · [#218](https://github.com/shengjidaguai-china/BossHunter/pull/218) · [#254](https://github.com/shengjidaguai-china/BossHunter/pull/254) |
| 🥉 | [@shuaigechz-cloud](https://github.com/shuaigechz-cloud) | 定制简历预览和显式确认；招呼语原文/优化版选择；标题规范、建议提示与运行时探测边界 | [#143](https://github.com/shengjidaguai-china/BossHunter/pull/143) · [#82](https://github.com/shengjidaguai-china/BossHunter/pull/82) → [#211](https://github.com/shengjidaguai-china/BossHunter/pull/211) · [#227](https://github.com/shengjidaguai-china/BossHunter/pull/227) → [#237 部分采用](https://github.com/shengjidaguai-china/BossHunter/pull/237) |
| 4 | [@pikachuprogrammer01](https://github.com/pikachuprogrammer01) | 简历拖放上传、原件 PDF/MD 双预览与安全读取；macOS 启动器、安装指南和含空格路径回归 | [#176](https://github.com/shengjidaguai-china/BossHunter/pull/176) · [#238](https://github.com/shengjidaguai-china/BossHunter/pull/238) |
| 5 | [@bactdt](https://github.com/bactdt) | 招呼语后台生成、编辑、重新生成及确认工作流 | [#90](https://github.com/shengjidaguai-china/BossHunter/pull/90) → [#211](https://github.com/shengjidaguai-china/BossHunter/pull/211) |
| 5 | [@kai04072911-sudo](https://github.com/kai04072911-sudo) | 本机 Agent Tool API、受控配置/采集/评分工作流、接口文档与基础测试 | [#218](https://github.com/shengjidaguai-china/BossHunter/pull/218)（[实际落地主线提交](https://github.com/shengjidaguai-china/BossHunter/commit/069cb0a30c5d7205a32ba4b152075ff031b1f587)） |
| 7 | [@1028huli](https://github.com/1028huli) | 配置页发现与选择 AI 模型；草稿查询不保存、URL 凭据边界和分页保护 | [#212](https://github.com/shengjidaguai-china/BossHunter/pull/212) |
| 8 | [@Rainmemery](https://github.com/Rainmemery) | 按实际字体重建薪资映射；评分弹窗反馈；恢复测试对 Python 3.10 的兼容 | [#225](https://github.com/shengjidaguai-china/BossHunter/pull/225) · [#226](https://github.com/shengjidaguai-china/BossHunter/pull/226) · [#220](https://github.com/shengjidaguai-china/BossHunter/pull/220) |
| 9 | [@zh-hanlabs](https://github.com/zh-hanlabs) | 共享薪资预筛规则提取，智联/猎聘采集前过滤及回归；修正开发安装指引与平台说明 | [#251](https://github.com/shengjidaguai-china/BossHunter/pull/251) · [#252](https://github.com/shengjidaguai-china/BossHunter/pull/252) · [#250](https://github.com/shengjidaguai-china/BossHunter/pull/250) |
| 10 | [@Spades6](https://github.com/Spades6) | 猎聘面板配置、采集/岗位筛选与导出入口；简历相对路径按配置目录解析 | [#139](https://github.com/shengjidaguai-china/BossHunter/pull/139) · [#215](https://github.com/shengjidaguai-china/BossHunter/pull/215) |

## 复算与范围

[评分标准](CONTRIBUTION_CRITERIA.md) · [逐项证据](CONTRIBUTION_AUDIT_2026-12-04.md) · [评分账本](contributions/2026-12-04.json) · [计算结果](contributions/2026-12-04-results.json)

运行 `python3 contributions/recalculate.py --check` 可离线复算当前分数、占比、并列名次和权重敏感性；传入 `--ledger contributions/2026-10-31.json --check` 可复算旧快照。脚本验证人工审核后的分档，不自动判定真实价值。

在此前历史复核基础上，本轮核对快照后更新的 **60 条 PR / Issue**，读取关联评论、评审、行内评论、文件差异及已采用 PR 提交，并核对两次主线间的 **49 个提交**。没有重跑历史产品测试；删除的记录、私下工作和无法归属的部分不声称已经覆盖。
