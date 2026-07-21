# AppSettings is Qt-free (unlike the widgets), so its logic runs without a display.
from src.ui.settings import HOST_WEB_SEARCH, AppSettings


def test_sandbox_skill_env_drops_credential_shaped_names():
    s = AppSettings(skill_env={
        "geo.py": {"UNITS": "metric", "API_KEY": "sk-leak", "AUTH_TOKEN": "t"},
        HOST_WEB_SEARCH: {"TAVILY_API_KEY": "sk-host"},  # host-side, excluded entirely
    })
    env = s.sandbox_skill_env()
    assert env == {"geo.py": {"UNITS": "metric"}}  # secrets stripped, host-side skill gone


def test_sandbox_skill_env_drops_skill_with_only_secrets():
    s = AppSettings(skill_env={"x.py": {"SECRET": "v"}})
    assert s.sandbox_skill_env() == {}
