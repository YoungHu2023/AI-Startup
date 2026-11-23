from llm_startup.api.dev import build_uvicorn_kwargs


def test_api_dev_server_scopes_reload_away_from_generated_workspace() -> None:
    kwargs = build_uvicorn_kwargs("127.0.0.1", 8000)

    assert kwargs["reload"] is True
    assert kwargs["host"] == "127.0.0.1"
    assert kwargs["port"] == 8000
    assert any(path.endswith("llm_startup") for path in kwargs["reload_dirs"])
    assert all("workspace" not in path for path in kwargs["reload_dirs"])
    assert "workspace/**" in kwargs["reload_excludes"]
