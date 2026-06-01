# AutoSaveLLM

A Sublime Text plugin that automatically saves untitled buffers with LLM-generated descriptive filenames.

## The Problem

You have dozens of Sublime Text windows, each with multiple unsaved scratch buffers containing notes, code snippets, and ideas. When Sublime crashes or you accidentally close a window, that content is gone.

## The Solution

AutoSaveLLM automatically saves your untitled buffers whenever you switch away from them. It uses the [`llm`](https://llm.datasette.io/) CLI tool to generate meaningful filenames based on the content, so instead of `untitled_103042.txt` you get `gcp_instance_restart_handling.md`.

## How It Works

1. **Trigger**: When you switch away from an untitled buffer (click another app, another tab, etc.)
2. **Detection**: Determines file type from Sublime's syntax setting or content patterns
3. **Naming**: Calls `llm` CLI to generate a 3-5 word descriptive filename (falls back to timestamp if LLM fails)
4. **Save**: Writes to `~/Documents/sublime-autosave/YYYY/MM/`
5. **Retarget + save**: Points the tab at the new file and saves through Sublime, so the buffer is genuinely clean and won't prompt "save changes?" when you close it

## Requirements

- **Sublime Text 4** (uses Python 3.8)
- **[llm CLI](https://llm.datasette.io/)** — installed via Homebrew, pipx, or uv:
  ```bash
  brew install llm          # or: uv tool install llm / pipx install llm
  ```
  The plugin auto-detects `llm` on your `PATH` and in the common install
  locations (`~/.local/bin`, `/opt/homebrew/bin`, `/usr/local/bin`); set
  `llm_path` to override.
- **A model for `llm`.** Either configure a cloud provider
  (`llm keys set openai`, etc.) or — recommended for privacy, since buffer
  content stays on your machine — run a local model with
  [Ollama](https://ollama.com):
  ```bash
  brew install ollama && brew services start ollama
  ollama pull llama3.2:1b
  llm install llm-ollama
  ```
  then set `"llm_model": "llama3.2:1b"`.

## Installation

Clone into your Sublime Text `Packages` directory (find it via
**Sublime Text → Settings → Browse Packages…**). On macOS:
```bash
git clone https://github.com/kenney/sublime-autosave-llm.git \
  "$HOME/Library/Application Support/Sublime Text/Packages/AutoSaveLLM"
```

Restart Sublime Text to load the plugin.

## Configuration

Edit settings via **Preferences → Package Settings → AutoSaveLLM** or directly edit:
```
~/Library/Application Support/Sublime Text/Packages/AutoSaveLLM/AutoSaveLLM.sublime-settings
```

### Options

| Setting | Default | Description |
|---------|---------|-------------|
| `autosave_dir` | `~/Documents/sublime-autosave` | Base directory for saved files (a `YYYY/MM` subfolder is added automatically) |
| `llm_path` | _(auto-detect)_ | Explicit path to the `llm` CLI; leave unset to search `PATH` + common install dirs |
| `llm_timeout` | `30` | Seconds to wait for LLM response (allows for local-model cold starts) |
| `min_content_length` | `20` | Minimum chars to trigger autosave |
| `llm_model` | `null` | Model passed to `llm` (e.g. `llama3.2:1b`, `gpt-4o`); `null` uses llm's configured default |
| `startup_folders` | `[]` | Folders to open (each in its own window) on startup; entries are a path string or `{"path", "folder_exclude_patterns"}` |

## Commands

Available via **Command Palette** (Cmd+Shift+P):

| Command | Description |
|---------|-------------|
| `AutoSaveLLM: Open Autosave Folder` | Opens this month's folder in Finder |
| `AutoSaveLLM: List This Month's Autosaved Files` | Quick panel to browse/open recent saves |

## File Structure

```
~/Documents/sublime-autosave/
├── 2026/
│   ├── 01/
│   │   ├── gcp_instance_restart_handling_08d20a.md
│   │   ├── python_api_client_a3f2b1.py
│   │   └── musical_cats_sound_52ba76.txt
│   └── 02/
│       └── ...
```

Files are named: `{llm_description}_{content_hash}.{ext}`

The 6-char hash suffix ensures uniqueness and enables deduplication (same content won't be saved twice).

## Supported File Types

Detected via Sublime's syntax or content patterns:

- Python (`.py`)
- JavaScript (`.js`)
- TypeScript (`.ts`)
- Go (`.go`)
- Rust (`.rs`)
- Ruby (`.rb`)
- Java (`.java`)
- C++ (`.cpp`)
- HTML (`.html`)
- CSS (`.css`)
- JSON (`.json`)
- YAML (`.yaml`)
- Markdown (`.md`)
- SQL (`.sql`)
- Shell (`.sh`)
- Plain text (`.txt`) - default

## Debugging

Open the Sublime console (`View → Show Console` or `` Ctrl+` ``) to see plugin activity:

```
AutoSaveLLM: Saved gcp_instance_restart_handling_08d20a.md
```

Errors will also appear here if the LLM times out or isn't found.

## License

MIT
