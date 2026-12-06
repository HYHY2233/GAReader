"""Reader reaction options shared by the API and the reaction picker."""
import json
from pathlib import Path


CATALOG = json.loads(
    (Path(__file__).resolve().parents[1] / 'static' / 'reaction-original' / 'catalog.json').read_text(encoding='utf-8')
)
# Existing clients and saved comments use this ID, which Telegram does not offer as a reaction.
LEGACY_EMOJI = '💡'
REACTION_IDS = frozenset(item['emoji'] for item in CATALOG['items']) | {LEGACY_EMOJI}
