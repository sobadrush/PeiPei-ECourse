# -*- coding: utf-8 -*-
"""核心自動化邏輯、輸入驗證、分頁追蹤與跨執行緒 UI 排程的單元測試。"""

import os
import platform
import subprocess
import sys
import threading
import tkinter as tk
from unittest.mock import MagicMock, patch

import pytest

# 確保專案根目錄在匯入路徑中，讓 `uv run pytest` 可直接執行
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

import guiCourse
import myUtils


def test_default_credentials_constants() -> None:
    assert guiCourse.DEFAULT_USERNAME == "tvbear8068"
    assert guiCourse.DEFAULT_PASSWORD == "Jullie20090824"


def test_gui_loads_default_credentials_and_fonts() -> None:
    root = tk.Tk()
    root.withdraw()
    try:
        app = guiCourse.CourseAutomationUI(root)
        assert app.user_entry.get() == "tvbear8068"
        assert app.pass_entry.get() == "Jullie20090824"
        if platform.system() == "Windows":
            assert app.ui_font == "Microsoft JhengHei UI"
            assert app.mono_font == "Consolas"
    finally:
        root.destroy()


@pytest.mark.parametrize(
    ("username", "password", "start_idx", "refresh_mins", "extra_mins", "expected"),
    [
        ("tvbear8068", "Jullie20090824", "1", "10", "5", (1, 600, 5)),
        (" tvbear8068 ", "Jullie20090824", "3", "1", "", (3, 60, 0)),
        ("tvbear8068", "Jullie20090824", "2", "15", "0", (2, 900, 0)),
    ],
)
def test_validate_automation_inputs_valid(
    username: str,
    password: str,
    start_idx: str,
    refresh_mins: str,
    extra_mins: str,
    expected: tuple[int, int, int],
) -> None:
    assert (
        guiCourse.validate_automation_inputs(
            username, password, start_idx, refresh_mins, extra_mins
        )
        == expected
    )


@pytest.mark.parametrize(
    ("username", "password", "start_idx", "refresh_mins", "extra_mins", "err_keyword"),
    [
        ("", "pw", "1", "10", "5", "帳號與密碼"),
        ("user", "", "1", "10", "5", "帳號與密碼"),
        ("user", "pw", "0", "10", "5", "起始課程索引"),
        ("user", "pw", "-2", "10", "5", "起始課程索引"),
        ("user", "pw", "abc", "10", "5", "起始課程索引"),
        ("user", "pw", "1", "0", "5", "刷新間隔"),
        ("user", "pw", "1", "-5", "5", "刷新間隔"),
        ("user", "pw", "1", "xyz", "5", "刷新間隔"),
        ("user", "pw", "1", "10", "-1", "補正時間"),
        ("user", "pw", "1", "10", "bad", "補正時間"),
    ],
)
def test_validate_automation_inputs_invalid(
    username: str,
    password: str,
    start_idx: str,
    refresh_mins: str,
    extra_mins: str,
    err_keyword: str,
) -> None:
    with pytest.raises(ValueError, match=err_keyword):
        guiCourse.validate_automation_inputs(
            username, password, start_idx, refresh_mins, extra_mins
        )


def _create_mock_app() -> guiCourse.CourseAutomationUI:
    app = guiCourse.CourseAutomationUI.__new__(guiCourse.CourseAutomationUI)
    app.is_running = True
    app.is_closing = False
    app.current_page = 1
    app.browser = MagicMock()
    app.log_to_ui = MagicMock()
    return app


def test_go_to_page_tracks_current_page_across_skips() -> None:
    app = _create_mock_app()
    next_btn = MagicMock()
    next_btn.get_attribute.side_effect = lambda attr: "" if attr == "class" else None
    app.browser.find_elements.return_value = [next_btn]

    with patch("guiCourse.time.sleep"), patch("guiCourse.gotoChoosedCourseAndFilter") as mock_reset:
        # 從第 1 頁到第 2 頁：應只點擊 1 次
        assert app.go_to_page(2) is True
        assert app.current_page == 2
        assert next_btn.click.call_count == 1

        # 模擬第 2 頁某門課 100% 跳過後，下一門課仍在第 2 頁：不可再次點擊下一頁
        assert app.go_to_page(2) is True
        assert app.current_page == 2
        assert next_btn.click.call_count == 1

        # 從第 2 頁前往第 3 頁：只需再點擊 1 次（累計 2 次）
        assert app.go_to_page(3) is True
        assert app.current_page == 3
        assert next_btn.click.call_count == 2

        # 若目標頁小於目前頁碼，應先重置回第 1 頁再翻 1 次到第 2 頁
        assert app.go_to_page(2) is True
        mock_reset.assert_called_once_with(app.browser)
        assert app.current_page == 2
        assert next_btn.click.call_count == 3


def test_go_to_page_returns_false_when_next_button_disabled() -> None:
    app = _create_mock_app()
    disabled_btn = MagicMock()
    disabled_btn.get_attribute.side_effect = (
        lambda attr: "mat-button-disabled" if attr == "class" else None
    )
    app.browser.find_elements.return_value = [disabled_btn]

    with patch("guiCourse.time.sleep"):
        assert app.go_to_page(2) is False
        assert app.current_page == 1
        disabled_btn.click.assert_not_called()


def test_run_on_ui_executes_on_main_thread() -> None:
    root = tk.Tk()
    root.withdraw()
    try:
        app = guiCourse.CourseAutomationUI(root)
        executed_thread = {}

        def worker() -> None:
            def ui_task() -> str:
                executed_thread["id"] = threading.get_ident()
                return app.course_tree.insert("", "end", values=(1, 1, "測試課程", "2 小時", "0%"))

            executed_thread["iid"] = app._run_on_ui(ui_task, wait=True)

        thread = threading.Thread(target=worker, daemon=True)
        thread.start()

        # 驅動主執行緒事件迴圈直到背景工作完成
        while thread.is_alive():
            root.update()

        assert executed_thread["id"] == threading.main_thread().ident
        assert executed_thread["iid"] in app.course_tree.get_children()
    finally:
        root.destroy()


def test_build_chrome_service_sets_no_window_on_windows() -> None:
    service = guiCourse.build_chrome_service()
    if platform.system() == "Windows":
        assert service.creation_flags == subprocess.CREATE_NO_WINDOW


def test_attend_to_course_stop_check_and_100_percent_exit() -> None:
    browser = MagicMock()
    td_btn = MagicMock()
    browser.find_elements.return_value = [td_btn]

    # 測試 stop_check 立即中斷
    with patch("myUtils.time.sleep"):
        myUtils.attendToCourse(
            browser,
            0,
            {"courseName": "中斷測試課"},
            refreshSecs=5,
            neededSecs=100,
            stop_check=lambda: True,
        )
    td_btn.click.assert_called_once()
    browser.refresh.assert_not_called()

    # 測試 refreshSecs 觸發後檢查到 (100%) 提前結束
    browser.reset_mock()
    browser.find_elements.return_value = [td_btn]
    criteria_tab = MagicMock()
    percent_el = MagicMock()
    percent_el.text = "(100%)"
    browser.find_element.side_effect = [criteria_tab, percent_el]

    with patch("myUtils.time.sleep"):
        myUtils.attendToCourse(
            browser,
            0,
            {"courseName": "進度滿百課"},
            refreshSecs=2,
            neededSecs=10,
        )
    browser.refresh.assert_called_once()
    criteria_tab.click.assert_called_once()


def test_convert_to_secs() -> None:
    assert myUtils.convertToSecs("01:15:01") == 4501
