import pytest


@pytest.fixture(autouse=True)
def _isolated_player_details(tmp_path, monkeypatch):
    # 수집 테스트가 저장소의 data/seed/player_details 를 건드리지 않게 한다.
    monkeypatch.setattr("app.player_store.DIRECTORY", tmp_path / "player_details")
