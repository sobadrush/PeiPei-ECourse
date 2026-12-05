# -*- coding: utf-8 -*-

import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
import threading
import base64
import time
import logging
import os
import queue
import platform
import subprocess
import sys
from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException

from myUtils import attendToCourse, check_exists_by_xpath, gotoChoosedCourseAndFilter
from base_logger import logger

# 預設登入帳號與密碼
DEFAULT_USERNAME = "tvbear8068"
DEFAULT_PASSWORD = "Jullie20090824"


def get_ui_fonts() -> tuple[str, str]:
    """依作業系統回傳合適的介面字型與等寬日誌字型"""
    system_name = platform.system()
    if system_name == "Windows":
        return ("Microsoft JhengHei UI", "Consolas")
    if system_name == "Darwin":
        return ("Helvetica Neue", "JetBrains Mono")
    return ("TkDefaultFont", "TkFixedFont")


def resolve_resource_path(relative_path: str) -> str:
    """解析資源檔路徑，相容開發環境與 PyInstaller 打包環境"""
    base_path = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base_path, relative_path)


def build_chrome_service() -> Service:
    """建立 Chrome Service；於 Windows 環境隱藏 chromedriver 主控台黑窗"""
    service = Service()
    if platform.system() == "Windows":
        service.creation_flags = subprocess.CREATE_NO_WINDOW
    return service


def validate_automation_inputs(
    username: str,
    password: str,
    start_index_str: str,
    refresh_mins_str: str,
    extra_mins_str: str,
) -> tuple[int, int, int]:
    """
    驗證使用者於介面輸入的參數。
    回傳 (start_index, refresh_secs, extra_mins)；若驗證失敗則拋出 ValueError。
    """
    if not username.strip() or not password:
        raise ValueError("請輸入帳號與密碼")

    try:
        start_index = int(start_index_str.strip())
    except ValueError as exc:
        raise ValueError("起始課程索引必須為正整數 (至少為 1)") from exc
    if start_index < 1:
        raise ValueError("起始課程索引必須為正整數 (至少為 1)")

    try:
        refresh_mins = int(refresh_mins_str.strip())
    except ValueError as exc:
        raise ValueError("刷新間隔必須為正整數 (至少 1 分鐘)") from exc
    if refresh_mins < 1:
        raise ValueError("刷新間隔必須為正整數 (至少 1 分鐘)")

    extra_raw = extra_mins_str.strip()
    try:
        extra_mins = int(extra_raw) if extra_raw else 0
    except ValueError as exc:
        raise ValueError("補正時間必須為 0 以上的整數") from exc
    if extra_mins < 0:
        raise ValueError("補正時間必須為 0 以上的整數")

    return start_index, refresh_mins * 60, extra_mins

class AppHandler(logging.Handler):
    def __init__(self, log_queue):
        super().__init__()
        self.log_queue = log_queue

    def emit(self, record):
        try:
            msg = self.format(record)
            self.log_queue.put(msg)
        except Exception:
            self.handleError(record)

class CourseAutomationUI:
    def __init__(self, root):
        self.root = root
        self.root.title("磨課師自動上課助手")
        
        # 處理高解析度螢幕 (DPI Scaling) - 特別針對 Mac Retina 與 Windows High DPI
        try:
            # 取得系統 DPI 並計算縮放比例
            # 點 (point) 在 Mac 標準為 72 DPI, Windows 為 96 DPI
            dpi = self.root.winfo_fpixels('1i')
            if dpi > 0:
                # 根據 DPI 自動設定縮放係數
                # 對於 Mac Retina, dpi 通常為 144 (2x) 或更高
                self.scaling_factor = dpi / 72.0
                self.root.tk.call('tk', 'scaling', self.scaling_factor)
            else:
                self.scaling_factor = 1.0
        except Exception as e:
            print(f"DPI Scaling adjustment failed: {e}")
            self.scaling_factor = 1.0

        # 視窗置中
        window_width = 1200
        window_height = 800
        # 根據縮放比例微調視窗大小 (Mac 下通常不用大幅增加像素值，因為 geometry 單位是 points)
        # 但如果是 Windows，由於基準是 96 DPI (1.33)，需要適度換算
        if platform.system() != 'Darwin' and self.scaling_factor > 1.33:
            window_width = int(window_width * (self.scaling_factor / 1.33))
            window_height = int(window_height * (self.scaling_factor / 1.33))

        screen_width = self.root.winfo_screenwidth()
        screen_height = self.root.winfo_screenheight()
        center_x = int(screen_width/2 - window_width/2)
        center_y = int(screen_height/2 - window_height/2)
        
        self.root.geometry(f'{window_width}x{window_height}+{center_x}+{center_y}')
        self.root.configure(bg="#1a1a2e")
        self.root.resizable(True, True)  # 允許調整大小，避免在某些解析度下顯示不完全

        # Windows 視窗圖示設定（與 exe 檔案圖示一致）
        if platform.system() == "Windows":
            icon_path = resolve_resource_path(os.path.join("build_icons", "Bazzi_icon.ico"))
            if os.path.exists(icon_path):
                try:
                    self.root.iconbitmap(icon_path)
                except tk.TclError:
                    pass

        self.ui_font, self.mono_font = get_ui_fonts()

        self.style = ttk.Style()
        self.style.theme_use('clam')

        # 現代深色主題樣式
        self.style.configure("TFrame", background="#1a1a2e")
        self.style.configure("TLabel", background="#1a1a2e", foreground="#e8e8e8", font=(self.ui_font, 14))
        self.style.configure("Header.TLabel", font=(self.ui_font, 22, "bold"), foreground="#00d4ff", background="#1a1a2e")
        self.style.configure("Sub.TLabel", font=(self.ui_font, 11), foreground="#888888", background="#1a1a2e")
        self.style.configure("TEntry", font=(self.ui_font, 14), padding=8)
        self.style.configure("TButton", font=(self.ui_font, 14, "bold"), padding=12)

        # 開始按鈕樣式 - 青色
        self.style.configure("Start.TButton", background="#00d4ff", foreground="#1a1a2e", font=(self.ui_font, 15, "bold"))
        self.style.map("Start.TButton", background=[('active', '#00b8e6'), ('disabled', '#555555')])

        # 暫停按鈕樣式 - 灰色
        self.style.configure("Pause.TButton", background="#4a4a5a", foreground="#e8e8e8", font=(self.ui_font, 15, "bold"))
        self.style.map("Pause.TButton", background=[('active', '#5a5a6a'), ('disabled', '#3a3a4a')])

        # 繼續按鈕樣式 - 綠色
        self.style.configure("Continue.TButton", background="#2ecc71", foreground="white", font=(self.ui_font, 15, "bold"))
        self.style.map("Continue.TButton", background=[('active', '#27ae60')])

        self.style.configure("Treeview", background="#0f3460", foreground="white", fieldbackground="#0f3460", rowheight=30, font=(self.ui_font, 12))
        self.style.configure("Treeview.Heading", background="#16213e", foreground="white", font=(self.ui_font, 13, "bold"), relief="flat")
        self.style.map("Treeview", background=[('selected', '#00d4ff')], foreground=[('selected', '#1a1a2e')])

        self.browser = None
        self.is_running = False
        self.is_paused = False
        self.is_closing = False
        self.current_page = 1
        self.show_password = False
        self.ui_queue: queue.Queue = queue.Queue()

        self.setup_ui()
        self.setup_logging()
        self._poll_ui_queue()

        # 綁定視窗關閉事件
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

    def setup_ui(self):
        # 主容器
        main_frame = ttk.Frame(self.root, padding="40")
        main_frame.pack(fill=tk.BOTH, expand=True)

        # 標題區域
        header = ttk.Label(main_frame, text="🎓 磨課師自動上課助手", style="Header.TLabel")
        header.pack(pady=(0, 5))
        
        subtitle = ttk.Label(main_frame, text="自動化課程時數累積工具", style="Sub.TLabel")
        subtitle.pack(pady=(0, 25))

        # 內容容器 (左右分欄)
        content_frame = tk.Frame(main_frame, bg="#1a1a2e")
        content_frame.pack(fill=tk.BOTH, expand=True, pady=10)
        
        # 左側面板 (輸入 + 按鈕 + 日誌) - 固定寬度不延展
        # 根據縮放比例調整左側面板寬度 (Mac 基準為 1.0, Windows 基準為 1.33)
        base_scaling = 1.0 if platform.system() == 'Darwin' else 1.33
        adjusted_left_width = int(480 * (self.scaling_factor / base_scaling))
        
        left_panel = tk.Frame(content_frame, bg="#1a1a2e", width=adjusted_left_width)
        left_panel.pack(side=tk.LEFT, fill=tk.Y, expand=False, padx=(0, 10))
        left_panel.pack_propagate(False) # 固定大小
        
        # 右側面板 (課程清單) - 佔據剩餘空間
        right_panel = tk.Frame(content_frame, bg="#1a1a2e")
        right_panel.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(10, 0))

        # --- 左側內容開始 ---
        
        # 輸入區域容器 - 使用卡片式設計 (移入 left_panel)
        card_frame = tk.Frame(left_panel, bg="#16213e", highlightbackground="#0f3460", highlightthickness=2)
        card_frame.pack(fill=tk.X, pady=0, ipadx=20, ipady=15)
        
        input_container = tk.Frame(card_frame, bg="#16213e")
        input_container.pack(fill=tk.X, padx=20, pady=10)

        # 帳號
        tk.Label(input_container, text="登入帳號", bg="#16213e", fg="#00d4ff", font=(self.ui_font, 14, "bold")).grid(row=0, column=0, sticky=tk.W, pady=8)
        self.user_entry = tk.Entry(input_container, width=35, font=(self.ui_font, 14), bg="#0f3460", fg="white", insertbackground="white", relief="flat", highlightthickness=1, highlightbackground="#00d4ff")
        self.user_entry.insert(0, DEFAULT_USERNAME)
        self.user_entry.grid(row=0, column=1, pady=8, padx=(15, 0), sticky=tk.EW, ipady=6)

        # 密碼
        tk.Label(input_container, text="登入密碼", bg="#16213e", fg="#00d4ff", font=(self.ui_font, 14, "bold")).grid(row=1, column=0, sticky=tk.W, pady=8)

        pwd_container = tk.Frame(input_container, bg="#16213e")
        pwd_container.grid(row=1, column=1, pady=8, padx=(15, 0), sticky=tk.EW)

        self.pass_entry = tk.Entry(pwd_container, font=(self.ui_font, 14), bg="#0f3460", fg="white", insertbackground="white", relief="flat", show="●", highlightthickness=1, highlightbackground="#00d4ff")
        self.pass_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6)
        self.pass_entry.insert(0, DEFAULT_PASSWORD)

        self.eye_btn = tk.Button(pwd_container, text="🔓", font=(self.ui_font, 12), bg="#16213e", fg="#00d4ff",
                                 activebackground="#16213e", activeforeground="#00b8e6",
                                 relief="flat", cursor="hand2", command=self.toggle_password_visibility)
        self.eye_btn.pack(side=tk.LEFT, padx=(5, 0))

        # 課程索引
        tk.Label(input_container, text="起始課程索引", bg="#16213e", fg="#00d4ff", font=(self.ui_font, 14, "bold")).grid(row=2, column=0, sticky=tk.W, pady=8)

        idx_container = tk.Frame(input_container, bg="#16213e")
        idx_container.grid(row=2, column=1, pady=8, padx=(15, 0), sticky=tk.EW)

        self.index_entry = tk.Entry(idx_container, font=(self.ui_font, 14), bg="#0f3460", fg="white", insertbackground="white", relief="flat", highlightthickness=1, highlightbackground="#00d4ff")
        self.index_entry.insert(0, "1")
        self.index_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6)

        tk.Button(idx_container, text="?", font=(self.ui_font, 11, "bold"), bg="#16213e", fg="#888888", activebackground="#16213e", activeforeground="white", relief="flat", cursor="hand2",
                  command=lambda: messagebox.showinfo("說明", "因課程可能有測驗還未做，為避免因測驗沒做程式流程卡住，無法執行其他課程的掛課，此參數為設定要從第幾門課開始掛\n‼️ 對應於「已選課程清單」的 # 欄位\n‼️ 目前功能已會自動跳過100%的課程，此參數常態設1即可", icon='info')).pack(side=tk.LEFT, padx=(5, 0))

        # 刷新間隔 (refreshSecs)
        tk.Label(input_container, text="刷新間隔 (分鐘)", bg="#16213e", fg="#00d4ff", font=(self.ui_font, 14, "bold")).grid(row=3, column=0, sticky=tk.W, pady=8)

        refresh_container = tk.Frame(input_container, bg="#16213e")
        refresh_container.grid(row=3, column=1, pady=8, padx=(15, 0), sticky=tk.EW)

        self.refresh_entry = tk.Entry(refresh_container, font=(self.ui_font, 14), bg="#0f3460", fg="white", insertbackground="white", relief="flat", highlightthickness=1, highlightbackground="#00d4ff")
        self.refresh_entry.insert(0, "10")
        self.refresh_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6)

        tk.Button(refresh_container, text="?", font=(self.ui_font, 11, "bold"), bg="#16213e", fg="#888888", activebackground="#16213e", activeforeground="white", relief="flat", cursor="hand2",
                  command=lambda: messagebox.showinfo("說明", "進入課程頁面後，避免「如閒置超過30分鐘，將自動導向首頁，並扣除此30分鐘學習紀錄」，程式會依據所設定的間隔在該課程頁面重整", icon='info')).pack(side=tk.LEFT, padx=(5, 0))

        # 補正時間 (extra mins)
        tk.Label(input_container, text="補正時間 (分鐘)", bg="#16213e", fg="#00d4ff", font=(self.ui_font, 14, "bold")).grid(row=4, column=0, sticky=tk.W, pady=8)

        extra_container = tk.Frame(input_container, bg="#16213e")
        extra_container.grid(row=4, column=1, pady=8, padx=(15, 0), sticky=tk.EW)

        self.extra_mins_entry = tk.Entry(extra_container, font=(self.ui_font, 14), bg="#0f3460", fg="white", insertbackground="white", relief="flat", highlightthickness=1, highlightbackground="#00d4ff")
        self.extra_mins_entry.insert(0, "5")
        self.extra_mins_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=6)

        tk.Button(extra_container, text="?", font=(self.ui_font, 11, "bold"), bg="#16213e", fg="#888888", activebackground="#16213e", activeforeground="white", relief="flat", cursor="hand2",
                  command=lambda: messagebox.showinfo("說明", "因操作瀏覽器畫面渲染有延遲時間及 time.sleep 累加，避免累加結果延遲，造成上課時數不足，此欄位用以補足上課時數", icon='info')).pack(side=tk.LEFT, padx=(5, 0))

        input_container.columnconfigure(1, weight=1)

        # 操作按鈕容器
        btn_container = ttk.Frame(left_panel)
        btn_container.pack(fill=tk.X, pady=25)

        self.start_btn = ttk.Button(btn_container, text="🚀 開始自動上課", style="Start.TButton", command=self.start_automation)
        self.start_btn.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(0, 8), ipady=8)

        self.pause_btn = ttk.Button(btn_container, text="⏸ 暫停", style="Pause.TButton", command=self.toggle_pause, state='disabled')
        self.pause_btn.pack(side=tk.LEFT, expand=True, fill=tk.X, padx=(8, 0), ipady=8)

        # 日誌區域
        log_label = tk.Label(left_panel, text="📋 執行日誌", bg="#1a1a2e", fg="#00d4ff", font=(self.ui_font, 14, "bold"))
        log_label.pack(anchor=tk.W, pady=(10, 5))

        self.log_area = scrolledtext.ScrolledText(left_panel, height=12, font=(self.mono_font, 11),
                                                  bg="#0f3460", fg="#e8e8e8", insertbackground="white",
                                                  relief="flat", state='disabled')
        self.log_area.pack(fill=tk.BOTH, expand=True, pady=5)

        # --- 右側內容開始 ---

        # 課程清單視窗 (Treeview)
        # 使用 frame 來包裝標題和總選修時數
        tree_header_frame = tk.Frame(right_panel, bg="#1a1a2e")
        tree_header_frame.pack(fill=tk.X, pady=(0, 5))

        tk.Label(tree_header_frame, text="📚 已選課程清單", bg="#1a1a2e", fg="white", font=(self.ui_font, 14, "bold")).pack(side=tk.LEFT)

        self.total_hours_label = tk.Label(tree_header_frame, text="(總選修時數: 0 小時)", bg="#1a1a2e", fg="#00d4ff", font=(self.ui_font, 12))
        self.total_hours_label.pack(side=tk.LEFT, padx=(10, 0))
        
        # Treeview 容器 (包含 Scrollbar)
        tree_frame = tk.Frame(right_panel, bg="#1a1a2e")
        tree_frame.pack(fill=tk.BOTH, expand=True)

        columns = ("page", "idx", "name", "hours", "reading_hours")
        self.course_tree = ttk.Treeview(tree_frame, columns=columns, show="headings", style="Treeview")
        
        self.course_tree.heading("page", text="頁碼")
        self.course_tree.column("page", width=50, minwidth=40, anchor="center")
        
        self.course_tree.heading("idx", text="#")
        self.course_tree.column("idx", width=50, minwidth=40, anchor="center")
        
        self.course_tree.heading("name", text="課程名稱")
        self.course_tree.column("name", width=300, minwidth=200, anchor="w", stretch=True)
        
        self.course_tree.heading("hours", text="認證時數")
        self.course_tree.column("hours", width=80, minwidth=60, anchor="center")

        self.course_tree.heading("reading_hours", text="閱讀時數")
        self.course_tree.column("reading_hours", width=120, minwidth=100, anchor="center")
        
        # 加上 Scrollbar
        tree_scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=self.course_tree.yview)
        self.course_tree.configure(yscrollcommand=tree_scroll.set)
        
        self.course_tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        # Info 按鈕 (置於右下方)
        self.info_btn = tk.Button(right_panel, text="ℹ️", font=(self.ui_font, 14), bg="#1a1a2e", fg="#555555",
                                  activebackground="#1a1a2e", activeforeground="white", relief="flat", cursor="hand2",
                                  command=self.show_app_info)
        self.info_btn.pack(side=tk.BOTTOM, anchor=tk.SE, pady=(5, 0))

    def setup_logging(self):
        # 建立一個自定義 Handler，將所有 logger 輸出轉發至 UI
        ui_instance = self
        
        class UILogHandler(logging.Handler):
            def emit(self, record):
                try:
                    msg = self.format(record)
                    # 直接呼叫底層 UI 更新方法，避免遞迴呼叫 logger
                    ui_instance._append_to_ui(msg)
                except Exception:
                    pass
        
        handler = UILogHandler()
        handler.setFormatter(logging.Formatter('%(asctime)s - %(message)s', '%H:%M:%S'))
        handler.setLevel(logging.INFO)
        
        # 加入到 root logger，這樣所有模組的日誌都會被捕捉
        root_logger = logging.getLogger()
        root_logger.addHandler(handler)
        
        self.log_to_ui("系統已就緒，請點擊「開始上課」...")
    
    def log_to_ui(self, message):
        """
        記錄日誌並顯示於 UI。
        此方法會透過 logger.info 記錄，進而觸發 UILogHandler 更新 UI。
        """
        logger.info(message)

    def _poll_ui_queue(self):
        """於 Tkinter 主執行緒定時消費背景執行緒投遞的 UI 任務"""
        while True:
            try:
                func, done_event, result_box = self.ui_queue.get_nowait()
            except queue.Empty:
                break

            try:
                if not self.is_closing:
                    result_box["value"] = func()
            except tk.TclError:
                pass
            finally:
                if done_event is not None:
                    done_event.set()

        if not self.is_closing:
            try:
                self.root.after(30, self._poll_ui_queue)
            except tk.TclError:
                pass

    def _run_on_ui(self, func, wait: bool = False):
        """
        透過執行緒安全的 Queue 將 UI 操作交由 Tkinter 主執行緒執行，
        避免背景執行緒直接接觸 Tkinter/Tcl 造成崩潰或 RuntimeError。
        """
        if self.is_closing:
            return None

        if threading.current_thread() is threading.main_thread():
            try:
                return func()
            except tk.TclError:
                return None

        result_box = {"value": None}
        if not wait:
            self.ui_queue.put((func, None, result_box))
            return None

        done_event = threading.Event()
        self.ui_queue.put((func, done_event, result_box))
        done_event.wait(timeout=10.0)
        return result_box["value"]

    def _append_to_ui(self, message):
        """僅將訊息追加到 UI 元件 (由 UILogHandler 呼叫)"""
        def update():
            self.log_area.configure(state='normal')
            self.log_area.insert(tk.END, message + '\n')
            self.log_area.see(tk.END)
            self.log_area.configure(state='disabled')
            self.log_area.update_idletasks()

        self._run_on_ui(update, wait=False)

    def start_automation(self):
        if self.is_running:
            return

        username = self.user_entry.get()
        password = self.pass_entry.get()
        start_index_str = self.index_entry.get()
        refresh_mins_str = self.refresh_entry.get()
        extra_mins_str = self.extra_mins_entry.get()

        try:
            start_index, refresh_secs, extra_mins_val = validate_automation_inputs(
                username, password, start_index_str, refresh_mins_str, extra_mins_str
            )
        except ValueError as err:
            messagebox.showwarning("警告", str(err))
            return

        # 重新啟動前先清空舊的課程清單
        for item_id in self.course_tree.get_children():
            self.course_tree.delete(item_id)
        self.total_hours_label.configure(text="(總選修時數: 0 小時)")

        self.is_running = True
        self.is_paused = False
        self.current_page = 1
        self.start_btn.configure(state='disabled', text="⏳ 執行中...")
        self.pause_btn.configure(state='normal', text="⏸ 暫停", style="Pause.TButton")
        self.log_to_ui("系統啟動中...")

        # 在新執行緒中運行腳本
        threading.Thread(
            target=self.run_logic,
            args=(username.strip(), password, start_index, refresh_secs, extra_mins_val),
            daemon=True,
        ).start()

    def run_logic(self, username: str, password: str, start_index: int, refresh_secs: int, extra_mins: int):
        try:
            acctUsername = username
            acctPassword = base64.b64encode(password.encode("UTF-8"))
            self.refresh_secs = refresh_secs
            self.extra_mins = extra_mins

            self.log_to_ui("正在啟動 Chrome 瀏覽器...")
            options = Options()
            # 使用 Selenium 4 內建 Selenium Manager 自動管理 ChromeDriver，並在 Windows 隱藏主控台黑窗
            service = build_chrome_service()
            self.browser = webdriver.Chrome(service=service, options=options)
            self.browser.get("https://moocs.moe.edu.tw/moocs/#/home")
            self.browser.maximize_window()
            self.log_to_ui("瀏覽器已啟動，正在開啟磨課師首頁...")

            # 彈出視窗檢查
            if check_exists_by_xpath(self.browser, "//div[@id='uploadHourModal']/descendant::button[@class='close']"):
                self.log_to_ui("關閉公告彈窗")
                closeDialogBtn = self.browser.find_element(By.ID, "uploadHourModal").find_element(By.CLASS_NAME, "close")
                closeDialogBtn.click()

            time.sleep(2)
            self.browser.find_element(By.CLASS_NAME, 'action__button-text').click()
            time.sleep(1)

            # 教育雲登入
            self.log_to_ui("正在導航至教育雲登入頁面...")
            self.browser.find_element(By.CSS_SELECTOR, ".login-link__guide-title").click()
            time.sleep(2)

            # 填寫帳密（透過 arguments 傳參避免特殊字元造成 JS 語法問題）
            try:
                self.log_to_ui("正在填入帳號密碼...")
                wait = WebDriverWait(self.browser, 10)
                user_input = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "input[placeholder='請輸入帳號']")))
                self.browser.execute_script(
                    "arguments[0].value = arguments[1];"
                    "arguments[0].dispatchEvent(new Event('input', { bubbles: true }));"
                    "arguments[0].dispatchEvent(new Event('change', { bubbles: true }));",
                    user_input,
                    acctUsername,
                )

                # 同樣等待密碼框
                pwd_input = wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "input[placeholder='請輸入密碼']")))
                decoded_password = base64.b64decode(acctPassword).decode("UTF-8")
                self.browser.execute_script(
                    "arguments[0].value = arguments[1];"
                    "arguments[0].dispatchEvent(new Event('input', { bubbles: true }));"
                    "arguments[0].dispatchEvent(new Event('change', { bubbles: true }));",
                    pwd_input,
                    decoded_password,
                )
                self.log_to_ui("帳密已填入，請在網頁上輸入圖形驗證碼...")
            except TimeoutException:
                self.log_to_ui("[錯誤] 找不到帳密輸入框，請確認是否已進入正確的登入頁面")
                raise

            # 驗證碼等待
            total_wait = 20
            for i in range(total_wait, 0, -1):
                if not self.is_running:
                    self.log_to_ui("使用者已要求停止執行。")
                    return
                if not self.browser.find_elements(By.ID, "id15"):
                    self.log_to_ui("偵測到登入完成，繼續執行...")
                    break
                try:
                    self.browser.execute_script(f'''
                        var btn = document.getElementById("id15");
                        if (btn) {{
                            btn.innerText = "登入 (倒數 " + {i} + "s)";
                            btn.style.border = "3px solid red";
                        }}
                    ''')
                except Exception:
                    pass
                time.sleep(1)

            try:
                if self.is_running and self.browser.find_elements(By.ID, "id15"):
                    self.browser.find_element(By.ID, "id15").click()
            except Exception:
                pass

            if not self.is_running:
                return

            self.log_to_ui("正在跳轉到【我修的課】...")
            gotoChoosedCourseAndFilter(self.browser)
            self.current_page = 1
            time.sleep(2)

            # 1. 爬取所有分頁課程
            self.log_to_ui("正在掃描所有分頁課程...")
            all_courses = self.collect_all_courses()
            self.log_to_ui(f"掃描完成！共找到 {len(all_courses)} 堂課程。")

            if not all_courses:
                self.log_to_ui("[錯誤] 未找到任何課程，請確認是否已選課。")
                return

            # 過濾起始課程
            target_courses = [c for c in all_courses if c['global_idx'] >= start_index]

            self.log_to_ui(f"準備上課 - 從第 {start_index} 堂開始，共需執行 {len(target_courses)} 堂")

            # 重要：掃描結束後瀏覽器停在最後一頁，先重置回第一頁並同步頁碼狀態
            self.log_to_ui("重置頁面狀態，在「我修的課」頁面「重新整理」後，再篩選「進行中」課程...")
            self.browser.refresh()
            time.sleep(2)
            gotoChoosedCourseAndFilter(self.browser)
            self.current_page = 1
            time.sleep(2)

            # 2. 依序執行課程
            for course in target_courses:
                if not self.is_running:
                    self.log_to_ui("使用者已要求停止執行。")
                    break

                # 依據目前實際頁碼精準導航至目標分頁，避免跳過 100% 課程時造成重複翻頁
                if not self.go_to_page(course['page']):
                    self.log_to_ui(f"[錯誤] 無法跳轉到第 {course['page']} 頁，跳過課程：{course['name']}")
                    continue

                # 在執行任何動作前，先更新 UI 和課程資訊
                self.update_current_page_info(course['page'], all_courses)

                self.log_to_ui(f"▶ 檢查課程 [{course['global_idx']}/{len(all_courses)}]：{course['name']}")

                # 檢查進度是否已達 100%
                if "(100%)" in str(course.get('reading_hours', '')):
                    self.log_to_ui(f"⏭ 課程『{course['name']}』進度已達 100%，自動跳過。")
                    continue

                # 計算所需秒數
                raw_hours = course.get("hours", "0")
                digits_only = "".join(filter(str.isdigit, str(raw_hours)))
                cert_hours = int(digits_only) if digits_only else 0

                extra_secs = self.extra_mins * 60
                target_secs = (cert_hours * 60 * 60) + extra_secs

                self.log_to_ui(f"   認證時數：{cert_hours} 小時，補正：{self.extra_mins} 分鐘，目標累計：{target_secs} 秒")

                # 呼叫 attendToCourse (注意：這裡傳入的是當前頁面的 row_idx)
                attendToCourse(
                    self.browser,
                    course['row_idx'],
                    {'courseName': course['name']},
                    refreshSecs=self.refresh_secs,
                    neededSecs=target_secs,
                    pause_check=lambda: self.is_paused,
                    stop_check=lambda: not self.is_running,
                )

                if not self.is_running:
                    break
                self.log_to_ui(f"✓ 課程『{course['name']}』完成！回到課程列表...")

                # 回到課程列表首頁並重置頁碼追蹤
                gotoChoosedCourseAndFilter(self.browser)
                self.current_page = 1
                time.sleep(2)

            if self.is_running:
                self.log_to_ui("🎉 所有課程上課完成！")
                self._run_on_ui(lambda: messagebox.showinfo("完成", "所有課程上課完成！"))

        except Exception as e:
            if not self.is_closing:
                logger.error(f"執行出錯: {str(e)}", exc_info=True)
                self.log_to_ui(f"[錯誤] 執行出錯，詳情請查看日誌檔案: {str(e)}")
                err_msg = str(e)
                self._run_on_ui(lambda: messagebox.showerror("錯誤", f"發生錯誤: {err_msg}"))
        finally:
            self.is_running = False
            self.is_paused = False
            if not self.is_closing:
                self._run_on_ui(lambda: self.start_btn.configure(state='normal', text="🚀 開始自動上課"))
                self._run_on_ui(lambda: self.pause_btn.configure(state='disabled', text="⏸ 暫停", style="Pause.TButton"))
            if self.browser:
                try:
                    self.browser.quit()
                except Exception:
                    pass
                self.browser = None

    def toggle_pause(self):
        """切換暫停/繼續狀態"""
        if self.is_paused:
            # 繼續執行 - 切回灰色暫停按鈕
            self.is_paused = False
            self.pause_btn.configure(text="⏸ 暫停", style="Pause.TButton")
            self.log_to_ui("▶ 已繼續執行...")
        else:
            # 暫停 - 切換為綠色繼續按鈕
            self.is_paused = True
            self.pause_btn.configure(text="▶ 繼續", style="Continue.TButton")
            self.log_to_ui("⏸ 已暫停，點擊「繼續」恢復執行...")

    def collect_all_courses(self):
        """爬取所有分頁的課程資訊"""
        all_courses = []
        page_num = 1
        global_idx = 1
        total_cert_hours = 0
        
        # 重置總時數顯示（透過主執行緒更新）
        self._run_on_ui(lambda: self.total_hours_label.configure(text="(總選修時數: 0 小時)"))

        while True:
            if not self.is_running:
                break

            # 等待表格載入
            time.sleep(2)

            # 抓取當前頁面課程資訊
            script = self._get_scraping_script()

            page_data = self.browser.execute_script(script)

            if not page_data:
                break

            for row_idx, item in enumerate(page_data):
                try:
                    c_name = item['name']
                    c_hours = item['hours']
                    c_reading = item['readingTime']

                    # 更新 UI Treeview（同步等待主執行緒回傳 iid）
                    def _insert_row(p=page_num, idx=global_idx, name=c_name, hrs=c_hours, rdg=c_reading):
                        row_iid = self.course_tree.insert("", "end", values=(p, idx, name, hrs, rdg))
                        self.course_tree.yview_moveto(1)  # 自動捲動到底部
                        return row_iid

                    iid = self._run_on_ui(_insert_row, wait=True)

                    course_data = {
                        'page': page_num,
                        'row_idx': row_idx,
                        'global_idx': global_idx,
                        'name': c_name,
                        'hours': c_hours,
                        'reading_hours': c_reading,
                        'iid': iid
                    }
                    all_courses.append(course_data)

                    # 累計認證時數
                    digits_only = "".join(filter(str.isdigit, str(c_hours)))
                    if digits_only:
                        total_cert_hours += int(digits_only)

                    total_text = f"(總選修時數: {total_cert_hours} 小時)"
                    self._run_on_ui(lambda text=total_text: self.total_hours_label.configure(text=text))

                    global_idx += 1
                except Exception as e:
                    self.log_to_ui(f"[警告] 解析課程資料失敗: {str(e)}")

            # 檢查下一頁
            try:
                # 檢查 Next 按鈕是否禁用
                next_btn_disabled_count = self.browser.execute_script(
                    'return document.querySelectorAll("button.mat-paginator-navigation-next[disabled]").length;')

                # 注意：MatPaginator 的 disabled 屬性有時是透過 class 'mat-button-disabled' 或屬性 'disabled'
                # 這裡檢查 disabled 屬性
                if next_btn_disabled_count > 0:
                    self.log_to_ui("已到達最後一頁。")
                    break

                # 嘗試點擊下一頁
                next_btns = self.browser.find_elements(By.CSS_SELECTOR, "button.mat-paginator-navigation-next")
                if next_btns:
                    next_btn = next_btns[0]
                    # 再次確認 class 是否包含 disabled 樣式
                    btn_class = next_btn.get_attribute("class") or ""
                    if "mat-button-disabled" in btn_class:
                        self.log_to_ui("已到達最後一頁 (Disabled Class)。")
                        break

                    self.log_to_ui(f"前往第 {page_num + 1} 頁...")
                    next_btn.click()
                    page_num += 1
                    self.current_page = page_num
                    time.sleep(1)  # 等待切換
                else:
                    break
            except Exception as e:
                self.log_to_ui(f"[訊息] 無法搜尋下一頁 ({str(e)})，停止掃描。")
                break

        return all_courses

    def go_to_page(self, target_page: int) -> bool:
        """依據目前實際頁碼精準跳轉至指定分頁，避免跳過課程時重複翻頁"""
        try:
            if target_page < 1:
                return False

            # 已在目標頁時無須翻頁
            if target_page == self.current_page:
                return True

            # 若目標頁小於目前頁碼，先重置回第 1 頁再向後翻頁
            if target_page < self.current_page:
                gotoChoosedCourseAndFilter(self.browser)
                self.current_page = 1
                time.sleep(2)

            steps = target_page - self.current_page
            for _ in range(steps):
                if not self.is_running:
                    return False

                next_btns = self.browser.find_elements(By.CSS_SELECTOR, "button.mat-paginator-navigation-next")
                if not next_btns:
                    return False

                next_btn = next_btns[0]
                btn_class = next_btn.get_attribute("class") or ""
                if next_btn.get_attribute("disabled") is not None or "mat-button-disabled" in btn_class:
                    return False

                next_btn.click()
                self.current_page += 1
                time.sleep(0.5)

            time.sleep(1)
            return True
        except Exception as e:
            self.log_to_ui(f"[錯誤] 分頁導航失敗: {str(e)}")
            return False

    def _get_scraping_script(self):
        """回傳抓取課程資訊的 JS 腳本 (共用)"""
        return """
            var results = [];
            var heads = document.querySelectorAll(".table__accordion-head");
            heads.forEach(head => {
                var name = "";
                var hours = "0 小時";
                var readingTime = "---";
                
                // 課程名稱
                var nameEl = head.querySelector(".table__course-name");
                if (nameEl) name = nameEl.innerText.trim();
                
                // 認證時數 (通常在第 3 個 td)
                var tds = head.querySelectorAll("td");
                if (tds.length >= 3) {
                    hours = tds[2].innerText.trim();
                }

                // 閱讀時數 (在下方的 accordion container 中)
                var container = head.nextElementSibling;
                if (container && container.classList.contains("table__accordion-container")) {
                    var labels = container.querySelectorAll(".course-status__progress-label");
                    for (var i = 0; i < labels.length; i++) {
                        if (labels[i].innerText.includes("閱讀時數")) {
                            var parent = labels[i].closest(".course-status__progress");
                            if (parent) {
                                var info = parent.querySelector(".course-status__progress-info");
                                if (info) {
                                    // 抓取分鐘數及百分比，例如: "85 分鐘(100%)"
                                    var span = info.querySelector("span");
                                    var small = info.querySelector("small");
                                    if (span) {
                                        readingTime = span.innerText.trim();
                                        if (small) readingTime += small.innerText.trim();
                                    }
                                }
                            }
                            break;
                        }
                    }
                }
                results.push({name: name, hours: hours, readingTime: readingTime});
            });
            return results;
        """

    def update_current_page_info(self, page_num, all_courses):
        """重新掃描當前頁面的課程資訊並更新 UI"""
        try:
            self.log_to_ui(f"正在同步第 {page_num} 頁的最新數據...")
            time.sleep(1) # 稍作等待確保渲染
            
            script = self._get_scraping_script()
            page_data = self.browser.execute_script(script)
            
            if not page_data:
                return

            # 找出屬於這一頁的課程物件 (Pointer)
            page_courses = [c for c in all_courses if c['page'] == page_num]
            
            for i, item in enumerate(page_data):
                if i < len(page_courses):
                    course = page_courses[i]
                    
                    # 更新數據
                    new_reading = item['readingTime']
                    new_hours = item['hours']
                    
                    course['reading_hours'] = new_reading
                    course['hours'] = new_hours
                    
                    # 更新 UI（透過主執行緒執行）
                    if course.get('iid'):
                        row_values = (
                            course['page'],
                            course['global_idx'],
                            course['name'],
                            new_hours,
                            new_reading,
                        )
                        iid = course['iid']
                        self._run_on_ui(lambda target_iid=iid, vals=row_values: self.course_tree.item(target_iid, values=vals))
                    
        except Exception as e:
            self.log_to_ui(f"[警告] 更新頁面資訊失敗: {str(e)}")

    def toggle_password_visibility(self):
        """切換密碼顯示狀態"""
        if self.show_password:
            self.pass_entry.configure(show="●")
            self.eye_btn.configure(text="🔓")
            self.show_password = False
        else:
            self.pass_entry.configure(show="")
            self.eye_btn.configure(text="🔐")
            self.show_password = True

    def show_app_info(self):
        """顯示程式資訊 (自定義彈窗以確保靠左對齊)"""
        info_win = tk.Toplevel(self.root)
        info_win.title("關於本程式")
        info_win.configure(bg="#16213e")
        info_win.resizable(False, False)
        
        # 設定視窗大小與置中位置
        win_w, win_h = 320, 180
        main_x = self.root.winfo_x()
        main_y = self.root.winfo_y()
        info_win.geometry(f"{win_w}x{win_h}+{main_x + 440}+{main_y + 300}")
        
        # 讓彈窗保持在最上層
        info_win.transient(self.root)
        info_win.grab_set()

        content_frame = tk.Frame(info_win, bg="#16213e", padx=30, pady=25)
        content_frame.pack(fill=tk.BOTH, expand=True)

        info_text = [
            "🧑‍💻 Author: Roger Lo",
            "⚙️ IDE: Antigravity",
            "🔖 version: release-20260105"
        ]

        for text in info_text:
            lbl = tk.Label(content_frame, text=text, bg="#16213e", fg="#e8e8e8",
                           font=(self.ui_font, 13), anchor="w", justify=tk.LEFT)
            lbl.pack(fill=tk.X, pady=4)

        close_btn = tk.Button(content_frame, text="確定", font=(self.ui_font, 11, "bold"),
                              bg="#00d4ff", fg="#1a1a2e", activebackground="#00b8e6",
                              relief="flat", cursor="hand2", padx=20, command=info_win.destroy)
        close_btn.pack(pady=(15, 0))

    def on_closing(self):
        """處理視窗關閉事件"""
        if self.is_running:
            if not messagebox.askokcancel("退出", "程式正在執行中，確定要退出嗎？\n(將會自動關閉瀏覽器)"):
                return
            self.is_running = False  # 停止迴圈

        self.is_closing = True
        self.log_to_ui("正在關閉程式與釋放資源...")

        # 喚醒所有等待 UI 佇列回應的背景執行緒，避免關閉時卡住
        while True:
            try:
                _, done_event, _ = self.ui_queue.get_nowait()
                if done_event is not None:
                    done_event.set()
            except queue.Empty:
                break

        # 安全關閉瀏覽器
        if self.browser:
            try:
                self.browser.quit()
            except Exception:
                pass
            self.browser = None

        self.root.destroy()

if __name__ == "__main__":
    root = tk.Tk()
    app = CourseAutomationUI(root)
    root.mainloop()
