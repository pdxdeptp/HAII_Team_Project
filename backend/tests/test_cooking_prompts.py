from cooking_agent.graph import default_demo_state
from cooking_agent.prompts import build_cooking_system_prompt, format_step_context_message


def test_build_prompt_contains_step() -> None:
    s = default_demo_state()
    p = build_cooking_system_prompt(s)
    assert "番茄炒蛋" in p
    assert "打蛋" in p


def test_format_context_message() -> None:
    s = default_demo_state()
    s["current_step_index"] = 2
    m = format_step_context_message(s)
    assert "[菜谱状态]" in m
    assert "下锅炒" in m
