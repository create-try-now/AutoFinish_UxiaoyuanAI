
---

# U校园全自动刷课脚本 2026.6

基于 Python 3 的自动化学习工具，支持 U 校园（Unipus）平台的课程任务自动完成。

---

## 项目简介

本项目提供了一套完整的 U 校园刷课解决方案，能够自动登录、遍历课程任务，并依据题型智能提交答案。核心功能包括：

- 自动登录并选择教程
- 基于完成状态精确跳过已学任务
- 客观题（单选、多选、填空、排序、改错等）满分自动提交
- 主观题（简答、讨论）支持 AI 生成答案（标准答案优先）
- 复合题型智能拆解处理
- 口语类、文件上传、出口问卷等独立控制
- 频率控制、AI 连接检测与重试
- 任务完成后输出未完成清单，便于手动补做

---

## 功能特性

- 自动登录：支持手机号登录(部分用户的登录可能是账号？)，自动获取 JWT Token。
- 任务状态检测：通过 courseProgress 接口精确判断每个任务是否已完成（pass=1、pass2=1、perm=1）。
- 题型全覆盖：
  - 客观题：单选、多选、填空、排序、改错、翻译、材料填空等。
  - 主观题：简答题（支持 AI 或标准答案）。
  - 讨论题：可 AI 生成回复，支持检查是否已回复。
  - 口语题：可跳过或空提交。
  - 文件上传：可上传最小占位文件或跳过。
  - 出口问卷：默认空标记提交。
  - 复合题型：自动拆解组合（如多选+上传、基础填空+口语等）。
- AI 集成：
  - 支持任意 OpenAI 兼容 API（本地 Ollama 或远程服务）。
  - 按题型配置独立系统提示词。
  - 调用失败支持自动重试或人工干预。
- 频率控制：每提交 N 次后自动冷却，避免触发风控。
- 详细日志：实时输出处理进度，完成后列出所有未自动完成的任务及完整路径。

---

## 配置说明

所有配置集中在脚本开头的“用户配置”部分，请根据实际情况修改。

### 账号信息

```python   ”“python
ACCOUNT_USERNAME = "你的账号 一般是手机号"
ACCOUNT_PASSWORD = "你的密码"
```

### AI 配置（推荐）

```python   ”“python
AI_ENABLED = True                       # 是否启用 AI
AI_API_URL = "http://localhost:11434/v1/chat/completions"   # API 地址AI_API_URL = "http://localhost:11434/v1/chat/completions"   # API 地址
AI_MODEL = "my-gemma4:latest"          # 模型名称AI_MODEL = "my-gemma4:latest"          # 模型名称
AI_API_KEY = ""                        # 若无需认证留空AI_API_KEY = ""                        # 若无需认证留空
TokenMax = 2500                        # 最大回复 token 数
AI_TIMEOUT = 120                       # 超时（秒）
AI_RETRY_MODE = 3                      # 重试模式：0=跳过，1=无限，2=重试5次，3=暂停询问
```

- 支持本地 Ollama（默认地址）或任何 OpenAI 兼容接口。
- 若 AI 不可用，可关闭 AI_ENABLED 或选择继续运行（主观题将留空）。

### 题型处理开关

| 开关 | 说明 |
|------|------|
| SKIP_SUBJECTIVE | 是否跳过简答题 |
| SUBJECTIVE_ALLOW_EMPTY | 无答案时是否允许空提交 |
| DISCUSSION_AI | 是否用 AI 回复讨论题 |
| DISCUSSION_ALLOW_EMPTY | 无 AI 时是否允许空提交 |
| DISCUSSION_SKIP_CONTENT_SUBMIT_EMPTY | 讨论题仅发送完成信号（不填内容） |
| EXIT_TICKET_ALLOW_EMPTY | 出口问卷空提交 |
| UPLOAD_EMPTY_FILE | 文件上传是否上传空文件（默认 False） |
| SKIP_ORAL_TYPES | 是否跳过所有口语类题型 |
| ORAL_SUBMIT_EMPTY | 口语类是否空提交（仅当不跳过时） |
| SKIP_INVALID | True 时跳过未知题型，False 则尝试提交 |
| COMPOUND_ALLOW_EMPTY | 复合题中不可作答子题是否允许空提交 |

### 频率控制

```python
COOLDOWN_COUNT = 5          # 连续提交多少次后冷却 [平台限制]
COOLDOWN_SECONDS = 120      # 冷却秒数 [安全参数，实际可以更短]
```

---

## 使用方法

### 环境要求

- Python 3.10（推荐），其他版本可能兼容但不保证。
- 安装依赖包：
```bash
pip install requests pyjwt pycryptodome
```
重要：脚本中导入时使用 `from Cryptodome.Cipher import AES`，并非 `Crypto`。安装包名称为 `pycryptodome`，导入名称为 `Cryptodome`（请留意大小写），切勿混淆。
补充: 可以选择 pycryptodomes 的独立包 兼容

### 运行脚本

1. 将上述配置项按需修改。
2. 在终端执行：
```bash   ”“bash
python 配置我运行我.py
```
3. 按提示选择教程序号（默认第一个）。
4. 确认开始后，脚本将自动遍历所有任务。

### 交互说明

- 若 AI 连接失败，会询问是否重试或继续（无 AI）。
- 对于无法自动处理的任务（如未知题型），脚本会跳过并记录。
- 任务异常时，会询问是否继续处理剩余任务。
- 全部完成后，会输出未完成任务的清单（含完整路径和题型）。

---

## 内部结构

### 类 UnipusBot

- login()：登录并获取用户信息。
- select_course()：列出课程，选择教程。
- fetch_structure()：获取课程结构树。
- fetch_task_completion()：缓存所有任务完成状态。
- process_task()：核心逻辑，根据题型分类调用不同处理分支。
- submit()：统一提交接口，内置限流重试。
- get_answer() / get_content()：获取并解密题目或答案。
- build_simple_submit_body() / build_compound_submit_body()：构建提交体。—build_simple_submit_body() / build_compound_submit_body()：

### 题型分类

- objective：标准答案客观题。
- preset：学习模式（纯浏览）。
- oral：口语类（可跳过或空提交）。
- subjective：简答题（AI/标准答案/空提交）。
- discussion：讨论题（AI回复或空标记）。
- exit_ticket：出口问卷（空提交）。
- file_upload：文件上传（上传空文件或跳过）。
- compound：复合题型（自动拆解组合）。
- unknown：未知题型（按 SKIP_INVALID 处理）。

---

## 注意事项

- 请确保网络环境稳定，频繁超时可能导致任务失败。
- AI 服务需自备，若使用 Ollama，请确保模型已下载并运行。
- 切勿在考试或正式测评中使用，本工具仅供学习辅助。
- 可能违反平台使用条款，请自行承担风险。
- 若出现验证码或滑块，研究发现属账号密码输入错误，输入正确基本不会出现。
- 本项目不提供打包版本 

---

## 免责声明

本脚本仅供学习参考，不得用于任何违反法律法规或平台使用条款的行为。使用者应自行承担因使用本工具所产生的全部责任。作者不对任何因使用本脚本造成的后果（包括但不限于账号封禁、法律纠纷等）负责。本脚本包含 AI 代码，虽然经过严格测试，但我们不对学习本项目产生的后果负责。

---

## 反馈与建议

如有问题或改进建议，欢迎提交 Issue 或 Pull Request。但作者不确定是否会继续更新维护，建议您自行 Fork 并提交至其他分支，或根据自身需求进行二次开发。
