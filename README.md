# ZOA (Zotero-Obsidian-AI Summary) v1.2.2

### v1.2.2 · Zotero libraries and models

In the **Zotero** pane, click an arrow to expand a branch and click a name to select or deselect it. **Ctrl+F** searches the tree. **Esc** clears the filter without changing your selection. Hover over a name to see its full path.

- Selecting a folder includes its subcollections. Papers in multiple selected folders are processed once.
- Selecting **My Library** or a group name includes unfiled papers from that library. **All libraries** includes personal and group libraries.
- Choose **gemini-helium** in **Settings → Google Gemini → Model Name**. Existing selections are preserved. The deprecated Argon ID maps to Carbon. Check the model’s rates and budget in **API usage** when changing models.

Check the scope and destination on the right, then choose **Run summary**. Follow progress and timestamped messages in **Activity**.

![ZOA workspace with sample data](docs/workspace.png)

### v1.2.0 · Usage and budget

Choose **API usage** to view monthly request and token counts in UTC. Set input and output USD per million tokens for the selected provider and model. Leave the run budget at zero to disable budget checks. Existing profiles start with prices unset. Only new requests are priced.

- The preflight uses UTF-8 bytes plus 128 for input and 4,000 output tokens. This is an estimate. Your provider may charge differently for reasoning, caching, context length or retries.
- With a budget enabled, an attempt without usage information stops further calls. The local `zoa-usage.sqlite` stores settings, counts, status and estimates. It excludes paper contents, titles and credentials.
- Run `ZOA.bat` or `python zoa.py`. Keep `zoa_usage.py` beside `zoa.py`.
- The reader accepts local PDF files up to 80 MB. Multiple attachments fall back to the abstract. Filename fallback requires author, year and complete title in that order. Partial PDF coverage is labeled.
- Existing Zotero summaries are preserved even when local notes are merged or replaced. Check upload errors in the log. Skip does not retry failed uploads.
- Requests set a 4,000-token output limit. The ledger distinguishes explicit request rejection from failures with unknown usage. Verify charges with your provider.

### v1.1 safeguards

- New configurations default to Skip. Existing preferences remain unchanged. Filename collisions use an item-key suffix for unrelated notes.
- Overwrite and Merge save a copy in `.zoa-backups`. Overwrite still replaces the whole note. Use Skip or Merge for personal annotations. Edits made during analysis block the save.
- Filename fallback requires a unique author, year and full title match. Ambiguous matches fall back to the abstract.
- Each run binds credentials to one provider. Group papers skip personal uploads. Existing tagged AI summaries are kept. Uploads stop if the duplicate check fails.
- Run `python zoa.py` from source. Run `python -m unittest discover -s tests -v` for the offline checks. Release binaries have not been rebuilt.

<p align="center" bgcolor="white">
   <img width="2000" height="1990" alt="zoa icon github readme" src="https://github.com/user-attachments/assets/9b49e4ac-c1cb-44a3-b82c-45a38fde4398" />
</p>

> 한국어 설명서: [README_KOR.md](README_KOR.md)

An automated academic paper summarization pipeline that integrates Zotero, Obsidian, and multiple AI providers. ZOA reads your local Zotero library, extracts PDF content, generates structured AI summaries, and saves them as Markdown notes directly into your Obsidian vault.

## Installation & Setup

Choose one of the two methods below to install and run ZOA.

### 1. Auto-Setup via AI Coding Agent (Claude Code, Antigravity, Cursor, etc.)
1. **Command the Agent**: In your AI agent's chat, paste this repository link and ask it to clone and launch the project:
   > "Please clone and run https://github.com/idlhy0218/ZOA-zotero-obsidian-ai on my system. Do not create a `.env` file or ask for API keys. I will configure the settings directly in the app's GUI Setup Wizard."
2. **Automatic Setup**: The agent will automatically clone the repository, set up an environment, and install all required Python libraries.
3. **GUI Configuration**: Once the agent launches ZOA, the Setup Wizard will appear in the GUI. Enter your API keys and folder paths securely there.

---

### 2. Direct Clone & Manual Setup (Python 3.9+)

1. **Clone Repository**:
   ```bash
   git clone https://github.com/idlhy0218/ZOA-zotero-obsidian-ai.git
   cd ZOA-zotero-obsidian-ai
   ```

2. **Install Dependencies**:
   ```bash
   pip install -r requirements.txt
   ```

3. **Run ZOA**:
   - **Windows**: Double-click **`ZOA.bat`** (or run `python zoa.py` in terminal).
   - **macOS**: Double-click **`ZOA.command`** (or run `./ZOA.command` / `python3 zoa.py` in terminal).

> **Security Note**: All API keys are saved exclusively in your local `.env` file (or `~/.zoa/.env` on macOS) and are never transmitted to any third party.

---

## Features

| Feature                         | Description                                                                                                                       |
| ------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| **Multi-AI Support**            | Google Gemini, Anthropic Claude, OpenAI, DeepSeek — switch providers and models from the Settings panel                           |
| **Collection Picker**           | Search and select multiple Zotero collections in real time                                                                        |
| **Full-Text PDF Summarization** | Automatically matches PDFs by author/year/title; extracts up to N pages (configurable)                                            |
| **Abstract Fallback**           | Falls back to abstract-only mode when no PDF is found                                                                             |
| **Structured Output**           | Every summary is organized into 4 sections: Research Objective, Methodology, Key Results, Keywords                                |
| **Custom AI Prompt**            | Edit the prompt template directly in the Settings panel; placeholders: `{title}`, `{content_source}`, `{keyword_count}`, `{text}` |
| **Obsidian Wikilinks**          | Authors, journals, and tags auto-converted to `[[wikilinks]]`                                                                     |
| **Flexible Filename Formats**   | Choose from 4 naming styles (Classic, Title, Year-Author-Title, Author-Year-Title)                                                |
| **Duplicate Handling**          | Overwrite, Skip, or Merge existing summary notes                                                                                  |
| **Recent Papers Filter**        | Process only papers added/modified within the last N days                                                                         |
| **Zotero Child Note Sync**      | Automatically attach AI summaries as child notes in Zotero via official Web API                                                   |
| **⚙ Settings Panel**            | Gear icon in the top-right — configure all preferences without touching any files                                                 |

---

## Output Markdown Structure

```markdown
---
title: "Paper Title"
authors:
  - Last, First
date: 2026
journal: "Journal Name"
zotero_link: zotero://select/items/0_XXXXXXXX
---

# Paper Title

## Bibliographic Info

- **Authors**: Last, First
- **Journal**: Journal Name
- **Date**: 2026
- **Zotero Link**: [Open in Zotero](zotero://select/items/0_XXXXXXXX)
- **PDF Status**: PDF Found
- **Zotero Tags**: tag1, tag2

## AI Summary (Full PDF Content)

### 1. Research Objective

### 2. Methodology

### 3. Key Results

### 4. Keywords

#Keyword1 #Keyword2 #Keyword3

---

## Original Abstract

> (Original abstract from Zotero)
```

---

## FAQ

**Q. Is Zotmoov required?**  
No. Point the PDF Folder to Zotero's default `storage` folder. ZOA scans recursively and matches PDFs automatically.

**Q. Where is my Zotero database?**  
Leave the field blank in the Setup Wizard. ZOA auto-detects `zotero.sqlite` if Zotero is installed in its default location.

**Q. Will I be charged for API usage?**  
Yes, but it is extremely cheap. For a standard **30-page academic paper (~25,000 tokens)**, the estimated cost per summary using each provider's entry-level model is:
*   **Google Gemini** (`gemini-3.5-flash-lite` / `gemini-4-hydrogen`): **Free** (via Google AI Studio Free Tier) or **~$0.003–$0.01**
*   **DeepSeek** (`deepseek-flash`): **~$0.004** (~5 KRW)
*   **OpenAI** (`gpt-6-luna`): **~$0.004** (~6 KRW)
*   **Anthropic Claude** (`claude-haiku-5-5`): **~$0.005–$0.015** (~10–20 KRW)
*(Calculated as of late 2026. Higher-end flagship models like `claude-opus-5-5`, `gpt-6.2-astra`, or `gemini-4-carbon` cost proportionally more per summary).*

**Q. Are my API keys secure?**  
Yes. All API keys are stored strictly in your local `.env` file (or `~/.zoa/.env` on macOS) on your own machine. They are never transmitted or leaked to any third-party servers.

---

## Bug Reports

**[→ Open an Issue on GitHub](https://github.com/idlhy0218/ZOA-zotero-obsidian-ai/issues)**  
Please include a screenshot and the contents of the **Execution Log** panel.

---

## Major Updates

- **v1.0.4 (2026-11 Update): Latest 2026-11 Models, Pure-Python Gemini REST Client & Reliability Fixes**:
  - **Latest 2026-11 AI Model Lineups**: Updated `PROVIDER_MODELS` across Google Gemini (`gemini-4-carbon`, `gemini-4-neon`, `gemini-4-argon`, `gemini-4-hydrogen`, `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`), Anthropic Claude (`claude-fable-5-2`, `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`, etc.), OpenAI (`gpt-6.2-astra`, `gpt-6.2-sol`, `gpt-6.1-terra`, `gpt-6-luna`, etc.), and DeepSeek (`deepseek-v4-pro`, `deepseek-flash`), with automatic migration for deprecated model IDs.
  - **Zero-SDK Gemini Interactions API v1 Client**: Replaced deprecated `google-generativeai` SDK with a pure-Python `urllib.request` client calling Gemini Interactions API v1 (no external AI SDKs required).
  - **Bug & Consistency Fixes**: Implemented `merge` duplicate mode, respected the `CUSTOM_PROMPT` toggle, fixed Zotero SQLite date parsing (`USE_RECENT`) & URI path escaping, added exact Zotero attachment PDF lookup before filename fallback, prevented `#Keyword` hashtag corruption during wikilinking, guarded UI updates from background threads, and kept AI failures from overwriting notes.

- **v1.0.4: UI/UX Enhancement, Real-Time Progress Card & Zotero Sync Guidance (2026-09-23)**:
  - **Active Configuration Status Badges**: Added intuitive status badge bar in the top header displaying the active AI provider, model, and Zotero sync status at a glance.
  - **Collection Auto-Load & Empty State**: Automatically scans and populates collections on startup when a valid Zotero directory exists, featuring a clean empty-state placeholder card.
  - **Dynamic Real-Time Processing Card**: Integrated live processing feedback in Section 03 tracking current paper title, pipeline stage (Extracting / Prompting / Writing / Syncing), and live count metrics (Saved / Skipped / Remaining).
  - **Zotero Cloud Sync Guidance**: Added clear in-app reminders across execution logs and settings regarding desktop sync shortcut (`Ctrl+Shift+S`) and client restart requirements for cloud-synced child notes.

- **Zotero Web API Child Note Sync, Latest AI Models & ASD-STE100 Prompt Overhaul (2026-09-22)**:
  - **Zotero Child Note Auto-Add**: Automatically attaches generated AI summaries as child notes under corresponding items in Zotero via the official Zotero Web API simultaneously with Obsidian note creation (`Settings` toggle, lightweight zero-dependency standard library implementation).
  - **2026-09 Latest Model Lineups**:
    - **Google Gemini**: Added latest flagships `gemini-3.8-flash` and `gemini-3.7-flash`.
    - **Anthropic Claude**: Added 5th-gen flagships `claude-opus-5-5` and `claude-fable-5-1`.
    - **OpenAI**: Added next-gen flagships `gpt-6-astra`, `gpt-6-sol`, and `gpt-6-luna`.
    - **DeepSeek**: Added official standard high-speed model `deepseek-flash`.
  - **ASD-STE100 Simplified Technical English Prompt Overhaul**:
    - Strict 20–25 words sentence limits, prioritization of active voice and simple tenses, elimination of academic filler and ambiguous noun clusters.
    - Standardized extraction guidelines for Research Objectives, Methodology (treatments, outcomes, identification strategies), and Key Results (effect directions, magnitudes, statistical significance).

- **Latest Model APIs Support (2026-07-23)**: Comprehensive support for newly released AI model APIs across providers:
  - **Google Gemini**: Added `gemini-3.6-flash`, `gemini-3.5-flash`, `gemini-3.5-flash-lite`, `gemini-3.1-pro-preview`, `gemini-3.1-flash-live-preview`, etc.
  - **Anthropic Claude**: Added `claude-fable-5`, `claude-sonnet-5`, `claude-sonnet-4-6`, `claude-haiku-4-5-20251001`.
  - **OpenAI**: Added `gpt-5.6-sol`, `gpt-5.6-terra`, `gpt-5.6-luna`, `gpt-5.5`, `gpt-5.4`, `gpt-5.4-mini`, `gpt-4.5`, `o3`, `o3-pro`, `o4-mini`.
  - **DeepSeek**: Added `deepseek-v4-pro`, `deepseek-v4-flash`.
  - **Balanced Mid-Tier Model Defaults**: Provider switching dynamically selects the middle-power model by default to optimize cost and performance balance.

---

## License

[CC BY-NC 4.0 License](LICENSE) — Copyright (c) 2026 Heeyoung Lee.
