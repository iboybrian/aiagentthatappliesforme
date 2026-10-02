"""Load the three resumes (.md) for fit scoring and clean them for the model.

Cleaning removes things that cost tokens or leak third-party data: embedded
base64 images and the reference contacts' phone numbers.
"""

import re
from pathlib import Path

RESUME_DIR = Path("resumes")

# key -> file stem inside resumes/ (a .md for scoring, a .pdf for uploading)
RESUMES = {
    "demand_planning": "brian_iboy_demand_planning",
    "data_analyst": "brian_iboy_cv_data_analyst",
    "ai_automation": "brian_iboy_cv_ai_automation",
}

_IMAGE_DEF = re.compile(r"^\[image\d+\]:\s*<data:.*$", re.M)
_IMAGE_REF = re.compile(r"!\[\]\[image\d+\]")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"\\?\+?\d{3}[\s-]?\d{4}[\s-]\d{4}")


def clean(text: str) -> str:
    text = _IMAGE_DEF.sub("", text)
    text = _IMAGE_REF.sub("", text)
    text = _PHONE.sub("[phone]", text)
    text = _EMAIL.sub("[email]", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def find(key: str, ext: str, directory: Path = RESUME_DIR) -> Path | None:
    """resumes/<stem>.<ext>, also accepting a '_updated' suffix on the name."""
    stem = RESUMES[key]
    for name in (f"{stem}.{ext}", f"{stem}_updated.{ext}"):
        if (directory / name).exists():
            return directory / name
    return None


def _pdf_text(path: Path) -> str:
    from pypdf import PdfReader
    return "\n".join((page.extract_text() or "") for page in PdfReader(str(path)).pages)


def load_one(key: str, directory: Path = RESUME_DIR) -> tuple[str, str]:
    """(cleaned text, where it came from). Prefers the .md, falls back to the PDF's text."""
    md = find(key, "md", directory)
    if md:
        return clean(md.read_text(encoding="utf-8")), md.name
    pdf = find(key, "pdf", directory)
    if pdf:
        text = clean(_pdf_text(pdf))
        if len(text) < 500:
            raise ValueError(f"{pdf.name} gave almost no text ({len(text)} chars); it may be a scanned image. Add a .md version.")
        return text, f"{pdf.name} (text extracted from PDF)"
    raise FileNotFoundError(f"No resume for '{key}'. Put {RESUMES[key]}.pdf (or .md) in {directory}/.")


def load_all(directory: Path = RESUME_DIR) -> dict[str, str]:
    return {key: load_one(key, directory)[0] for key in RESUMES}


def pdf_path(key: str, directory: Path = RESUME_DIR) -> Path:
    path = find(key, "pdf", directory)
    if not path:
        raise FileNotFoundError(f"No PDF for '{key}' in {directory}/")
    return path


def main() -> None:
    """python -m jobbot.resumes : show what the model will actually read."""
    for key in RESUMES:
        try:
            text, source = load_one(key)
        except (FileNotFoundError, ValueError) as e:
            print(f"[{key}] PROBLEM: {e}\n")
            continue
        print(f"[{key}] from {source}: {len(text)} chars")
        print("    " + text[:500].replace("\n", "\n    ") + "\n    ...\n")


if __name__ == "__main__":
    main()
