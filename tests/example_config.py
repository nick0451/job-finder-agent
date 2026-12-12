"""Point every test at the committed example settings, never a user's personal profile/search config."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["JFA_PROFILE"] = str(ROOT / "profile.example.json")
os.environ["JFA_SEARCH_CONFIG"] = str(ROOT / "search_config.example.json")
