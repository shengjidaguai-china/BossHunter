# BossHunter 配置指南

推荐运行 `bosshunter web`，在 `http://127.0.0.1:8686` 的本地面板完成配置。需要手动编辑时，可复制仓库根目录的 [`config.example.yaml`](../config.example.yaml) 为 `config.yaml`。

面板中填写的 AI API Key 或 Auth Token 会保存在与配置文件同目录的隐藏凭据文件（默认 `.config.credentials.yaml`），并以仅当前用户可读写的权限写入；普通 `config.yaml`、配置下载和浏览器接口都不包含原始凭据。旧版写在 `config.yaml` 中的凭据会在下次启动 BossHunter 时自动迁移。不要分享隐藏凭据文件。

## 核心配置

| 配置段 | 关键字段 | 说明 |
|---|---|---|
| `profile` | `resume_path`, `salary_min/max`, `deal_breakers` | 简历、期望薪资与排除条件 |
| `search` | `keywords`, `cities`, `max_pages` | 默认搜索策略 |
| `platforms` | `boss`, `zhilian`, `51job`, `liepin`, `shixiseng` | 各平台开关与独立搜索条件 |
| `collection` | `daily_search_page_limit`, `risk_pause_*` | 采集额度与风险暂停策略 |
| `scoring` | `threshold`, `max_candidates` | 评分阈值与候选数量 |
| `throttle` | `daily_limit`, `interval_min/max`, `send_windows` | 低频发送策略 |
| `ai` | `service`, `provider`, `model`, `base_url` | AI 服务与接口；凭据由本地面板单独保存 |
| `monitor` | `interval`, `max_resume_sends_per_cycle` | 回复监听设置 |
| `follow_up` | `enabled`, `interval_hours`, `skip_weekends` | 跟进策略 |
| `browser` | `chrome_ports`, `proxy_port` | Chrome 与本地代理连接 |

完整字段、默认值和注释以 [`config.example.yaml`](../config.example.yaml) 为准。

## 平台配置边界

- BOSS 直聘：支持采集、AI 处理，以及人工确认后的低频发送和回复监听。
- 智联招聘：支持只读采集和 AI 处理，不进入自动发送、简历发送或监听。
- 前程无忧 51job：支持只读采集和 AI 处理，不进入自动发送、简历发送或监听。
- 猎聘：支持只读采集和 AI 处理，不进入自动发送、简历发送或监听。

外部只读平台应通过岗位池打开经域名校验的原平台链接，人工投递后再标记“已发送”。

### 实习僧

在 BossHunter 已连接的 Chrome 中登录[实习僧](https://www.shixiseng.com/)并保留标签页。在「配置 → 个人信息」开启「接受实习/管培岗位」，再启用实习僧平台。搜索使用关键词和城市名，例如 `Python` 和 `上海`，也可以填 `全国`。

每组关键词和城市默认读取一页。每页最多检查十个详情，新页面之间至少等待两秒。共享访问预算包含实习僧每日最多二十个搜索页和六十个详情页。遇到验证码、限流、登录失效或页面不匹配时停止。日薪等非月薪保留页面单位，缺失的字段可在岗位池查看原站核对。

详情读取失败时，会保留当前结果页采集范围内已识别的列表岗位。列表降级只使用已读取的标题和原始链接，详情字段标记为未知。已有岗位按来源和岗位 ID 去重，后续采集到详情时补齐未知字段。遇到验证或访问限制后，停止打开任何新页面。

岗位池可按「实习僧」筛选或使用现有评分。点击原始链接可前往实习僧手动投递，投递后回岗位池点「我已发送」。

## AI 服务

配置页可选择 Claude、DeepSeek、豆包或其他 OpenAI 兼容接口：

- Claude / Anthropic：Anthropic Messages，可通过 `ANTHROPIC_API_KEY` 提供 Key。
- DeepSeek：OpenAI Chat Completions，可通过 `DEEPSEEK_API_KEY` 提供 Key。
- 豆包 / 火山方舟：OpenAI Chat Completions，可通过 `ARK_API_KEY` 提供 Key。
- 其他 OpenAI 兼容接口：填写服务商提供的 Base URL 和模型 ID，可通过 `OPENAI_API_KEY` 提供 Key。

不要把真实 Key 写入示例、Issue、聊天或 Git 提交。BossHunter 不读取 Codex、Claude Code、ChatGPT 等工具自身的 OAuth、Cookie 或登录凭证。

保存后运行：

```bash
bosshunter ai-status
```

只有检测通过后再运行完整流程。

## 简历

配置项 `profile.resume_path` 必须指向本人的真实简历。支持 Markdown（`.md`）、Word（`.docx`）和带文字层的 PDF（`.pdf`）；加密、损坏、扫描版或无文字层 PDF 无法直接解析，扫描件应先进行 OCR。旧版二进制 `.doc` 暂不支持。

## 推荐的保守设置

- 保持合理的 `daily_limit` 和随机发送间隔。
- 限定 `send_windows`，避免长时间连续运行。
- 不关闭人工确认。
- 不提高默认访问频率，也不要尝试绕过验证码、登录墙或平台限制。

## BOSS 仅实习筛选

- 在 BOSS 搜索条件中将职位类型单独设为「实习」，并启用 `profile.allow_internship`。
  同时选择全职/兼职时，不会启用「仅实习」拦截；其他平台不受此规则影响。
  若未开启接受实习却选择仅实习，启动时会明确报配置冲突，不打开浏览器或入库。
  即使没有仅实习筛选，BOSS 详情明确为实习且未开启接受实习时，详情后和发送前仍会拦截。
- 采集器同时核对搜索 URL 与页面选中项。若无法确认筛选已生效，会停止该平台本轮采集，
  提示人工核对，不悄悄退回不带筛选的搜索。滚动加载每一批新岗位前会再次做同样的只读核对。
- 列表缺少类型时继续读详情。实习判定看标题与 JD 中明确的职位类型；仅实习筛选已确认生效时，
  BOSS 卡片上的「X天/周」或「X个月」标签会记为 `employment_source=boss_internship_card`，
  作为一条实习证据。该证据只在来源平台为 BOSS 且值精确匹配时生效。
  「校招」「日薪」「有实习经历优先」不单独构成实习证据。标题或 JD 出现全职、兼职，
  或「非实习」「不招实习」「不接受实习」等冲突信号时，岗位仍会被过滤。
- AI 预筛、面板展示和发送前会从数据库重新核对，因此只存在于当次采集内存中的标签不能代替已保存的证据；
  没有该证据的旧岗位仍按原规则拦截。
  原有人工确认、薪资/排除词规则、发送额度、节流、验证码及风险暂停机制保持不变。
- 页面展示独立的职位类型和待核实原因；不修改已有记录中的校招/社招字段。
  `jobs` 表通过幂等迁移新增可空列 `employment_source`。旧行保持 NULL，重复初始化不会重写已有证据或校招/社招字段。
