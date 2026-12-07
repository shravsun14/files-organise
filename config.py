import os
from pathlib import Path

# Base Paths
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

# Local AI Configuration (Ollama)
# Designed for 100% offline local execution
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2-vision:latest")
OLLAMA_FALLBACK_MODEL = os.getenv("OLLAMA_FALLBACK_MODEL", "qwen2.5:latest")

# Safeguards & Extraction Limits
MAX_FILE_SIZE_BYTES = 50 * 1024 * 1024  # 50 MB failsafe limit
MAX_TEXT_EXTRACT_CHARS = 8000  # ~2,000 tokens of extracted context
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
DOCUMENT_EXTENSIONS = {".pdf", ".docx", ".doc", ".txt", ".md", ".rtf", ".csv", ".tsv", ".json", ".xml", ".yaml", ".yml"}
CODE_EXTENSIONS = {
    ".py", ".js", ".ts", ".jsx", ".tsx", ".c", ".cpp", ".h", ".hpp",
    ".java", ".go", ".rs", ".swift", ".kt", ".rb", ".php", ".cs",
    ".html", ".css", ".scss", ".sql", ".sh", ".zsh", ".bash"
}

# macOS Hidden & System Files to Quarantine
QUARANTINE_PREFIXES = (".", "._")
QUARANTINE_EXACT_NAMES = {
    ".DS_Store",
    ".localized",
    "Thumbs.db",
    "desktop.ini",
    ".Spotlight-V100",
    ".Trashes",
    ".fseventsd",
    ".TemporaryItems"
}

# Standard Project Markers
PROJECT_MARKERS = {
    "package.json",
    ".git",
    ".pbxproj",
    "Cargo.toml",
    "pyproject.toml",
    "go.mod",
    "pom.xml",
    "CMakeLists.txt",
    "Makefile",
    "requirements.txt",
    "build.gradle",
    "composer.json",
    "Gemfile",
    "Podfile",
    "Package.swift"
}

# Dynamic Dependency Protection Heuristic
# If a folder contains more than this count of code/config files, flag as TOP_LEVEL_PROJECT
CODE_CLUSTER_THRESHOLD = 5

# State persistence files
VIRTUAL_STATE_FILE = BASE_DIR / "virtual_state.json"
ROLLBACK_FILE = BASE_DIR / "rollback.json"
STRUCTURE_FILE = BASE_DIR / "structure_guide.json"
