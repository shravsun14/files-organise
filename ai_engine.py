import hashlib
import json
import logging
import re
from typing import Dict, Any, List, Optional
import httpx
import config

logger = logging.getLogger("ai_engine")


class LocalAIEngine:
    """Interfaces with local Ollama instance for 100% offline intelligence."""

    def __init__(self, base_url: str = config.OLLAMA_BASE_URL, model: str = config.OLLAMA_MODEL):
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.fallback_model = config.OLLAMA_FALLBACK_MODEL
        # In-memory response cache: (cache_key) -> response dict
        self._cache: Dict[str, Dict[str, Any]] = {}

    async def check_health(self) -> Dict[str, Any]:
        """Check if local Ollama daemon is reachable and list downloaded models."""
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                res = await client.get(f"{self.base_url}/api/tags")
                if res.status_code == 200:
                    data = res.json()
                    models = [m.get("name") for m in data.get("models", [])]
                    return {
                        "online": True,
                        "models": models,
                        "selected_model": self.model,
                        "model_ready": any(self.model in m for m in models)
                    }
        except Exception as e:
            logger.warning(f"Ollama connection check failed: {e}")

        return {
            "online": False,
            "models": [],
            "selected_model": self.model,
            "model_ready": False,
            "error": "Ollama server is not running or unreachable at " + self.base_url
        }

    @staticmethod
    def find_best_category_match(parent_rel: str, structure_guide: Dict[str, List[str]]) -> Optional[str]:
        """
        Generic, domain-agnostic matcher between an item's original relative directory
        and the available macro categories / sub-folders.
        Uses token containment and Jaccard overlap to find obvious matches.
        Example: 'Music Grade 1' directly matches 'Grade 1'.
        """
        if not parent_rel or not isinstance(structure_guide, dict):
            return None

        clean_parent = re.sub(r"[^A-Za-z0-9\s]", " ", parent_rel).lower()
        parent_tokens = set(clean_parent.split())
        if not parent_tokens:
            return None

        candidates = []
        for cat, subs in structure_guide.items():
            if not cat or cat.lower() == "general":
                continue
            candidates.append(cat)
            for sub in (subs or []):
                if sub and sub.lower() != "general":
                    candidates.append(f"{cat}/{sub}")

        best_cand = None
        best_score = 0.0

        for cand in candidates:
            clean_cand = re.sub(r"[^A-Za-z0-9\s]", " ", cand).lower()
            cand_tokens = set(clean_cand.split())
            if not cand_tokens:
                continue

            # 1. Exact match
            if clean_parent.strip() == clean_cand.strip():
                return cand

            # 2. Subset match: all words of the category appear in original folder
            # e.g. {'music', 'grade', '1'}.issubset({'music', 'grade', '1', 'theory'})
            if cand_tokens.issubset(parent_tokens):
                score = 0.85 + (len(cand_tokens) * 0.03)
                if score > best_score:
                    best_score = score
                    best_cand = cand
                continue

            # 3. Reverse subset: all words of original folder appear in category
            if parent_tokens.issubset(cand_tokens):
                score = 0.80 + (len(parent_tokens) * 0.03)
                if score > best_score:
                    best_score = score
                    best_cand = cand
                continue

            # 4. Token overlap
            inter = parent_tokens.intersection(cand_tokens)
            if inter:
                jaccard = len(inter) / len(parent_tokens.union(cand_tokens))
                if jaccard > 0.4 and jaccard > best_score:
                    best_score = jaccard
                    best_cand = cand

        return best_cand if best_score >= 0.5 else None

    @staticmethod
    def align_series_filename(suggested_name: str, approved_names: List[str]) -> str:
        """
        Enforces naming pattern consistency across series/related files.
        If an approved file like 'Keyboard Lesson Part 1.mp4' exists,
        and the AI outputs 'Part 2 keyboard lesson.mp4',
        this aligns the word order to 'Keyboard Lesson Part 2.mp4'.
        """
        if not approved_names or not suggested_name:
            return suggested_name

        sugg_ext = Path(suggested_name).suffix
        sugg_stem = Path(suggested_name).stem

        # 1. Prefer explicit series keyword markers: 'Part 2', 'Track 03', 'Ep 1', etc.
        keyword_pattern = r"\b(?:part|pt|episode|ep|track|vol|volume|chapter|no|number|lesson|section)\s*\d+\b"
        sugg_match = re.search(keyword_pattern, sugg_stem, flags=re.IGNORECASE)

        # 2. Fallback to trailing number: e.g. 'Photo 02', 'File 3'
        if not sugg_match:
            sugg_match = re.search(r"\b\d+\b(?=[^\d]*$)", sugg_stem)

        if not sugg_match:
            return suggested_name

        sugg_marker_text = sugg_match.group(0).strip()
        sugg_marker_title = sugg_marker_text.title()

        sugg_words = set(re.sub(r"[^A-Za-z0-9\s]", " ", sugg_stem[:sugg_match.start()] + sugg_stem[sugg_match.end():]).lower().split())

        for app_name in approved_names:
            app_stem = Path(app_name).stem
            app_match = re.search(keyword_pattern, app_stem, flags=re.IGNORECASE)
            if not app_match:
                app_match = re.search(r"\b\d+\b(?=[^\d]*$)", app_stem)
            if not app_match:
                continue

            app_words = set(re.sub(r"[^A-Za-z0-9\s]", " ", app_stem[:app_match.start()] + app_stem[app_match.end():]).lower().split())

            if sugg_words and app_words:
                overlap = len(sugg_words.intersection(app_words)) / max(len(sugg_words), len(app_words))
                if overlap >= 0.7:
                    aligned_stem = app_stem[:app_match.start()] + sugg_marker_title + app_stem[app_match.end():]
                    aligned_stem = re.sub(r"\s+", " ", aligned_stem).strip()
                    return f"{aligned_stem}{sugg_ext}"

        return suggested_name

    @staticmethod
    def build_virtual_context(
        staged_items: Optional[Dict[str, Any]],
        current_item: Optional[Dict[str, Any]] = None,
        max_examples: int = 15
    ) -> str:
        """
        Builds a few-shot context block showing the AI actual approved filenames and folders,
        prioritizing items relevant to the file currently being processed.
        """
        if not staged_items:
            return ""

        approved = [
            v for v in staged_items.values()
            if isinstance(v, dict) and v.get("status") == "approved"
        ]
        if not approved:
            return ""

        curr_ext = current_item.get("extension", "").lower() if current_item else ""
        curr_folder = current_item.get("parent_rel", "").lower() if current_item else ""
        curr_stem = re.sub(r"[^A-Za-z0-9]", " ", current_item.get("name", "")).lower().split() if current_item else []

        scored = []
        for it in approved:
            score = 0
            name = it.get("final_name", "")
            orig_name = it.get("original_name", "")
            ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""

            if curr_ext and ext == curr_ext:
                score += 3
            if curr_folder and it.get("rel_path", "").lower().startswith(curr_folder):
                score += 4
            item_stem = re.sub(r"[^A-Za-z0-9]", " ", orig_name).lower().split()
            if curr_stem and any(t in curr_stem for t in item_stem if len(t) > 2):
                score += 5

            scored.append((score, it))

        scored.sort(key=lambda x: (x[0], x[1].get("updated_at", 0)), reverse=True)
        top_items = [it for _, it in scored[:max_examples]]

        lines = [
            "User's Approved Naming & Folder Decisions (MANDATORY: follow established patterns strictly):"
        ]
        for it in top_items:
            orig = it.get("original_name")
            final = it.get("final_name")
            dest = it.get("clean_folder") or "Root"
            lines.append(f"  • Original: '{orig}' ➔ Approved Name: '{final}' [Folder: {dest}]")

        return "\n".join(lines)

    async def suggest_macro_categories(self, tree_summary: str, existing_dirs: Optional[List[str]] = None) -> List[str]:
        """
        Step 2.1: Suggest top-level categories, taking cues from existing directory names.
        """
        existing_dirs = existing_dirs or []

        scan_context = ""
        if existing_dirs:
            existing_str = ", ".join(f'"{d}"' for d in existing_dirs[:20])
            scan_context = (
                f"\nExisting directories already here: [{existing_str}]\n"
                "Consider keeping or adapting them if they already represent a logical structure.\n"
            )

        file_lines = [l for l in tree_summary.splitlines() if l.startswith("[FILE]")]
        focus_note = ""
        if 0 < len(file_lines) < 60:
            focus_note = (
                "\nThis is a FOCUSED subfolder scan. Suggest domain-specific categories "
                "meaningful to these specific files — NOT generic ones like 'Personal' or 'Taxes'.\n"
            )

        prompt = (
            "You are an expert file organizer. Suggest 3 to 8 Title Case folder categories for these files.\n"
            f"{scan_context}{focus_note}"
            f"Files:\n{tree_summary}\n\n"
            'Respond ONLY with a JSON array of strings, e.g. ["Sheet Music", "Practice Tests", "Recordings"]'
        )

        response_text = await self._query_llm(prompt=prompt, force_text_model=True)
        return self._parse_json_list(
            response_text,
            fallback=["Music", "Documents", "Projects", "Archives", "Miscellaneous"]
        )

    async def suggest_subfolders(
        self,
        top_category: str,
        file_samples: List[str],
        existing_subfolders: Optional[List[str]] = None
    ) -> List[str]:
        """Step 2.3: Suggest sub-folders for a category, taking cues from existing ones."""
        samples_text = "\n".join(file_samples[:20])
        existing_subfolders = existing_subfolders or []

        existing_note = ""
        if existing_subfolders:
            existing_str = ", ".join(f'"{s}"' for s in existing_subfolders[:10])
            existing_note = f"Existing sub-folders: [{existing_str}] — reuse or refine if appropriate.\n"

        prompt = (
            f"Suggest 3 to 6 logical Title Case sub-folders for the category '{top_category}'.\n"
            f"{existing_note}"
            f"Sample files:\n{samples_text}\n\n"
            'Respond ONLY with a JSON array of strings, e.g. ["Grade 1", "Grade 2", "Exercises"]'
        )

        response_text = await self._query_llm(prompt=prompt, force_text_model=True)
        return self._parse_json_list(response_text, fallback=["General", "Archive"])

    async def analyze_and_suggest_file(
        self,
        item: Dict[str, Any],
        extraction: Dict[str, Any],
        structure_guide: Dict[str, List[str]],
        staged_items: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Step 3: Analyze item content and suggest Title Case filename + destination folder.
        """
        staged_items = staged_items or {}
        filename = item.get("name", "")
        extension = item.get("extension", "")
        file_size = item.get("size_human", "")
        parent_rel = item.get("parent_rel", "") or ""

        has_image = bool(extraction.get("image_base64"))
        content_snippet = (extraction.get("content_snippet", "") or "")[:1000]

        # In-memory session cache hit
        cache_key = hashlib.md5(f"{item.get('path','')}{content_snippet[:200]}".encode()).hexdigest()
        if cache_key in self._cache:
            return self._cache[cache_key]

        # Virtual context learned from user approvals (prioritizes related series / folder items)
        virtual_ctx = self.build_virtual_context(staged_items, current_item=item)

        # Detect direct semantic match between original parent path and available categories
        folder_match_hint = self.find_best_category_match(parent_rel, structure_guide)

        # Structure guide description without 'General' boilerplate
        structure_lines = []
        if isinstance(structure_guide, dict):
            for cat, subs in structure_guide.items():
                real_subs = [s for s in subs if s and s.lower() != "general"]
                if real_subs:
                    structure_lines.append(f"  • {cat} (sub-folders: {', '.join(real_subs)})")
                else:
                    structure_lines.append(f"  • {cat}")
        structure_desc = "\n".join(structure_lines) if structure_lines else "Default"

        system_instruction = (
            "You are a local AI File Organizer. Output ONLY a valid JSON object — no markdown, no explanation.\n"
            "Required keys: 'suggested_name', 'suggested_folder', 'reasoning'.\n"
            "RULES:\n"
            "1. 'suggested_name': Use Title Case with spaces (e.g. 'Music Aptitude Test.pdf'). Keep the original file extension exactly.\n"
            "   CONSISTENCY RULE: If previously approved files in the virtual state follow a specific naming pattern (e.g., '[Name] [Topic] [Item] Part X' or '[Year] [Subject]'), you MUST follow the EXACT same word order and structure. Do NOT invert or shuffle words (e.g., do NOT switch between '[Subject] Part 1' and 'Part 2 [Subject]').\n"
            "2. Derive the name from the ACTUAL CONTENT / topic of the file.\n"
            "3. 'suggested_folder': Choose the most fitting folder from the available categories.\n"
            "   FOLDER ROUTING RULE: If the original folder corresponds to one of the categories (e.g., original folder contains 'Grade 1' and category 'Keyboard Grade 1' exists), NEVER dump the file into 'Miscellaneous' or generic categories. Always pick the matching specific category.\n"
            "   DO NOT invent or append 'General' subfolders.\n"
            "4. 'reasoning': Keep to one brief sentence."
        )

        user_prompt = (
            f"File: {filename}\n"
            f"Type: {extension or 'unknown'} | Size: {file_size}\n"
            f"Current folder: {parent_rel or 'root'}\n"
        )
        if folder_match_hint:
            user_prompt += f"STRONG FOLDER ALIGNMENT: Original folder '{parent_rel}' corresponds to category '{folder_match_hint}'. Favor '{folder_match_hint}' unless content clearly belongs elsewhere.\n"
        if content_snippet:
            user_prompt += f"\nExtracted Content:\n{content_snippet}\n"
        user_prompt += f"\nAvailable Folder Hierarchy:\n{structure_desc}\n"
        if virtual_ctx:
            user_prompt += f"\n{virtual_ctx}\n"
        user_prompt += (
            f'\nRespond with JSON only:\n'
            f'{{"suggested_name": "Title Case Name{extension}", "suggested_folder": "Category", "reasoning": "brief explanation"}}'
        )

        images = [extraction["image_base64"]] if has_image else None

        response_text = await self._query_llm(
            prompt=user_prompt,
            system=system_instruction,
            images=images,
            force_text_model=(not has_image)
        )

        parsed = self._parse_json_dict(response_text)

        suggested_name = parsed.get("suggested_name", "").strip()
        suggested_folder = parsed.get("suggested_folder", "").strip()
        reasoning = parsed.get("reasoning", "Suggested by local AI based on content.")

        # Clean any accidental 'General' from LLM output
        if suggested_folder:
            suggested_folder = re.sub(r"[:/]\s*general$", "", suggested_folder, flags=re.IGNORECASE).strip()
            suggested_folder = re.sub(r"\s+general$", "", suggested_folder, flags=re.IGNORECASE).strip()

        # Enforce series naming consistency against all approved items
        approved_names = [
            it.get("final_name", "") for it in (staged_items or {}).values()
            if isinstance(it, dict) and it.get("status") == "approved"
        ]
        if approved_names and suggested_name and suggested_name != "?":
            suggested_name = self.align_series_filename(suggested_name, approved_names)

        # Folder routing safeguard: if LLM picked generic/miscellaneous, but original path has a direct match, prioritize the match!
        if folder_match_hint and (not suggested_folder or suggested_folder.lower() in ("miscellaneous", "general", "other", "misc", "")):
            suggested_folder = folder_match_hint
            reasoning = f"Matched to '{folder_match_hint}' based on original folder structure."

        if not suggested_name or suggested_name == "?":
            suggested_name = filename
        if not suggested_folder or suggested_folder.lower() == "general":
            categories = list(structure_guide.keys()) if isinstance(structure_guide, dict) else []
            suggested_folder = folder_match_hint or (categories[0] if categories else "")

        result = {
            "suggested_name": suggested_name,
            "suggested_folder": suggested_folder,
            "reasoning": reasoning
        }

        self._cache[cache_key] = result
        return result

    def clear_cache(self):
        """Clears the analysis cache."""
        self._cache.clear()

    async def _query_llm(
        self,
        prompt: str,
        system: Optional[str] = None,
        images: Optional[List[str]] = None,
        force_text_model: bool = False
    ) -> str:
        """Execute request to Ollama with timeout and fallback."""
        model = self.fallback_model if force_text_model else self.model

        payload: Dict[str, Any] = {
            "model": model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": 0.15,
                "num_predict": 180,
                "num_ctx": 2048,
            }
        }
        if system:
            payload["system"] = system
        if images:
            payload["images"] = images

        try:
            async with httpx.AsyncClient(timeout=45.0) as client:
                res = await client.post(f"{self.base_url}/api/generate", json=payload)
                if res.status_code == 200:
                    return res.json().get("response", "")

                # Fallback to alternate model if primary failed (e.g. vision model when text model not present)
                alt_model = self.model if force_text_model else self.fallback_model
                if alt_model and alt_model != model and not images:
                    payload["model"] = alt_model
                    res_fb = await client.post(f"{self.base_url}/api/generate", json=payload)
                    if res_fb.status_code == 200:
                        return res_fb.json().get("response", "")

                logger.error(f"Ollama HTTP {res.status_code}: {res.text[:200]}")
        except Exception as e:
            logger.error(f"Ollama query error: {e}")

        return ""

    def _parse_json_list(self, text: str, fallback: List[str]) -> List[str]:
        cleaned = self._clean_llm_json_str(text)
        try:
            val = json.loads(cleaned)
            if isinstance(val, list):
                return [str(x).strip() for x in val if str(x).strip()]
        except Exception:
            pass
        return fallback

    def _parse_json_dict(self, text: str) -> Dict[str, Any]:
        cleaned = self._clean_llm_json_str(text)
        try:
            val = json.loads(cleaned)
            if isinstance(val, dict):
                return val
        except Exception:
            pass
        return {}

    @staticmethod
    def _clean_llm_json_str(text: str) -> str:
        if not text:
            return ""
        s = text.strip()
        for fence in ("```json", "```"):
            if s.startswith(fence):
                s = s[len(fence):]
                break
        if s.endswith("```"):
            s = s[:-3]
        s = s.strip()
        first = min([i for i in [s.find("["), s.find("{")] if i != -1] or [-1])
        last = max([s.rfind("]"), s.rfind("}")])
        if first != -1 and last != -1 and last > first:
            s = s[first:last + 1]
        return s
