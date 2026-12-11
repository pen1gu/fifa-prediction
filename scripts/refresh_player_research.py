"""Refresh current notices, creator uploads, trait ownership and rising candidates."""
import json
from app.player_research import refresh_research

if __name__ == '__main__':
    print(json.dumps(refresh_research(), ensure_ascii=False, indent=2))
