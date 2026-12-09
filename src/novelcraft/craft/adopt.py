"""Pure-stdlib importer for existing Markdown, .docx, .xlsx, and fiction-craft-skills folders."""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class ImportedDocument:
    rel_path: str
    kind: str  # "markdown" | "docx" | "xlsx" | "text"
    category: str  # "kb" | "beats" | "draft" | "spec" | "root_source"
    sha256: str
    text: str
    warnings: list[str] = field(default_factory=list)


@dataclass
class AdoptScanResult:
    root_path: str
    is_fiction_craft_skills_layout: bool
    documents: list[ImportedDocument] = field(default_factory=list)
    skipped_files: list[str] = field(default_factory=list)


def _sha256_bytes(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def read_docx_text(path: Path) -> tuple[str, list[str]]:
    """Extract paragraph text from a .docx archive using stdlib zipfile + ElementTree."""
    warnings: list[str] = []
    with zipfile.ZipFile(path) as zf:
        if "word/document.xml" not in zf.namelist():
            return "", ["Missing word/document.xml"]
        if "word/comments.xml" in zf.namelist():
            warnings.append("Document contains comments that were not imported.")
        xml_bytes = zf.read("word/document.xml")
    root = ET.fromstring(xml_bytes)
    ns = {"w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main"}
    paragraphs: list[str] = []
    for para in root.findall(".//w:p", ns):
        texts = [node.text for node in para.findall(".//w:t", ns) if node.text]
        if texts:
            paragraphs.append("".join(texts))
    return "\n\n".join(paragraphs), warnings


def read_xlsx_text(path: Path) -> tuple[str, list[str]]:
    """Extract basic tabular text from an .xlsx archive using stdlib zipfile + ElementTree."""
    warnings: list[str] = []
    with zipfile.ZipFile(path) as zf:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root.iter():
                if si.tag.endswith("}si"):
                    parts = [t.text for t in si.iter() if t.tag.endswith("}t") and t.text]
                    shared.append("".join(parts))

        sheets = sorted(n for n in zf.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        out_lines: list[str] = []
        for sheet_name in sheets:
            out_lines.append(f"## {Path(sheet_name).stem}")
            s_root = ET.fromstring(zf.read(sheet_name))
            for row in s_root.iter():
                if not row.tag.endswith("}row"):
                    continue
                cells: list[str] = []
                for c in row:
                    if not c.tag.endswith("}c"):
                        continue
                    ctype = c.attrib.get("t", "")
                    val_node = next((ch for ch in c if ch.tag.endswith("}v")), None)
                    if val_node is None or val_node.text is None:
                        cells.append("")
                    elif ctype == "s":
                        idx = int(val_node.text)
                        cells.append(shared[idx] if 0 <= idx < len(shared) else "")
                    else:
                        cells.append(val_node.text)
                if any(cells):
                    out_lines.append(" | ".join(cells))
    return "\n".join(out_lines), warnings


def _classify_rel(rel: str) -> str:
    low = rel.lower()
    if low.startswith("kb/"):
        return "kb"
    if low.startswith("work/beats/"):
        return "beats"
    if low.startswith("work/drafts/"):
        return "draft"
    if low.startswith("work/spec/"):
        return "spec"
    return "root_source"


def scan_existing_project(root_path: Path) -> AdoptScanResult:
    """Scan a directory for importable story files without modifying any originals."""
    root = root_path.expanduser().resolve()
    has_fcs = (root / "kb").is_dir() and (root / "work").is_dir()
    result = AdoptScanResult(root_path=str(root), is_fiction_craft_skills_layout=has_fcs)

    ignore_dirs = {".git", ".venv", "node_modules", "__pycache__", "_previous", "_delivered"}

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if any(part in ignore_dirs for part in path.relative_to(root).parts):
            continue
        rel = path.relative_to(root).as_posix()
        suffix = path.suffix.lower()
        try:
            raw = path.read_bytes()
            digest = _sha256_bytes(raw)
            if suffix in (".md", ".txt"):
                result.documents.append(
                    ImportedDocument(
                        rel_path=rel,
                        kind="markdown" if suffix == ".md" else "text",
                        category=_classify_rel(rel),
                        sha256=digest,
                        text=raw.decode("utf-8", errors="replace"),
                    )
                )
            elif suffix == ".docx":
                text, warns = read_docx_text(path)
                result.documents.append(
                    ImportedDocument(
                        rel_path=rel,
                        kind="docx",
                        category=_classify_rel(rel),
                        sha256=digest,
                        text=text,
                        warnings=warns,
                    )
                )
            elif suffix == ".xlsx":
                text, warns = read_xlsx_text(path)
                result.documents.append(
                    ImportedDocument(
                        rel_path=rel,
                        kind="xlsx",
                        category=_classify_rel(rel),
                        sha256=digest,
                        text=text,
                        warnings=warns,
                    )
                )
            else:
                result.skipped_files.append(rel)
        except Exception:
            result.skipped_files.append(rel)

    return result


def write_provenance(root_path: Path, scan: AdoptScanResult) -> Path:
    """Write work/adopt/provenance.md recording source file SHA-256 hashes without touching originals."""
    target = root_path / "work" / "adopt" / "provenance.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Adopt Provenance",
        "",
        "| Source Path | Kind | Category | SHA-256 |",
        "| --- | --- | --- | --- |",
    ]
    for doc in scan.documents:
        lines.append(f"| `{doc.rel_path}` | {doc.kind} | {doc.category} | `{doc.sha256}` |")
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target
