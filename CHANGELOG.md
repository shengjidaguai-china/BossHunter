# BossHunter 更新记录

这里记录用户可以感知的功能、体验和稳定性变化。版本号与项目当前发布版本保持一致；同一版本内的持续优化按日期分别记录。

| 日期 | 版本号 | 类型 | 更新内容 |
| --- | --- | --- | --- |
| 2026-12-30 | v2.5.0 | 多平台采集、AI 配置与工作台体验 | 新增鱼泡直聘只读采集、BOSS 全国搜索与低产切城持续采集、通用模型配置与本机 AI 显式授权、深色模式与首次使用引导；修复薪资字体误杀、多平台采集稳定性、浏览器连接与工作台统计等大量问题。 |
| 2026-09-09 | v2.4.0 | 采集、AI、简历与工作台 | 汇总近期多平台断点续采、完整简历评分与评分依据、失败重试、定制简历预览确认、首页数据概览和紧凑布局，以及 AI 连接、macOS 面板、前端构建和文档维护改进。 |
| 2026-09-01 | v2.3.2 | 采集与简历稳定性 | 完成 51job API 只读采集的安全整合和真实环境验证；修复智联详情页被误判为需重新登录、单平台登录问题阻断后续平台以及中文 PDF 简历乱码，并调整页数上限提示位置。 |
| 2026-08-29 | v2.3.2 | 稳定性与平台适配 | 合入猎聘只读采集后端（前端入口待接入）、BOSS 搜索筛选和安全岗位链接；修复 AI 凭据、错误提示、评分恢复与监测回复，并补齐采集器和运行边界测试。 |
| 2026-08-25 | v2.3.1 | 多平台与安全整合 | 合入智联/51job 只读采集、外部平台人工投递闭环、岗位池与筛选增强、Windows 兼容、招呼语与消息判定修复，并重整 BOSS 页面访问保护设置。 |
| 2026-08-13 | v2.3.0 | 功能与可恢复性 | 增加多范围岗位导出、离线城市目录、任务安全的岗位回收站和可独立重试的 AI 评分；同步改进配置安全、岗位筛选与投递队列。 |
| 2026-08-02 | v2.2.0 | 功能与稳定性 | 单岗位失败不再中断全流程；额度未完成岗位下次优先续发；加强首次沟通、历史会话、任务停止、后台页面与最新配置生效逻辑，并简化工作台。 |
| 2026-07-30 | v2.1.1 | 稳定性修复 | 修复 AI 评分与招呼语可能因 Token 限制中断的问题：回答被截断时增大输出上限重试，上下文过长时压缩请求，额度或限流异常会保留进度并在工作台显示原因。 |
| 2026-07-30 | v2.1.0 | 体验优化 | 支持中文名 Markdown 与 Word（`.docx`）简历；新增 DeepSeek、豆包和自定义兼容 API；启动前可明确诊断 Chrome、远程调试与 AI 配置问题。 |
| 2026-07-27 | v2.0.0 | 功能改进 | 优化定制简历投递和监测恢复流程，并整理公开文档中的隐私内容。 |
| 2026-06-29 | v2.0.0 | 稳定性 | 修复工作台任务可能卡住的问题；自动跟进默认关闭，把发送决定留给用户。 |

## v2.5.0

本节汇总 2026-09-09 v2.4.0 记录之后合入的功能、修复与维护改动。

### 岗位采集与任务恢复

- 读取旧城市缓存或刷新缓存后仍可选「全国」。修复了切城策略初始化时可能中断采集的问题。([#355](https://github.com/shengjidaguai-china/BossHunter/pull/355)、[#357](https://github.com/shengjidaguai-china/BossHunter/pull/357))
- 鱼泡补充了 intern、internship 和管培岗位识别。智联分栏列表也会应用薪资和实习筛选。智联与 51job 的过期分页断点会失效，51job 续采时不再漏补第 2 页。([#356](https://github.com/shengjidaguai-china/BossHunter/pull/356)、[#359](https://github.com/shengjidaguai-china/BossHunter/pull/359)、[#361](https://github.com/shengjidaguai-china/BossHunter/pull/361))
- 新增鱼泡直聘只读岗位采集渠道（默认关闭）：每组城市和关键词读取公开搜索结果，按职位 ID 去重，保留薪资原文与原始链接；复用评分、筛选、导出和手动标记流程，实际投递由求职者在鱼泡完成。([#338](https://github.com/shengjidaguai-china/BossHunter/pull/338))
- BOSS 支持全国城市搜索（城市编码 100010000），刷新城市缓存后仍保留该编码。([#331](https://github.com/shengjidaguai-china/BossHunter/pull/331))
- BOSS 低产自动切城与有期限持续采集：列表不再出现新岗位或分页重复时切换城市而非结束任务；持续采集会话按时间窗口检查新增产出。([#298](https://github.com/shengjidaguai-china/BossHunter/pull/298))
- BOSS 薪资字体映射改为从页面实际加载的字体重建；字体不可解析时默认保留岗位而非整轮归零。([#225](https://github.com/shengjidaguai-china/BossHunter/pull/225)、[#205](https://github.com/shengjidaguai-china/BossHunter/pull/205))
- BOSS 实习判定纳入搜索卡片的实习期限标签证据；仅实习模式下被详情阶段守卫剔除的岗位会计入过滤明细。([#315](https://github.com/shengjidaguai-china/BossHunter/pull/315)、[#312](https://github.com/shengjidaguai-china/BossHunter/pull/312))
- BOSS 采集稳定性：正确识别搜索零结果页并继续同城采集；持续采集不再因负数等待时间中断；搜索地址同步平台最新版式。([#343](https://github.com/shengjidaguai-china/BossHunter/pull/343)、[#342](https://github.com/shengjidaguai-china/BossHunter/pull/342)、[#336](https://github.com/shengjidaguai-china/BossHunter/pull/336))
- BOSS 风险提示区分「临时暂停」与「已达访问上限」，避免把风险暂停误读为额度耗尽；薪资参数 403 不再误触发风控停止。([#189](https://github.com/shengjidaguai-china/BossHunter/pull/189)、[#247](https://github.com/shengjidaguai-china/BossHunter/pull/247))
- BOSS 详情页 HR 姓名与在线标签改从 `.job-boss-info` 读取，公司信息与 HR 信息不再混淆。([#295](https://github.com/shengjidaguai-china/BossHunter/pull/295))
- 智联、猎聘、51job 采集阶段应用薪资预筛，此前这些平台的 salary_min/salary_max 配置不生效。([#252](https://github.com/shengjidaguai-china/BossHunter/pull/252))
- 薪资解析支持元/千/万年薪与日薪、周薪、时薪格式，修复智联、前程无忧岗位被薪资预筛全量误杀以及实习岗位按月薪误判。([#241](https://github.com/shengjidaguai-china/BossHunter/pull/241)、[#266](https://github.com/shengjidaguai-china/BossHunter/pull/266))
- 51job 薪资筛选与共享预筛规则统一，兼容标题中的空格；接口无响应时先重试并降频，再按安全等级停止。([#270](https://github.com/shengjidaguai-china/BossHunter/pull/270)、[#288](https://github.com/shengjidaguai-china/BossHunter/pull/288))
- 智联普通登录提示不再误拦可读岗位列表；实际登录页、验证码与限流仍照常阻断。([#254](https://github.com/shengjidaguai-china/BossHunter/pull/254))
- 默认详情页上限调整为 900、平台总页面上限调整为 1100，与实际采集规模匹配，避免采集中途触发每日页面预算。([#222](https://github.com/shengjidaguai-china/BossHunter/pull/222))
- BOSS 区分 CDP 空壳页与真实零结果，反爬空页不再被当作采集完成。([#281](https://github.com/shengjidaguai-china/BossHunter/pull/281))
- 数据库 v1.4 迁移回填只执行一次，不再每次连接重写整张 jobs 表。([#309](https://github.com/shengjidaguai-china/BossHunter/pull/309))

### AI 评分、筛选与连接诊断

- 选择本机 Codex 时，如果旧版后端无法正确保存该选项，工作台会拦截保存，避免误存为 Claude。([#345](https://github.com/shengjidaguai-china/BossHunter/pull/345))
- 自动模式会记住网关对 thinking 参数的拒绝结果，减少重复失败请求。AI 连接检查不再跟随重定向，避免把密钥转发到其他站点，并修正了单独监测与重新评分的预检逻辑。([#353](https://github.com/shengjidaguai-china/BossHunter/pull/353)、[#364](https://github.com/shengjidaguai-china/BossHunter/pull/364))
- 支持通用模型配置：自定义 OpenAI / Anthropic 兼容协议与服务地址；本机 Codex、Claude Code 提供显式「验证并授权、撤销授权」流程，供评分、招呼语、简历生成和回复建议使用。([#319](https://github.com/shengjidaguai-china/BossHunter/pull/319))
- AI 配置页新增「获取模型列表」，用已填写的地址和 Key 在线拉取模型并下拉选择，无需手动查模型 ID。([#212](https://github.com/shengjidaguai-china/BossHunter/pull/212))
- 兼容拒绝 reasoning effort 参数的自定义网关，修复「连接测试成功但评分失败」。([#303](https://github.com/shengjidaguai-china/BossHunter/pull/303))
- 独立 AI 评分增加持续可见的进度条（已处理/总数、通过/过滤/失败），岗位列表与计数自动刷新，关闭弹窗后仍可查看本轮进度。([#305](https://github.com/shengjidaguai-china/BossHunter/pull/305))
- 暂停或重启后的评分残留锁不再阻塞岗位移入回收站；结束评分等待线程安全退出；招呼语中用户提供的作品集链接不再被误判为模型编造。([#324](https://github.com/shengjidaguai-china/BossHunter/pull/324))

### 投递、监测与简历

- 修复简历导出 PNG 时的相对路径问题，以及生成 PDF 时临时文件地址或文件名冲突的问题。([#365](https://github.com/shengjidaguai-china/BossHunter/pull/365))
- 招呼语原文/优化预览与显式选择整合进生成工作流：发送与编辑共用互斥锁，人工编辑后的最终发送版本始终可见且与数据库一致。([#211](https://github.com/shengjidaguai-china/BossHunter/pull/211))
- 招呼语可控性增强：新增 AI 生成开关，关闭后使用固定文案；固定文案在保存和执行前校验；首次生成即带入岗位要求与真实经历，定制简历不再只换求职标签。([#237](https://github.com/shengjidaguai-china/BossHunter/pull/237))
- 「单独监测」不再误报浏览器被其他后台任务占用。([#344](https://github.com/shengjidaguai-china/BossHunter/pull/344))
- 新增仅绑定本机 127.0.0.1:8686 的 Agent Tool API：用自然语言描述求职条件，由本机 Agent 转为受控 JSON 完成配置、采集、评分、候选准备和监测，无需手填表单。([#218](https://github.com/shengjidaguai-china/BossHunter/pull/218))
- 新增可选的本地面试准备入口与岗位草稿交接（浏览器端薄集成，默认关闭）。([#217](https://github.com/shengjidaguai-china/BossHunter/pull/217))

### 岗位池与工作台体验

- 批量手动修改岗位状态时，写入失败会整批回滚，避免覆盖并发投递或已移入回收站的记录。薪资筛选和导出支持更多单位，城市筛选能正确处理空条件及通配符。([#283](https://github.com/shengjidaguai-china/BossHunter/pull/283)、[#352](https://github.com/shengjidaguai-china/BossHunter/pull/352))
- 采集弹窗可以一次调换两个已启用平台的顺序。选择第二个平台后会自动关闭持续采集。修复了限速设置跳转，并为岗位操作按钮增加链接校验。([#362](https://github.com/shengjidaguai-china/BossHunter/pull/362)、[#363](https://github.com/shengjidaguai-china/BossHunter/pull/363))
- 支持深色模式与浅色/深色/跟随系统主题切换。([#221](https://github.com/shengjidaguai-china/BossHunter/pull/221))
- 侧边导航支持展开/收起并记忆偏好，中等宽度窗口下内容区获得更多空间。([#330](https://github.com/shengjidaguai-china/BossHunter/pull/330))
- 岗位池筛选增强：平台、招聘类型、学历、状态支持多选；支持按城市筛选；屏蔽公司操作保存后隐藏匹配岗位，解除后恢复。([#261](https://github.com/shengjidaguai-china/BossHunter/pull/261)、[#269](https://github.com/shengjidaguai-china/BossHunter/pull/269)、[#271](https://github.com/shengjidaguai-china/BossHunter/pull/271))
- 岗位池新增手动状态修正入口，可在工作台直接设置 ready / filtered / skipped / rejected。([#259](https://github.com/shengjidaguai-china/BossHunter/pull/259))
- 修复岗位搜索与筛选导出：关键词中 `%`、`_` 不再作通配符误匹配；纯空格学历统一归入「未识别」；中文筛选参数不再乱码。([#322](https://github.com/shengjidaguai-china/BossHunter/pull/322)、[#273](https://github.com/shengjidaguai-china/BossHunter/pull/273)、[#269](https://github.com/shengjidaguai-china/BossHunter/pull/269))
- 空工作台提供首次使用交互引导，跨工作台与配置页带用户完成简历、平台、AI 与 Chrome 连接设置。([#276](https://github.com/shengjidaguai-china/BossHunter/pull/276))
- 运行/采集/评分启动弹窗增加加载态与防抖，成功即关闭、失败在弹窗内提示，不再被遮罩挡住。([#206](https://github.com/shengjidaguai-china/BossHunter/pull/206)、[#226](https://github.com/shengjidaguai-china/BossHunter/pull/226))
- 采集进度集中展示扫描、新增、重复、过滤、解析失败、保存失败统计与过滤明细。([#278](https://github.com/shengjidaguai-china/BossHunter/pull/278))
- Windows 新手引导覆盖虚拟环境、前端构建、桌面快捷方式与专用 Chrome 调试；发送时段支持多个开始/结束时间窗口，并修复跨窗口结束后仍提交消息的问题。([#280](https://github.com/shengjidaguai-china/BossHunter/pull/280))
- 公司名后展示外包/疑似外包徽标（多层检测：公司名、关键词、岗位结构线索）。([#164](https://github.com/shengjidaguai-china/BossHunter/pull/164))
- 工作台 7 日趋势不再多显示一天；最近活动时间按 UTC 解析后转本地时区显示。([#327](https://github.com/shengjidaguai-china/BossHunter/pull/327)、[#341](https://github.com/shengjidaguai-china/BossHunter/pull/341))
- XLSX 导出防公式注入：以 `=` 开头的岗位内容不再被 Excel 当公式求值。([#300](https://github.com/shengjidaguai-china/BossHunter/pull/300))
- 浏览器连接诊断区分「运行组件未启动」与「Chrome 未连接」，预检重试通过时给出成功反馈。([#277](https://github.com/shengjidaguai-china/BossHunter/pull/277))

### 安装、文档与维护

- 新增 Windows x64 和 macOS（Apple 芯片、Intel）便携包，解压后可直接启动工作台，采集仍需本机 Chrome。Windows 一键启动器修复了跳过 Chrome 检查和安装路径含空格时的问题。([#282](https://github.com/shengjidaguai-china/BossHunter/pull/282)、[#358](https://github.com/shengjidaguai-china/BossHunter/pull/358))
- 正式维护者协助修改他人 PR 后可计一票。高风险改动仍需两名维护者批准，其中至少一人未参与编写。([#354](https://github.com/shengjidaguai-china/BossHunter/pull/354))
- macOS 一键启动器与安装指南上线；`--skip-chrome` 不再要求本机已安装 Chrome；空 RUNNER_PREFIX 在 macOS 自带 bash 3.2 下不再中断启动。([#238](https://github.com/shengjidaguai-china/BossHunter/pull/238)、[#294](https://github.com/shengjidaguai-china/BossHunter/pull/294)、[#299](https://github.com/shengjidaguai-china/BossHunter/pull/299))
- Windows 启动器在未激活虚拟环境时回退到仓库 .venv 解释器；屏蔽公司/保存配置时的文件占用错误增加有界重试。([#263](https://github.com/shengjidaguai-china/BossHunter/pull/263)、[#318](https://github.com/shengjidaguai-china/BossHunter/pull/318)、[#331](https://github.com/shengjidaguai-china/BossHunter/pull/331))
- 文档修正：贡献文档本地安装命令、FAQ 平台列表补齐猎聘。([#250](https://github.com/shengjidaguai-china/BossHunter/pull/250)、[#251](https://github.com/shengjidaguai-china/BossHunter/pull/251))
- 治理与贡献记录：贡献榜独立计分、证据去重与完整复算并滚动更新；明确维护者完成审核后的合并职责；审批规则调整为普通改动一人审批、重大风险改动两人审批。([#306](https://github.com/shengjidaguai-china/BossHunter/pull/306)、[#340](https://github.com/shengjidaguai-china/BossHunter/pull/340)、[#257](https://github.com/shengjidaguai-china/BossHunter/pull/257)、[#210](https://github.com/shengjidaguai-china/BossHunter/pull/210)、[#200](https://github.com/shengjidaguai-china/BossHunter/pull/200)、[#346](https://github.com/shengjidaguai-china/BossHunter/pull/346)、[#347](https://github.com/shengjidaguai-china/BossHunter/pull/347)、[#348](https://github.com/shengjidaguai-china/BossHunter/pull/348))
- 测试与工程健壮性：Python 3.10 兼容、测试替身修正、简历测试不再打开真实浏览器标签页、51job/猎聘城市快照补齐元数据。([#220](https://github.com/shengjidaguai-china/BossHunter/pull/220)、[#219](https://github.com/shengjidaguai-china/BossHunter/pull/219)、[#292](https://github.com/shengjidaguai-china/BossHunter/pull/292)、[#262](https://github.com/shengjidaguai-china/BossHunter/pull/262))

### 升级说明

- 从源码更新：先按[完整上手指南](docs/QUICKSTART.md#2-安装)重新构建前端，再安装 Python 包；前端、程序版本、健康检查和侧栏统一为 **v2.5.0**。
- 新增能力默认关闭：鱼泡直聘采集、面试准备入口、持续采集会话等需在配置中显式开启；现有配置无需迁移。
- 本机 AI 授权（Codex / Claude Code）需在工作台配置页显式「验证并授权」后生效，不自动继承环境凭据。

## v2.4.0

本节汇总 2026-09-01 上次记录之后的功能、修复与维护改动，以及本次工作台更新。

### 岗位采集与任务恢复

- 猎聘只读采集接入 Web 面板，可在采集窗口选择猎聘并设置关键词、城市和页数；配置页、岗位筛选、平台标签和导出同步支持猎聘，仍不开放自动投递或消息监测。([#139](https://github.com/shengjidaguai-china/BossHunter/pull/139))
- BOSS 明确区分“重新采集”和“继续采集”：重新采集从各城市、关键词组合的第一页开始发现新岗位，按岗位 ID 去重；只有继续采集才复用原任务参数和断点。整页保存成功后才推进断点，保存失败保留重试位置，支持恢复未完成的 BOSS 单平台采集任务。采集结束区分无新增、空结果、未完成和解析或保存失败，避免把部分失败显示为全部完成。([#170](https://github.com/shengjidaguai-china/BossHunter/pull/170)、[#196](https://github.com/shengjidaguai-china/BossHunter/pull/196))
- 改进 BOSS 滚动加载和搜索页保留；先还原薪资字体编码再筛选，无法解析时明确记录原因。采集后自动评分只处理本次新增岗位，实时显示 AI 阶段、完成、通过、过滤与失败数量。([#196](https://github.com/shengjidaguai-china/BossHunter/pull/196))
- 智联和猎聘只读采集后端支持带有效期的断点，续采可跳过已完成的城市、关键词组合；失败页保留重试位置。智联补齐配置校验、时间窗口、屏蔽公司、一票否决词、JD 和实习岗位过滤。([#155](https://github.com/shengjidaguai-china/BossHunter/pull/155)、[#158](https://github.com/shengjidaguai-china/BossHunter/pull/158)、[#159](https://github.com/shengjidaguai-china/BossHunter/pull/159))
- 恢复并更新 51job、猎聘、智联的离线城市快照。智联增加默认关闭的实验性只读 API 采集框架，可通过 `platforms.zhilian.search.api_fetch` 开启；接口不可用时回退页面采集，真实响应字段仍需登录环境校准，验证码或风控信号仍停止任务。([#156](https://github.com/shengjidaguai-china/BossHunter/pull/156)、[#162](https://github.com/shengjidaguai-china/BossHunter/pull/162))

### AI 评分、筛选与连接诊断

- 评分使用完整简历和清理后的完整 JD，结合城市、薪资区间以及直接经验、相近经验、待确认信息和必备条件判断匹配度，减少重复扣分；上下文不足时不再静默截断简历，无法完成时明确报错。全量、自动和恢复评分不再被内部 1000 条上限截断，手动勾选仍保留 1000 条限制。([#203](https://github.com/shengjidaguai-china/BossHunter/pull/203))
- 保存成功评分的依据快照，并提供只读查询接口；历史岗位没有快照、预筛失败或评分错误时分别返回明确状态。本次提供后端查询能力，不追溯重算旧岗位，也不新增评分分析页面。([#77](https://github.com/shengjidaguai-china/BossHunter/pull/77))
- 薪资过滤改进区间重叠判断，支持薪资上界比例和无法解析薪资的过滤配置；AI 评分纳入期望薪资。招呼语优先使用有依据的正向经历，增加检查和重试，毕业届别根据教育日期判断。([#172](https://github.com/shengjidaguai-china/BossHunter/pull/172))
- AI 请求与启动检查避免继承系统代理；无效 Base URL 给出明确提示，DeepSeek 模型别名可解析为实际模型，也可关闭自动解析。区分客户端初始化失败与服务请求失败，诊断信息只包含安全的运行环境版本信息。([#172](https://github.com/shengjidaguai-china/BossHunter/pull/172)、[#179](https://github.com/shengjidaguai-china/BossHunter/pull/179))
- 将启动校验、配置保存和任务创建纳入同一受保护流程：已有任务或截止时间导致启动被拒绝时，不覆盖配置；配置保存失败时，不创建后台任务。([#203](https://github.com/shengjidaguai-china/BossHunter/pull/203))

### 投递、HR 回复与简历

- 发送失败保留具体原因，包括岗位关闭、已经投递、缺少招呼语、尚未评分或未确认；成功后清除旧失败信息。失败招呼语可重试，点击后立即显示处理中并防止重复操作；改进 HR 沟通意向和简历请求识别。([#145](https://github.com/shengjidaguai-china/BossHunter/pull/145)、[#152](https://github.com/shengjidaguai-china/BossHunter/pull/152)、[#161](https://github.com/shengjidaguai-china/BossHunter/pull/161))
- 简历生成失败的待办支持重新生成或忽略，同步待办和简历请求状态，并保留失败历史，避免错误覆盖已推进的状态。([#92](https://github.com/shengjidaguai-china/BossHunter/pull/92))
- 定制简历后端增加预览、编辑和显式确认流程：保留母版中的全部项目、教育、联系方式和事实数据，不编造、合并或删减经历；同一份 Markdown 生成 PDF 和完整 PNG 预览，并检查截图是否完整。预览与确认通过接口完成，本次不新增前端编辑器；生成后不会自动发送。([#143](https://github.com/shengjidaguai-china/BossHunter/pull/143))
- 配置页支持在指定区域拖入简历，原始 PDF 与转换后的 Markdown 可折叠对照预览；上传路径统一为绝对路径，修复后续读取失败和异常 PDF 难以清除的问题。([#176](https://github.com/shengjidaguai-china/BossHunter/pull/176))

### 工作台首页与操作体验

- 增加最近 7 日发送和回复趋势、高分公司 TOP5，最近活动显示 3 条；各统计独立加载，单个接口失败不阻塞其他区域，空数据提供操作引导。([#202](https://github.com/shengjidaguai-china/BossHunter/pull/202))
- 保持原有配色，突出“运行全流程”、采集和监测入口；启动检查、运行状态、失败原因和普通通知默认只占一行，详情按需展开，合并重复提示。今日待确认的筛选默认收起，展开后使用紧凑控件；保留生效条件数、结果数、重置和薪资校验。无 HR 简历待办时缩为一行，兼容窄窗口导航。([#202](https://github.com/shengjidaguai-china/BossHunter/pull/202))
- 增加独立启动检查入口，在创建任务前展示需处理的问题；补充 BOSS 关键词输入的回车和逗号提示。([#171](https://github.com/shengjidaguai-china/BossHunter/pull/171))

### 安装、文档与维护

- 修复 macOS 隐私权限环境下静态资源被误报为 403、导致面板无法加载的问题。([#175](https://github.com/shengjidaguai-china/BossHunter/pull/175))
- 前端构建产物改为按需生成，打包时纳入安装包；CI 增加前端构建，缺少产物时提供明确提示。完整上手指南及本次首页快速开始均补齐“先构建前端、再安装 Python 包”的步骤。([#147](https://github.com/shengjidaguai-china/BossHunter/pull/147)、[#197](https://github.com/shengjidaguai-china/BossHunter/pull/197))
- 增加可缩放、搜索、追踪关系和导出图片的交互结构图，支持深浅主题；补充跨平台编排、51job 和 BOSS 边界条件的回归测试。([#151](https://github.com/shengjidaguai-china/BossHunter/pull/151)、[#153](https://github.com/shengjidaguai-china/BossHunter/pull/153)、[#157](https://github.com/shengjidaguai-china/BossHunter/pull/157)、[#183](https://github.com/shengjidaguai-china/BossHunter/pull/183))
- 更新贡献记录、维护者候选记录与共同维护规则，明确参与编写者不计入自己的技术批准，高风险改动需两名独立维护者批准；恢复非商业许可证文件。([#149](https://github.com/shengjidaguai-china/BossHunter/pull/149)、[#150](https://github.com/shengjidaguai-china/BossHunter/pull/150)、[#165](https://github.com/shengjidaguai-china/BossHunter/pull/165)、[#182](https://github.com/shengjidaguai-china/BossHunter/pull/182)、[#184](https://github.com/shengjidaguai-china/BossHunter/pull/184)、[#194](https://github.com/shengjidaguai-china/BossHunter/pull/194))

### 升级说明

- 从源码安装或更新时，先按[完整上手指南](docs/QUICKSTART.md#2-安装)重新构建前端，再安装 Python 包；前端、程序版本、健康检查和首页统一为 **v2.4.0**。
- BOSS 旧任务若没有可靠断点，需要重新采集；希望查找新岗位时选择“重新采集”，仅恢复中断任务时选择“继续采集”。
- 猎聘已提供 Web 面板只读采集入口，不支持自动投递或消息监测；智联实验性 API 默认关闭。所有发送仍须人工确认，原有时间窗口、额度和异常停止保护继续生效。

## v2.3.2

### 新增与改进

- 51job 升级为页面上下文中的只读搜索 API 采集，加入保守采样、速率控制、真实末页判定、断点续采与 fail-closed 异常保护。
- 合入猎聘只读采集后端，支持已核验城市、详情采集和安全翻页；前端采集窗口入口待后续接入，且不开放自动投递与消息监控。验证码、限流和异常页面继续 fail-closed。
- BOSS 采集支持职位类型、经验、学历、公司规模、薪资和行业筛选，岗位池可安全打开原职位链接。
- 监测执行页保留多轮 HR 回复记录，支持安全读取单条待处理消息、生成建议和精确打开对应会话；本地 AI 凭据迁移至独立受限文件。

### 问题修复

- 兼容部分模型的评分字段别名，并把空响应、JSON 解析、缺失字段和非法字段值显示为可定位的错误。
- AI 空响应按原流程重试；仍失败时只标记当前岗位并继续其他岗位，额度、鉴权和服务级故障仍会安全暂停。
- 修复暂停评分任务无法恢复、失败原因未保存，以及字符串 `"false"` 被误当成强制重启的问题。
- AI 凭据改为本地配置优先、环境变量仅在配置留空时补位，避免其他工具的残留环境变量静默覆盖面板设置。
- 修复未知外部平台标签触发 `KeyError`，并收紧 51job 城市校验，外部编码不能绕过内置已核验城市。
- 修复智联已加载职位详情时被误判为需重新登录的问题；确实需登录时只停止智联当前任务，后续平台继续执行。
- 修复中文定制简历在降级渲染和独立运行目录下可能乱码或找不到输出文件的问题，统一等待 Chrome 并使用绝对 PDF 路径。
- 采集页的理论页数提示移到“最大页数”下方，计算与实际上限更易对照。

### 验证

- 完成 608 项测试与 21 个子测试；BOSS、51job、智联、猎聘、跨平台编排、中文 PDF 简历和运行存储边界均有专项回归覆盖。
- 51job 完成真实登录环境的只读采集验收；智联跨平台继续执行和中文 PDF 简历由用户完成本地验收。
- GitHub CI 的 Python 3.11 / 3.12 通过，前端 TypeScript 检查和生产构建通过。

### 贡献者致谢

- [@yukinoshi](https://github.com/yukinoshi)：评分兼容、错误传播、暂停恢复和 AI 凭据优先级修复（[#114](https://github.com/shengjidaguai-china/BossHunter/pull/114)、[#115](https://github.com/shengjidaguai-china/BossHunter/pull/115)、[#117](https://github.com/shengjidaguai-china/BossHunter/pull/117)、[#118](https://github.com/shengjidaguai-china/BossHunter/pull/118)）。
- [@yuppiez99999](https://github.com/yuppiez99999)：采集器测试、运行边界、平台能力与注册模型测试、51job 安全回归与猎聘适配验证（[#122](https://github.com/shengjidaguai-china/BossHunter/pull/122)、[#126](https://github.com/shengjidaguai-china/BossHunter/pull/126)、[#127](https://github.com/shengjidaguai-china/BossHunter/pull/127)、[#130](https://github.com/shengjidaguai-china/BossHunter/pull/130)–[#132](https://github.com/shengjidaguai-china/BossHunter/pull/132)、[#142](https://github.com/shengjidaguai-china/BossHunter/pull/142)）。
- [@yuj-029](https://github.com/yuj-029)：51job API 只读采集核心实现，最终基于最新主线安全整合（[#81](https://github.com/shengjidaguai-china/BossHunter/pull/81) → [#142](https://github.com/shengjidaguai-china/BossHunter/pull/142)）。
- [@likris588-ux](https://github.com/likris588-ux)：猎聘只读采集器原始实现（[#89](https://github.com/shengjidaguai-china/BossHunter/pull/89) → [#127](https://github.com/shengjidaguai-china/BossHunter/pull/127)）。
- [@gaogao34](https://github.com/gaogao34)：BOSS 搜索筛选与人工招呼语保护（[#104](https://github.com/shengjidaguai-china/BossHunter/pull/104) → [#125](https://github.com/shengjidaguai-china/BossHunter/pull/125)）。
- [@fengziliang43-cmyk](https://github.com/fengziliang43-cmyk)：监测回复轮次、安全读取待处理消息、会话精确跳转、面板交互和本地凭据迁移修复（[#119](https://github.com/shengjidaguai-china/BossHunter/pull/119) → [#124](https://github.com/shengjidaguai-china/BossHunter/pull/124)、[#134](https://github.com/shengjidaguai-china/BossHunter/pull/134)）。
- [@zeroTwo0617](https://github.com/zeroTwo0617)：岗位池安全打开 BOSS 原职位链接（[#112](https://github.com/shengjidaguai-china/BossHunter/pull/112) → [#123](https://github.com/shengjidaguai-china/BossHunter/pull/123)）。

## v2.3.1

### 新增与改进

- 支持智联招聘与 51job 只读采集，外部平台岗位可在本地评分、生成招呼语，并由用户通过原始链接人工投递和标记已发送。
- 增强岗位池分页、排序、筛选、评分与投递队列，补充学历、招聘类型、招呼语风格和来源信息。
- 重整 BOSS 页面访问保护设置，降低风险词误报，支持可配置随机冷却，并为超出页面上限的采集计划提供提前提醒。
- 改进 Windows 启动兼容性、发送结果确认、HR 消息判定、简历编码校验和任务恢复能力。

### 验证

- 完成 401 项测试与 16 个子测试，GitHub CI 的 Python 3.11 / 3.12 均通过，并完成本地真实环境验收。

## v2.3.0

### 新增与改进

- 支持导出当前筛选结果或全量岗位，自定义城市优先使用离线目录查询。
- 新增岗位回收站，删除后可恢复，并避免与正在运行的任务冲突。
- 将 AI 评分拆分为可独立运行、可恢复的步骤，单条失败不阻断其他岗位。
- 改进岗位筛选、分页、统计、评分重试、投递队列与重复任务保护。
- 配置采用原子写入，导出配置不包含凭据，新增公司屏蔽与自定义城市支持。

### 验证

- 完成从岗位采集、AI 评分、人工确认、招呼语发送到 HR 监测的本地全流程测试。
- 50 个新岗位完成评分：9 个通过、40 个过滤、1 个失败被正确隔离；9 个已确认岗位全部发送成功。

### 贡献者致谢

- [@haohao-fly](https://github.com/haohao-fly)：岗位筛选、分页与统计，结构化评分与投递队列。
- [@meixiaoxie](https://github.com/meixiaoxie)：配置安全、公司屏蔽、自定义城市与 Windows WSGI 回归测试。
- [@zhenian-666](https://github.com/zhenian-666)：岗位导出、离线城市目录、回收站与可恢复的独立 AI 评分。

## v2.2.0

### 新增与改进

- 单个岗位发送失败后继续其他岗位和后续监测，不再将部分成功判定为整体失败。
- 区分成功、失败和待下次发送数量，额度未执行岗位保留已生成招呼语。
- 下次运行全流程时，先处理上次已确认但未发送的岗位，再采集新岗位。
- 真正发送前重新读取配置，人工确认期间修改的每日上限和发送节奏可立即生效。
- 增强平台预设招呼语、首次沟通编辑器和历史会话的状态识别、发送验证与安全重试。
- 采集、AI、发送与监测环节统一支持及时停止和已完成结果保留。
- 工作台移除全量重新评分入口，主操作改为三栏布局。

### 问题修复

- 修复单岗位失败或每日额度截止导致全流程提前结束的问题。
- 修复任务启动后修改发送设置不生效的问题。
- 修复部分发送结果无法正确验证、失败任务页面残留和停止响应不及时的问题。

### 安全与兼容性

- 验证码、限流、账号拦截或连续系统错误仍会安全暂停。
- 不需要迁移原有配置、简历、岗位或投递记录。

### 贡献者致谢

- [@yukinoshi](https://github.com/yukinoshi)：提交 [#25](https://github.com/powerycy/BossHunter/pull/25)，贡献多 AI 服务兼容与 Thinking 参数等改进思路。
- [@elowenzhouyb-source](https://github.com/elowenzhouyb-source)：提交 [#27](https://github.com/powerycy/BossHunter/pull/27)，贡献 AI 评分、招呼语与发送可靠性等改进思路。

## 更新说明写作规则

- 优先描述用户获得的收益，不堆叠内部实现细节。
- 明确区分新功能、体验优化、问题修复和需要用户操作的变更。
- 每次发布或重要更新都补充日期、版本号、类型与更新内容。
- 如果存在不兼容变更，单独标注“需要操作”，并写清升级步骤。
