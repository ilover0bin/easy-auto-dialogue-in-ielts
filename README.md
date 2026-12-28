# Easy Auto-Dialogue in IELTS (v2.0)

全天候本地部署的 AI 雅思口语对练与日常英文闲聊桌面智能体（**Easy Auto-Dialogue in IELTS**）。支持封装为独立 Windows `.exe` 托盘后台程序、开机自启动、自定义全局快捷键一键唤起日常闲聊、开源雅思口语语料库、自定义数据存放位置，以及按日期分组的对话回放与每轮 **Band 8.0+ 最佳答案** 对照。

## 核心亮点

1. **开源雅思口语语料库**：
   - 内置 `app/data/ielts_corpus.json`（20 大类高频话题、216 道真题与高分地道搭配，兼容 Hugging Face `qwertyuiopasdfg/IELTs-Speaking-answer` 与 GitHub 开源雅思题库格式）。
   - 支持在设置页上传本地 `.json` / `.jsonl` 开源语料，或粘贴 GitHub Raw / Hugging Face 链接一键同步。
2. **Windows 独立 `.exe` + 系统托盘 + 开机自启动**：
   - 运行 `python build_exe.py` 即可生成单文件 `dist/EasyAutoDialogueIELTS.exe`（无黑框静默运行）。
   - 托盘右键菜单与网页设置页均支持一键开关 **「开机自启动」**（写入当前用户 `HKCU\...\Run`，无需管理员权限）。
3. **全局快捷键触发「日常闲聊陪伴模式」**：
   - 默认全局快捷键 **`Ctrl + Alt + Space`**（可在设置页自定义为 `Alt+Q`、`Ctrl+Shift+Y`、`F9` 等并实时热生效）。
   - 在任何软件界面按下后立刻弹出轻量化独立小窗（`/?casual=1`），AI 会结合当前时段主动用自然英文问候（如 *"What are you up to right now?"*、*"How's your mood today?"*），随时随地练口语。
4. **自定义数据存放位置与一键安全迁移**：
   - 默认数据存放在 `%LOCALAPPDATA%\EasyAutoDialogueIELTS`（开发模式为 `./data`），可在设置页选择任意磁盘路径（如 `D:\IELTS_Data`）并自动将现有 SQLite 对话记录、词汇本与自定义语料安全迁移过去。
5. **按日期分组对话回放 + 最佳答案结果**：
   - 专属 **「🔁 对话回放」** 页面，自动按日期列出今天及历史每一天的对话内容，每轮清晰展示「考官/助手提问 → 你的原话 → 🏆 最佳答案（Best Answer）」，支持一键顺序语音回放与 0.85x / 1.0x / 1.15x 跟读。

---

## 快速使用

### 方式一：直接运行 Windows EXE（推荐）
双击运行 `dist\EasyAutoDialogueIELTS.exe`：
- 程序会在右下角系统托盘静默运行并自动打开 `http://127.0.0.1:8765`。
- 右键托盘图标可一键开启 **「🚀 开机自启动」**、随时唤起 **「💬 立即日常闲聊」** 或打开 **「🔁 今日对话回放」**。
- 在任意窗口按下 **`Ctrl + Alt + Space`** 即可弹出日常英文闲聊小窗。

### 方式二：从源码运行 / 打包 EXE
```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
# 开发运行
.venv\Scripts\python.exe desktop\tray_app.py
# 或打包为单文件 Windows EXE（产物位于 dist\EasyAutoDialogueIELTS.exe）
.venv\Scripts\python.exe build_exe.py
```

### 方式三：运行自动化测试
```powershell
.venv\Scripts\python.exe -m pytest -v
```

### 方式四：Docker 部署
```bash
cp .env.example .env
# 编辑 .env 填入 LLM_API_KEY 与可选 ACCESS_TOKEN
docker compose up -d
```

---

## 配置说明
复制 `.env.example` 为 `.env` 填入 API Key（支持 **OpenAI / DeepSeek / 通义千问 DashScope / 硅基流动 SiliconFlow / OpenRouter / 本地 Ollama**），或启动后直接在网页 **「⚙️ API 与设置」** 中图形化配置。未配置 API Key 时自动进入离线 Demo 模式。

