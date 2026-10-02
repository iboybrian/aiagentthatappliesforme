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


def load_all(directory: Path = RESUME_DIR) -> dict[str, str]:
    out = {}
    for key, stem in RESUMES.items():
        path = directory / f"{stem}.md"
        if not path.exists():
            raise FileNotFoundError(f"Missing {path}. Copy the .md for '{key}' into {directory}/ with that exact name.")
        out[key] = clean(path.read_text(encoding="utf-8"))
    return out


def pdf_path(key: str, directory: Path = RESUME_DIR) -> Path:
    return directory / f"{RESUMES[key]}.pdf"
