"""Settings shared by the scripts that call OpenAlex, Crossref and other sources.

OpenAlex and Crossref give faster service to callers who name a contact address. Set
OPENALEX_MAILTO in the environment or the ignored .env file.
"""
from datetime import datetime, timezone
import os
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parents[1] / '.env'


def load_env(path=ENV_FILE):
    """Return the KEY=value settings in .env, or nothing when the file is missing."""
    if not Path(path).is_file():
        return {}
    env = {}
    for line in Path(path).read_text(encoding='utf8').splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            env[key.strip()] = value.strip().strip('"\'')
    return env


MAILTO = (os.environ.get('OPENALEX_MAILTO') or os.environ.get('MAILTO')
          or load_env().get('OPENALEX_MAILTO') or 'contact@example.com')


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds').replace('+00:00', 'Z')
