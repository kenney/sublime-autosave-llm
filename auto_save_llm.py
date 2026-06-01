"""
AutoSaveLLM - Sublime Text Plugin

Automatically saves untitled buffers to a date-organized folder with
LLM-generated descriptive filenames.

When you switch away from an untitled buffer, this plugin:
1. Detects the file type from syntax/content
2. Calls the `llm` CLI to generate a descriptive filename
3. Saves to ~/Documents/sublime-autosave/YYYY-MM-DD/
4. Retargets the buffer so the tab shows the new filename
"""

import sublime
import sublime_plugin
import subprocess
import os
import re
import shutil
import hashlib
from datetime import datetime
from pathlib import Path


# ---------------------------------------------------------------------------
# Configuration helpers
# ---------------------------------------------------------------------------

def get_settings():
    """Load plugin settings from AutoSaveLLM.sublime-settings."""
    return sublime.load_settings("AutoSaveLLM.sublime-settings")


def get_save_dir():
    """
    Build the save directory path: {base_dir}/{YYYY}/{MM}/
    Organizes saves by year then month to keep the folder count manageable.
    """
    settings = get_settings()
    base_dir = settings.get("autosave_dir", "~/Documents/sublime-autosave")
    base_dir = os.path.expanduser(base_dir)
    now = datetime.now()
    return os.path.join(base_dir, now.strftime("%Y"), now.strftime("%m"))


def resolve_llm_path():
    """
    Locate the `llm` CLI in an install-method-agnostic way:

    1. An explicit `llm_path` setting always wins.
    2. Otherwise look on PATH.
    3. Otherwise probe the common install locations (uv/pipx, Homebrew on
       Apple Silicon, Homebrew/manual on Intel).
    4. Fall back to the bare name and let the OS resolve it.

    GUI-launched Sublime often has a minimal PATH, so the explicit probing in
    step 3 matters -- `shutil.which` alone can miss a perfectly good install.
    """
    configured = get_settings().get("llm_path")
    if configured:
        return os.path.expanduser(configured)

    found = shutil.which("llm")
    if found:
        return found

    for candidate in ("~/.local/bin/llm", "/opt/homebrew/bin/llm",
                      "/usr/local/bin/llm"):
        path = os.path.expanduser(candidate)
        if os.path.exists(path):
            return path

    return "llm"


# ---------------------------------------------------------------------------
# File type detection
# ---------------------------------------------------------------------------

# Map syntax names to file extensions
SYNTAX_MAP = {
    "python": ".py",
    "javascript": ".js",
    "typescript": ".ts",
    "json": ".json",
    "html": ".html",
    "css": ".css",
    "markdown": ".md",
    "yaml": ".yaml",
    "shell": ".sh",
    "bash": ".sh",
    "ruby": ".rb",
    "go": ".go",
    "rust": ".rs",
    "java": ".java",
    "c++": ".cpp",
    "sql": ".sql",
}

# Regex patterns to detect file type from content (used as fallback)
CONTENT_PATTERNS = [
    (r"^(def |import |from .+ import |class \w+:)", ".py"),
    (r"^(function |const |let |var |=>|export )", ".js"),
    (r"^(package |func |import \"|type \w+ struct)", ".go"),
    (r"^(use |fn |let mut |impl |struct \w+ \{)", ".rs"),
    (r"^#{1,6}\s|\*\*.*\*\*|\[.*\]\(.*\)", ".md"),
    (r"^<(!DOCTYPE|html|head|body|div)", ".html"),
    (r"^\{[\s\n]*\"", ".json"),
    (r"^(SELECT|INSERT|UPDATE|DELETE|CREATE|ALTER)\s", ".sql"),
    (r"^#!.*\b(bash|sh|zsh)\b", ".sh"),
]


def detect_extension(content, view):
    """
    Detect appropriate file extension using two strategies:
    1. Check Sublime's syntax setting for the view
    2. Fall back to regex pattern matching on content
    """
    # Strategy 1: Use Sublime's syntax detection
    syntax = view.settings().get("syntax", "").lower()
    for key, ext in SYNTAX_MAP.items():
        if key in syntax:
            return ext

    # Strategy 2: Pattern match against content
    first_lines = content[:1000]
    for pattern, ext in CONTENT_PATTERNS:
        if re.search(pattern, first_lines, re.MULTILINE | re.IGNORECASE):
            return ext

    return ".txt"


# ---------------------------------------------------------------------------
# Filename generation
# ---------------------------------------------------------------------------

def generate_llm_filename(content):
    """
    Use the `llm` CLI tool to generate a descriptive filename.

    Sends the first 500 chars of content to the LLM with a system prompt
    asking for a short, descriptive filename. Falls back to None if the
    LLM times out or fails.
    """
    settings = get_settings()
    timeout = settings.get("llm_timeout", 5)
    llm_model = settings.get("llm_model", None)
    llm_path = resolve_llm_path()

    # Extract first chunk for context (avoid sending huge content)
    first_chunk = content[:500].strip()
    if not first_chunk:
        return None

    system_prompt = (
        "Generate a short filename (3-5 words, lowercase, use underscores, "
        "no extension). Output ONLY the filename, nothing else."
    )

    try:
        # Build command: llm -s "system prompt" "content"
        cmd = [llm_path, "-s", system_prompt, first_chunk]
        if llm_model:
            cmd.extend(["-m", llm_model])

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout
        )

        if result.returncode == 0 and result.stdout.strip():
            filename = result.stdout.strip().lower()
            # Sanitize: keep only alphanumeric and underscores
            filename = re.sub(r"[^a-z0-9_]", "_", filename)
            filename = re.sub(r"_+", "_", filename)
            filename = filename.strip("_")[:50]
            if filename:
                return filename

    except subprocess.TimeoutExpired:
        print("AutoSaveLLM: LLM timed out, using fallback")
    except FileNotFoundError:
        print("AutoSaveLLM: llm CLI not found")
    except Exception as e:
        print(f"AutoSaveLLM: LLM error: {e}")

    return None


def generate_fallback_filename():
    """Generate a timestamp-based filename when LLM is unavailable."""
    return datetime.now().strftime("untitled_%H%M%S")


def content_hash(content):
    """
    Generate a short hash of content for:
    - Deduplication (don't re-save unchanged content)
    - Filename uniqueness (prevents collisions)
    """
    return hashlib.md5(content.encode()).hexdigest()[:6]


# ---------------------------------------------------------------------------
# Main event listener
# ---------------------------------------------------------------------------

class AutoSaveLLMListener(sublime_plugin.EventListener):
    """
    Listens for view deactivation events and auto-saves untitled buffers.

    Uses on_deactivated_async to run in background thread, preventing
    any UI blocking while the LLM generates filenames.
    """

    # Track saved content to avoid re-saving unchanged buffers
    # Maps buffer_id -> content_hash
    saved_content = {}

    def on_deactivated_async(self, view):
        """Called asynchronously when a view loses focus."""

        # Only process untitled buffers (no file_name means unsaved)
        if view.file_name() is not None:
            return

        # Skip empty buffers
        if view.size() == 0:
            return

        # Skip tiny content (likely accidental keystrokes)
        settings = get_settings()
        min_length = settings.get("min_content_length", 20)
        if view.size() < min_length:
            return

        # Get buffer content
        content = view.substr(sublime.Region(0, view.size()))
        current_hash = content_hash(content)
        buffer_id = view.buffer_id()

        # Skip if content hasn't changed since last save
        if self.saved_content.get(buffer_id) == current_hash:
            return

        # Create dated save directory
        save_dir = get_save_dir()
        os.makedirs(save_dir, exist_ok=True)

        # Detect file extension and generate filename
        ext = detect_extension(content, view)
        llm_name = generate_llm_filename(content)
        base_name = llm_name if llm_name else generate_fallback_filename()

        # Build filepath with hash suffix for uniqueness
        filename = f"{base_name}_{current_hash}{ext}"
        filepath = os.path.join(save_dir, filename)

        # Handle unlikely collision
        counter = 1
        while os.path.exists(filepath):
            filename = f"{base_name}_{current_hash}_{counter}{ext}"
            filepath = os.path.join(save_dir, filename)
            counter += 1

        # Save and retarget
        try:
            # Write once so the file exists on disk immediately (crash safety).
            with open(filepath, "w", encoding="utf-8") as f:
                f.write(content)

            self.saved_content[buffer_id] = current_hash

            # retarget() only changes the buffer's target path; it does NOT
            # clear the dirty flag, and the open().write() above happens behind
            # Sublime's back. So we must save *through* Sublime to mark the
            # buffer clean -- otherwise closing the window prompts to save.
            # View commands must run on the main thread (we're in an async
            # callback), so hop over with set_timeout.
            def finalize():
                view.retarget(filepath)
                view.run_command("save")  # clears is_dirty(), no dialog
                view.window().status_message(f"AutoSaved: {filename}")
                print(f"AutoSaveLLM: Saved {filename}")

            sublime.set_timeout(finalize, 0)

        except Exception as e:
            print(f"AutoSaveLLM: Failed to save: {e}")


# ---------------------------------------------------------------------------
# Utility commands (available via Command Palette)
# ---------------------------------------------------------------------------

class AutoSaveLlmOpenFolderCommand(sublime_plugin.WindowCommand):
    """Open today's autosave folder in Finder."""

    def run(self):
        save_dir = get_save_dir()
        if os.path.exists(save_dir):
            subprocess.run(["open", save_dir])
        else:
            base_dir = os.path.dirname(save_dir)
            if os.path.exists(base_dir):
                subprocess.run(["open", base_dir])
            else:
                sublime.error_message(
                    f"AutoSave folder doesn't exist yet:\n{save_dir}"
                )


class AutoSaveLlmListFilesCommand(sublime_plugin.WindowCommand):
    """Show quick panel to open recent autosaved files from this month."""

    def run(self):
        save_dir = get_save_dir()
        if not os.path.exists(save_dir):
            sublime.status_message("No autosaved files for this month")
            return

        # List files sorted by modification time (newest first)
        files = []
        for f in sorted(
            Path(save_dir).iterdir(),
            key=lambda x: x.stat().st_mtime,
            reverse=True
        ):
            if f.is_file():
                files.append(str(f))

        if not files:
            sublime.status_message("No autosaved files for this month")
            return

        display_names = [os.path.basename(f) for f in files]

        def on_select(index):
            if index >= 0:
                self.window.open_file(files[index])

        self.window.show_quick_panel(display_names, on_select)


# ---------------------------------------------------------------------------
# Startup: ensure configured folders are each open in their own window
# ---------------------------------------------------------------------------

def _find_empty_window():
    """Return a window with no folders and only a blank, unsaved scratch view,
    so we can reuse Sublime's default startup window instead of leaving it
    stranded next to the ones we open."""
    for window in sublime.windows():
        if window.folders():
            continue
        views = window.views()
        if not views:
            return window
        if (len(views) == 1 and views[0].size() == 0
                and views[0].file_name() is None
                and not views[0].is_dirty()):
            return window
    return None


def plugin_loaded():
    """
    On startup, ensure each folder in the `startup_folders` setting is open in
    its own window (shown as a sidebar tree).

    Idempotent: any folder already open (e.g. restored by hot_exit) is skipped,
    so this never spawns duplicates or fights session restore. Each entry may be
    a bare path string or {"path": ..., "folder_exclude_patterns": [...]}.
    """
    settings = get_settings()
    entries = settings.get("startup_folders", [])
    if not entries:
        return

    def to_spec(entry):
        spec = {"path": entry} if isinstance(entry, str) else dict(entry)
        spec["path"] = os.path.expanduser(spec["path"])
        return spec

    specs = [to_spec(e) for e in entries]

    def ensure_windows():
        # Folders already open across all windows.
        open_folders = set()
        for window in sublime.windows():
            for folder in window.folders():
                open_folders.add(os.path.normpath(folder))

        for spec in specs:
            norm = os.path.normpath(spec["path"])
            if norm in open_folders:
                continue  # already open (e.g. hot_exit restored it)

            os.makedirs(spec["path"], exist_ok=True)

            # Reuse the blank startup window for the first folder, else open
            # a fresh window.
            window = _find_empty_window()
            if window is None:
                sublime.run_command("new_window")
                window = sublime.active_window()
            window.set_project_data({"folders": [spec]})
            open_folders.add(norm)

    # Defer so Sublime finishes restoring session windows before we check,
    # otherwise we could race hot_exit and open duplicates.
    sublime.set_timeout(ensure_windows, 1500)
