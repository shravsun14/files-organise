import base64
import os
from pathlib import Path
from typing import Dict, Any, Optional
import config


class ContentExtractor:
    """Safely extracts context, text snippets, image bytes, or metadata from files."""

    @staticmethod
    def extract(item: Dict[str, Any]) -> Dict[str, Any]:
        """
        Main extraction entry point.
        Returns a dict with:
        - extraction_type: 'document' | 'image' | 'binary' | 'project' | 'oversized' | 'error'
        - content_snippet: str
        - image_base64: Optional[str]
        - summary: str
        """
        file_path = Path(item["path"])

        # 1. Project Directory Handling
        if item.get("is_project"):
            return ContentExtractor._extract_project(file_path, item)

        # 2. Oversized Failsafe
        if item.get("oversized") or (file_path.exists() and file_path.stat().st_size > config.MAX_FILE_SIZE_BYTES):
            return {
                "extraction_type": "oversized",
                "content_snippet": "",
                "image_base64": None,
                "summary": f"File exceeds 50MB limit ({item.get('size_human', 'Oversized')}). Filename and metadata only."
            }

        if not file_path.exists():
            return {
                "extraction_type": "error",
                "content_snippet": "",
                "image_base64": None,
                "summary": "File does not exist on disk."
            }

        ext = file_path.suffix.lower()

        # 3. Image handling (for multimodal vision model)
        if ext in config.IMAGE_EXTENSIONS:
            return ContentExtractor._extract_image(file_path)

        # 4. Document handling (PDF, DOCX, TXT, etc.)
        if ext == ".pdf":
            return ContentExtractor._extract_pdf(file_path)
        elif ext == ".docx":
            return ContentExtractor._extract_docx(file_path)
        elif ext in config.DOCUMENT_EXTENSIONS or ext in config.CODE_EXTENSIONS:
            return ContentExtractor._extract_plain_text(file_path)

        # 5. Binaries / Audio / Video / Archives
        return {
            "extraction_type": "binary",
            "content_snippet": "",
            "image_base64": None,
            "summary": f"Binary/Media file ({ext}). Parent: '{item.get('parent_rel', '')}', Size: {item.get('size_human')}."
        }

    @staticmethod
    def _extract_project(dir_path: Path, item: Dict[str, Any]) -> Dict[str, Any]:
        """Summarize project root without touching internal structure."""
        key_files = []
        readme_snippet = ""
        try:
            entries = os.listdir(dir_path)
            # Find key descriptor files
            for e in entries[:30]:
                if not e.startswith("."):
                    key_files.append(e)
                if e.lower() in ("readme.md", "readme.txt", "readme"):
                    readme_file = dir_path / e
                    try:
                        readme_snippet = readme_file.read_text(encoding="utf-8", errors="ignore")[:config.MAX_TEXT_EXTRACT_CHARS]
                    except Exception:
                        pass
        except Exception as ex:
            return {
                "extraction_type": "project",
                "content_snippet": "",
                "image_base64": None,
                "summary": f"Project folder: {dir_path.name}. Reason: {item.get('project_reason', 'Unknown')} (Read error: {ex})"
            }

        snippet = f"Project Reason: {item.get('project_reason')}\nKey entries: {', '.join(key_files[:15])}"
        if readme_snippet:
            snippet += f"\n\n--- README Excerpt ---\n{readme_snippet}"

        return {
            "extraction_type": "project",
            "content_snippet": snippet[:config.MAX_TEXT_EXTRACT_CHARS],
            "image_base64": None,
            "summary": f"Top-Level Project: {item.get('file_count', 0)} files inside. ({item.get('project_reason')})"
        }

    @staticmethod
    def _extract_image(file_path: Path) -> Dict[str, Any]:
        """Encode image to base64 for Ollama vision models."""
        try:
            with open(file_path, "rb") as f:
                raw_bytes = f.read()
            b64_str = base64.b64encode(raw_bytes).decode("utf-8")
            return {
                "extraction_type": "image",
                "content_snippet": f"[Image file: {file_path.name}, {len(raw_bytes)} bytes]",
                "image_base64": b64_str,
                "summary": f"Image file ready for multimodal inspection ({file_path.suffix.upper()})."
            }
        except Exception as ex:
            return {
                "extraction_type": "error",
                "content_snippet": "",
                "image_base64": None,
                "summary": f"Failed to read image: {str(ex)}"
            }

    @staticmethod
    def _extract_pdf(file_path: Path) -> Dict[str, Any]:
        """Extract text from PDF up to limit."""
        text_content = ""
        # Try pdfplumber
        try:
            import pdfplumber
            with pdfplumber.open(file_path) as pdf:
                for page in pdf.pages[:5]:  # First few pages
                    txt = page.extract_text()
                    if txt:
                        text_content += txt + "\n"
                    if len(text_content) >= config.MAX_TEXT_EXTRACT_CHARS:
                        break
        except Exception:
            # Fallback to pypdf if installed
            try:
                import pypdf
                reader = pypdf.PdfReader(str(file_path))
                for page in reader.pages[:5]:
                    txt = page.extract_text()
                    if txt:
                        text_content += txt + "\n"
                    if len(text_content) >= config.MAX_TEXT_EXTRACT_CHARS:
                        break
            except Exception as ex:
                return {
                    "extraction_type": "error",
                    "content_snippet": "",
                    "image_base64": None,
                    "summary": f"PDF parse error: {str(ex)}"
                }

        cleaned = text_content.strip()[:config.MAX_TEXT_EXTRACT_CHARS]
        return {
            "extraction_type": "document",
            "content_snippet": cleaned,
            "image_base64": None,
            "summary": f"PDF document. Extracted {len(cleaned)} characters."
        }

    @staticmethod
    def _extract_docx(file_path: Path) -> Dict[str, Any]:
        """Extract text from DOCX up to limit."""
        try:
            import docx2txt
            text = docx2txt.process(str(file_path))
            cleaned = text.strip()[:config.MAX_TEXT_EXTRACT_CHARS]
            return {
                "extraction_type": "document",
                "content_snippet": cleaned,
                "image_base64": None,
                "summary": f"DOCX document. Extracted {len(cleaned)} characters."
            }
        except Exception as ex:
            return {
                "extraction_type": "error",
                "content_snippet": "",
                "image_base64": None,
                "summary": f"DOCX parse error: {str(ex)}"
            }

    @staticmethod
    def _extract_plain_text(file_path: Path) -> Dict[str, Any]:
        """Extract text from plain text/code files."""
        try:
            for enc in ("utf-8", "latin-1", "cp1252"):
                try:
                    with open(file_path, "r", encoding=enc) as f:
                        text = f.read(config.MAX_TEXT_EXTRACT_CHARS)
                    return {
                        "extraction_type": "document",
                        "content_snippet": text.strip(),
                        "image_base64": None,
                        "summary": f"Text file ({enc}). Extracted {len(text)} characters."
                    }
                except UnicodeDecodeError:
                    continue
            return {
                "extraction_type": "error",
                "content_snippet": "",
                "image_base64": None,
                "summary": "Could not decode text file with standard encodings."
            }
        except Exception as ex:
            return {
                "extraction_type": "error",
                "content_snippet": "",
                "image_base64": None,
                "summary": f"File read error: {str(ex)}"
            }
