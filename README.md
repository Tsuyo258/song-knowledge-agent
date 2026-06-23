# Song Knowledge Agent v2.0

二次元 MAD/PV 随舞剪辑 — 曲目识别知识库 Agent。

## 产品定位

帮助二次元 MAD/PV 剪辑运营者自动完成「曲目识别 → 知识维护 → 曲库扩充」的全链路工作，将原本依赖人工经验的曲名核对，沉淀为一个会自我学习、随订单量增长而越来越准的知识库系统。

**核心价值**：这不是一个调用大模型做分类的工具，而是一个具备记忆、能在真实订单流中持续自我学习的知识库 Agent——其价值不在于某一次匹配有多准，而在于系统表现随使用时间单调变好。

## 项目结构

```
songs_data/
  main.py                  # CLI 主入口（v1 + v2 菜单）
  config.py                # 全局配置（环境变量 + 阈值 + 路径）
  requirements.txt         # Python 依赖
  README.md                # 本文件

  src/
    agent/                 # Agent 层（7 阶段闭环）
      base_agent.py        #   抽象基类（模板方法模式）
      song_matching_agent.py   #   曲名匹配 Agent
      onboarding_agent.py      #   新曲发现 Agent

    tools/                 # Tool 层（5 个标准化工具）
      base_tool.py         #   抽象基类 + ToolResult + 审计包装
      alias_search_tool.py     #   别名检索
      song_search_tool.py      #   曲目检索（精确 → 模糊）
      memory_query_tool.py     #   历史审核上下文查询
      knowledge_write_tool.py  #   知识库写入（需人工批准）
      human_review_tool.py     #   人工审核提交

    memory/                # Memory 层（3 类结构化记忆）
      base_memory.py       #   抽象基类
      alias_memory.py      #   别名记忆（别名 → 标准曲名映射）
      song_knowledge_memory.py  #   曲目知识记忆（曲目元数据 CRUD）
      review_memory.py     #   审核记忆（人工决策历史）
      memory_manager.py    #   Facade 统一入口

    storage/               # 存储层
      database.py          #   SQLite 连接单例（WAL 模式）
      schema.py            #   DDL 定义（6 张表）
      migration.py         #   Excel → SQLite 数据迁移
      audit_logger.py      #   审计日志静态写入器

    ai/                    # AI 层
      client.py            #   Deepseek API 客户端
      prompts.py           #   Prompt 模板集中管理
      response_parser.py   #   JSON 解析 + 校验 + regex 兜底

    review/                # Human-in-the-Loop
      cli_reviewer.py      #   CLI 交互式审核界面

    eval/                  # 评测体系
      metrics.py           #   5 维度指标计算
      tracker.py           #   指标持久化与会话追踪

    # 保留模块（v1 兼容）
    cleaner.py             #   曲名清洗
    matcher.py             #   v1 匹配入口（保留）
    builder.py             #   数据库构建 + SQLite 双写
    merger.py              #   数据去重合并
    versioning.py          #   master 文件备份
    logger.py              #   新增记录日志

  data/
    db/                    # 数据库文件（运行时生成，不入库）
    raw/                   # 原始订单输入
    match_output/          # 匹配结果输出
```

## 快速开始

### 环境要求

- Python 3.13+
- Deepseek API Key

### 安装

```bash
git clone <repo-url>
cd songs_data
pip install -r requirements.txt
```

### 配置

创建 `.env` 文件（参考下方配置表），填入 API Key：

```bash
DEEPSEEK_API_KEY=your_api_key_here
```

### 首次使用

```bash
python main.py
```

1. **迁移数据**（菜单 6）：将现有 Excel 数据导入 SQLite
2. **执行智能匹配**（菜单 3）：使用 SongMatchingAgent 处理订单
3. **审核待定**（菜单 4）：人工确认低置信度匹配
4. **导入新歌**（菜单 5）：将未知曲目录入知识库

## 菜单说明

| 选项 | 功能 | 说明 |
|------|------|------|
| 1 | 构建数据库 | 从 raw/ 加载原始文件，合并至 master.xlsx + SQLite |
| 2 | 执行匹配 (v1) | v1 兼容模式：本地匹配 + AI 兜底 |
| 3 | 执行智能匹配 (v2) | SongMatchingAgent：7 阶段闭环 + 置信度分流 |
| 4 | 审核待定匹配 | Human-in-the-Loop：CLI 交互式 [A/E/R/S/Q] 审核 |
| 5 | 导入新歌 | OnboardingAgent：新曲发现 → 特征推断 → 人工审批 → 入库 |
| 6 | 迁移数据 | Excel → SQLite 一次性迁移 |
| 7 | 查看统计 | Memory 统计 + 审核统计 + 别名增长趋势 |

## Agent 架构

```
Perception（感知） → Planning（规划） → Tool Use（工具调用）
      → Reasoning（推理） → Decision（决策）
      → Memory Update（记忆更新） → Action（执行）
```

### 置信度分流

| 置信度 | 决策 | 动作 |
|--------|------|------|
| ≥ 0.85 | auto_accept | 自动通过，别名自动学习 |
| 0.60 ~ 0.85 | send_to_review | 转 CLI 人工审核 |
| < 0.60 | unknown | 触发 New Song Onboarding Agent |

### Agent Flywheel（增长飞轮）

```
订单 → Agent 识别 → 人工确认 → Memory 更新
       ↑                                  ↓
       └── 识别率提高 ← 别名/知识库增长 ←─┘
```

每次人工确认都被结构化转化为 Memory 条目，下一次同类输入直接本地命中，跳过 API 调用。订单越多，单均成本越低。

## 数据库 Schema

| 表 | 用途 | 对应 Memory |
|----|------|------------|
| `songs` | 曲目知识库（标准名、BV号、BPM、风格等） | Song Knowledge Memory |
| `aliases` | 别名映射（别名 → 标准曲名） | Alias Memory |
| `reviews` | 人工审核记录（原始输入、AI建议、人工决策） | Review Memory |
| `audit_log` | 审计日志（Tool 调用、Agent 阶段、耗时） | — |
| `match_sessions` | 匹配会话（输入文件、统计、时间） | — |
| `eval_metrics` | 评测指标（5 维度，按会话） | — |

## 配置项

所有配置通过 `.env` 文件管理：

| 变量 | 默认值 | 说明 |
|------|--------|------|
| `DEEPSEEK_API_KEY` | — | **必填** |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | API 地址 |
| `DEEPSEEK_MODEL` | `deepseek-chat` | 模型名称 |
| `CONFIDENCE_AUTO` | `0.85` | 自动通过阈值 |
| `CONFIDENCE_REVIEW` | `0.60` | 人工审核阈值 |
| `AI_MAX_CANDIDATES` | `50` | 候选列表截断数 |
| `AI_TEMPERATURE` | `0.2` | LLM 温度参数 |
| `AUDIT_RETENTION_DAYS` | `30` | 审计日志保留天数 |

## 评测体系

| 维度 | 核心指标 | 目标值 |
|------|----------|--------|
| **Accuracy** 准确性 | Top1 匹配准确率 | ≥ 90% |
| **Automation** 自动化 | 自动通过率 | 6 个月内 ≥ 70% |
| **Learning** 学习能力 | Memory Growth（记忆条目增长） | 持续正增长 |
| **Efficiency** 效率 | 单笔订单处理时间 | 从 8 分钟 → 2 分钟 |
| **Business** 业务价值 | 人工耗时下降比例 | ≥ 70% |

## 技术栈

| 层级 | 选型 |
|------|------|
| 语言 | Python 3.13 |
| AI | Deepseek API (OpenAI SDK) |
| 数据库 | SQLite (WAL mode) |
| 数据处理 | pandas / openpyxl |
| 配置 | python-dotenv |
| 剪辑引擎 | FFmpeg（独立子系统，Agent 不接触） |

## 商业化验证

- 已服务付费订单：20+（闲鱼平台）
- 曲目数据库规模：500+ 首
- AI 匹配准确率：≥ 90%（50 条人工标注测试集）

## License

MIT License — 可自由使用、修改、分发。详见 [LICENSE](LICENSE) 文件。

## 联系方式

凪夜 — 1506873209@qq.com
