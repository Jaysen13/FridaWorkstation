# 
#   * FridaWorkstation - Frida 动态插桩图形化工作站
#   *
#   * Copyright (C) 2026 JaySen (Jaysen13)
#   *
#   * 本软件采用 CC BY-NC-SA 4.0 许可证进行许可
#   * 禁止用于商业售卖，允许非商业使用、修改和分享，衍生品需采用相同许可证
#   *
#   * 作者：JaySen
#   * 邮箱：3147330392@qq.com
#   * GitHub：https://github.com/Jaysen13/FridaWorkstation
#   * 许可证详情：参见项目根目录 LICENSE 文件
# 

__version__ = "1.0"

import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import threading
import json
import os
import re
import datetime
import queue
import sys
import subprocess

# 尝试导入 frida
try:
    import frida
    FRIDA_AVAILABLE = True
except ImportError:
    FRIDA_AVAILABLE = False


class FridaWorkstation:
    """Frida 工作站主应用程序"""

    def __init__(self, root):
        self.root = root
        self.root.title(f"Frida 工作站 v{__version__}")
        # 窗口图标 (支持源码运行和 PyInstaller exe)
        if getattr(sys, 'frozen', False):
            icon = os.path.join(sys._MEIPASS, "logo.ico")
        else:
            icon = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logo.ico")
        if os.path.exists(icon):
            self.root.iconbitmap(icon)
        self.root.geometry("1400x800")
        self.root.minsize(1100, 650)

        # 启动时间（用于日志文件命名）
        self.startup_time = datetime.datetime.now()

        # 加载持久化配置
        config = self._load_config()
        self.script_folder = config.get('script_folder', os.getcwd())
        self.log_folder = config.get('log_folder', os.path.join(os.getcwd(), "logs"))

        # 运行时状态
        self.device = None
        self.session = None
        self.script = None
        self.is_running = False
        self.current_device_id = None
        self.frida_process = None  # subprocess.Popen 句柄
        self._injection_id = 0  # 计数，防止旧线程的 injection_done 干扰新注入

        # 消息队列（线程安全）
        self.msg_queue = queue.Queue()

        # 设置主题样式
        self._setup_style()

        # 构建 UI
        self._create_toolbar()
        self._create_main_layout()
        self._create_status_bar()

        # 启动消息处理循环
        self._process_queue()

        # 窗口关闭时清理
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

        # 自动加载脚本库
        if os.path.exists(self.script_folder):
            self._load_script_list()
            short = self.script_folder if len(self.script_folder) <= 30 else "..." + self.script_folder[-27:]
            self.lbl_script_path.config(text=short)

        # 启动定时自动保存日志
        self.root.after(60000, self._start_auto_save)

        # 检查 frida 是否可用
        if not FRIDA_AVAILABLE:
            self._add_log("[WARN] frida-python 未安装，请执行: pip install frida-tools", "warn")
            self._add_log("[WARN] 设备管理功能将不可用", "warn")
        else:
            self._add_log(f"[INFO] Frida 版本: {frida.__version__}", "info")
            self._refresh_devices()

    # ==================== 样式设置 ====================
    def _setup_style(self):
        style = ttk.Style()
        style.theme_use('clam')
        style.configure('Toolbar.TFrame', background='#e8e8e8')
        style.configure('Status.TLabel', font=('Arial', 9))
        style.configure('Inject.TButton', font=('Arial', 11, 'bold'), background='#4CAF50')
        style.configure('Stop.TButton', font=('Arial', 11, 'bold'), background='#F44336')

    # ==================== 配置持久化 ====================
    def _config_path(self):
        # PyInstaller 打包后 sys.frozen=True，exe 路径在 sys.executable
        if getattr(sys, 'frozen', False):
            base_dir = os.path.dirname(sys.executable)
        else:
            base_dir = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(base_dir, "config.json")

    def _load_config(self):
        try:
            config_path = self._config_path()
            if os.path.exists(config_path):
                with open(config_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
        except Exception:
            pass
        return {}

    def _save_config(self):
        config = {
            'script_folder': self.script_folder,
            'log_folder': self.log_folder,
        }
        try:
            with open(self._config_path(), 'w', encoding='utf-8') as f:
                json.dump(config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def _browse_log_folder(self):
        folder = filedialog.askdirectory(title="选择日志保存目录")
        if folder:
            self.log_folder = folder
            self.log_folder_var.set(folder)
            self._save_config()

    # ==================== 工具栏 ====================
    def _create_toolbar(self):
        toolbar = ttk.Frame(self.root, style='Toolbar.TFrame')
        toolbar.pack(fill=tk.X, padx=5, pady=(5, 0))

        # 设备选择
        ttk.Label(toolbar, text="设备:").pack(side=tk.LEFT, padx=(5, 2))
        self.device_combo = ttk.Combobox(toolbar, width=30, state="readonly")
        self.device_combo.pack(side=tk.LEFT, padx=2)
        self.device_combo.bind("<<ComboboxSelected>>", self._on_device_selected)

        self.btn_refresh = ttk.Button(toolbar, text="刷新设备", command=self._refresh_devices)
        self.btn_refresh.pack(side=tk.LEFT, padx=5)

        # 模式选择
        ttk.Label(toolbar, text="模式:").pack(side=tk.LEFT, padx=(10, 2))
        self.mode_var = tk.StringVar(value="attach")
        self.radio_attach = ttk.Radiobutton(toolbar, text="Attach", variable=self.mode_var, value="attach")
        self.radio_attach.pack(side=tk.LEFT, padx=2)
        self.radio_spawn = ttk.Radiobutton(toolbar, text="Spawn", variable=self.mode_var, value="spawn")
        self.radio_spawn.pack(side=tk.LEFT, padx=2)

        # 脚本文件夹
        self.btn_script_folder = ttk.Button(toolbar, text="脚本文件夹", command=self._select_script_folder)
        self.btn_script_folder.pack(side=tk.RIGHT, padx=5)

        self.lbl_script_path = ttk.Label(toolbar, text="", width=25, anchor=tk.E)
        self.lbl_script_path.pack(side=tk.RIGHT, padx=2)

    # ==================== 主布局 ====================
    def _create_main_layout(self):
        main_pw = ttk.PanedWindow(self.root, orient=tk.HORIZONTAL)
        main_pw.pack(fill=tk.BOTH, expand=True, padx=5, pady=5)

        # 左侧面板 - 进程 + 脚本
        left_frame = ttk.Frame(main_pw, width=280)
        main_pw.add(left_frame, weight=0)
        self._create_left_panel(left_frame)

        # 中央面板 - frida 输出
        center_frame = ttk.Frame(main_pw, width=700)
        main_pw.add(center_frame, weight=1)
        self._create_center_panel(center_frame)

    # ==================== 左侧面板 ====================
    def _create_left_panel(self, parent):
        # 进程管理区
        proc_frame = ttk.LabelFrame(parent, text="进程管理")
        proc_frame.pack(fill=tk.X, pady=(0, 5))

        # 搜索
        search_frame = ttk.Frame(proc_frame)
        search_frame.pack(fill=tk.X, padx=5, pady=3)
        self.proc_search_var = tk.StringVar()
        self.proc_search_var.trace_add("write", lambda *a: self._filter_processes())
        self.proc_search_entry = ttk.Entry(search_frame, textvariable=self.proc_search_var)
        self.proc_search_entry.pack(fill=tk.X, side=tk.LEFT, expand=True)
        ttk.Label(search_frame, text="搜索").pack(side=tk.RIGHT, padx=3)

        # 进程列表
        list_frame = ttk.Frame(proc_frame)
        list_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=3)
        scrollbar = ttk.Scrollbar(list_frame)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.process_listbox = tk.Listbox(list_frame, yscrollcommand=scrollbar.set)
        self.process_listbox.pack(fill=tk.BOTH, expand=True)
        scrollbar.config(command=self.process_listbox.yview)
        self.process_listbox.bind("<Double-Button-1>", lambda e: self._on_process_double_click())

        ttk.Button(proc_frame, text="刷新进程", command=self._refresh_processes).pack(fill=tk.X, padx=5, pady=3)

        # 脚本管理区
        script_frame = ttk.LabelFrame(parent, text="脚本库 (.js)")
        script_frame.pack(fill=tk.BOTH, expand=True, pady=(5, 0))

        tree_frame = ttk.Frame(script_frame)
        tree_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=3)
        self.script_tree = ttk.Treeview(tree_frame, show="tree", selectmode="browse")
        tree_scroll = ttk.Scrollbar(tree_frame, command=self.script_tree.yview)
        self.script_tree.config(yscrollcommand=tree_scroll.set)
        self.script_tree.pack(fill=tk.BOTH, expand=True, side=tk.LEFT)
        tree_scroll.pack(fill=tk.Y, side=tk.RIGHT)
        self.script_tree.bind("<Double-Button-1>", lambda e: self._on_script_double_click())

        btn_frame = ttk.Frame(script_frame)
        btn_frame.pack(fill=tk.X, padx=5, pady=3)
        self.btn_inject = ttk.Button(btn_frame, text="开始注入", command=self._start_injection, style='Inject.TButton')
        self.btn_inject.pack(fill=tk.X, side=tk.LEFT, expand=True, padx=(0, 2))
        self.btn_stop = ttk.Button(btn_frame, text="停止Hook", command=self._stop_injection, style='Stop.TButton')
        self.btn_stop.pack(fill=tk.X, side=tk.RIGHT, expand=True, padx=(2, 0))
        self.btn_stop.state(['disabled'])

    # ==================== 中央面板 - 左右分割 ====================
    def _create_center_panel(self, parent):
        center_pw = ttk.PanedWindow(parent, orient=tk.HORIZONTAL)
        center_pw.pack(fill=tk.BOTH, expand=True)

        # 左侧：Frida 输出
        left_frame = ttk.Frame(center_pw, width=500)
        center_pw.add(left_frame, weight=1)
        self._create_frida_output_tab(left_frame)

        # 右侧：ADB Shell
        right_frame = ttk.Frame(center_pw, width=400)
        center_pw.add(right_frame, weight=1)
        self._create_adb_shell_tab(right_frame)

    def _create_frida_output_tab(self, parent):
        log_frame = ttk.LabelFrame(parent, text="日志/Frida 输出")
        log_frame.pack(fill=tk.BOTH, expand=True)

        # 顶部工具栏：保存目录 + 清空
        top_bar = ttk.Frame(log_frame)
        top_bar.pack(fill=tk.X, padx=5, pady=3)
        ttk.Label(top_bar, text="保存目录:").pack(side=tk.LEFT, padx=(0, 3))
        self.log_folder_var = tk.StringVar(value=self.log_folder)
        self.log_folder_entry = ttk.Entry(top_bar, textvariable=self.log_folder_var)
        self.log_folder_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=2)
        ttk.Button(top_bar, text="浏览", command=self._browse_log_folder).pack(side=tk.LEFT, padx=2)
        ttk.Button(top_bar, text="清空", command=self._clear_log).pack(side=tk.LEFT, padx=2)
        ttk.Button(top_bar, text="自动滚动", command=self._toggle_autoscroll).pack(side=tk.LEFT, padx=2)

        # 日志输出区（暗色终端风格）
        log_text_frame = ttk.Frame(log_frame)
        log_text_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=3)
        self.log_text = tk.Text(log_text_frame, bg="#1e1e1e", fg="#d4d4d4",
                                 insertbackground="white", font=("Consolas", 10),
                                 wrap=tk.WORD)
        log_scroll = ttk.Scrollbar(log_text_frame, command=self.log_text.yview)
        self.log_text.config(yscrollcommand=log_scroll.set)
        self.log_text.pack(fill=tk.BOTH, expand=True, side=tk.LEFT)
        log_scroll.pack(fill=tk.Y, side=tk.RIGHT)

        # 日志颜色 tags
        self.log_text.tag_config("info", foreground="#6A9955")
        self.log_text.tag_config("warn", foreground="#CE9178")
        self.log_text.tag_config("error", foreground="#F44747")

    # ==================== ADB Shell (持久交互终端) ====================
    def _create_adb_shell_tab(self, parent):
        shell_frame = ttk.LabelFrame(parent, text="ADB Shell")
        shell_frame.pack(fill=tk.BOTH, expand=True)

        # 设备信息行
        info_frame = ttk.Frame(shell_frame)
        info_frame.pack(fill=tk.X, padx=5, pady=3)
        ttk.Label(info_frame, text="设备:").pack(side=tk.LEFT, padx=(0, 3))
        self.lbl_adb_device = ttk.Label(info_frame, text="(未选择设备)", foreground="gray")
        self.lbl_adb_device.pack(side=tk.LEFT)
        self.btn_adb_connect = ttk.Button(info_frame, text="连接 Shell", command=self._connect_adb_shell)
        self.btn_adb_connect.pack(side=tk.RIGHT, padx=2)
        self.btn_adb_disconnect = ttk.Button(info_frame, text="断开", command=self._disconnect_adb_shell,
                                              state=tk.DISABLED)
        self.btn_adb_disconnect.pack(side=tk.RIGHT, padx=2)
        ttk.Button(info_frame, text="清空", command=self._clear_adb_output).pack(side=tk.RIGHT, padx=2)

        # 终端输出区
        output_frame = ttk.Frame(shell_frame)
        output_frame.pack(fill=tk.BOTH, expand=True, padx=5, pady=3)
        self.adb_output = tk.Text(output_frame, bg="#1e1e1e", fg="#4ec9b0",
                                   insertbackground="white", font=("Consolas", 10),
                                   wrap=tk.WORD)
        adb_scroll = ttk.Scrollbar(output_frame, command=self.adb_output.yview)
        self.adb_output.config(yscrollcommand=adb_scroll.set)
        self.adb_output.pack(fill=tk.BOTH, expand=True, side=tk.LEFT)
        adb_scroll.pack(fill=tk.Y, side=tk.RIGHT)

        # 颜色 tags
        self.adb_output.tag_config("cmd", foreground="#569CD6")
        self.adb_output.tag_config("error", foreground="#F44747")

        # 绑定键盘事件
        self.adb_output.bind("<Return>", self._on_adb_enter)
        self.adb_output.bind("<Key>", self._on_adb_key)
        self.adb_output.bind("<Control-h>", self._on_adb_key)  # 禁止在历史区域回删
        self.adb_output.bind("<Tab>", self._on_adb_tab)       # Tab 自动补全

        # 终端状态
        self._adb_proc = None       # 持久化 adb shell 子进程
        self._adb_reader = None     # stdout 读取线程
        self._adb_busy = False      # 命令执行中
        self._adb_input_start = "1.0"  # 当前输入行起始位置
        self._adb_hostname = ""     # 设备主机名（用于提示符）

    def _connect_adb_shell(self):
        """启动持久化 adb shell 进程"""
        serial = self._get_adb_serial()
        if not serial:
            self._adb_append("[ERROR] 请先选择 Android 设备\n", "error")
            return

        if self._adb_proc is not None:
            self._adb_append("[INFO] Shell 已连接\n")
            return

        try:
            # 不使用 -t，避免 PTY cooked 模式的回显/行编辑干扰
            self._adb_proc = subprocess.Popen(
                ["adb", "-s", serial, "shell"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                bufsize=0,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )

            self.btn_adb_connect.state(['disabled'])
            self.btn_adb_disconnect.state(['!disabled'])
            self.lbl_adb_device.config(text=f"{serial} (已连接)", foreground="green")
            self._adb_append("[INFO] 正在连接 shell...\n")
            self._adb_busy = True

            self._adb_reader = threading.Thread(target=self._read_adb_stdout, daemon=True)
            self._adb_reader.start()

            threading.Thread(target=self._init_adb_shell, daemon=True).start()

        except FileNotFoundError:
            self._adb_append("[ERROR] adb 未找到，请安装 Android SDK Platform-Tools\n", "error")
        except Exception as e:
            self._adb_append(f"[ERROR] 连接失败: {e}\n", "error")

    def _init_adb_shell(self):
        """后台线程：获取主机名并插入提示符"""
        import time
        time.sleep(0.5)
        try:
            if self._adb_proc and self._adb_proc.poll() is None:
                # 获取主机名（只运行一次）
                self._adb_proc.stdin.write(b"echo __ADB_HOST__$(getprop ro.product.device 2>/dev/null || echo android)__ADB_HOST__\n")
                self._adb_proc.stdin.write(b"echo __ADB_READY__\n")
                self._adb_proc.stdin.flush()
        except Exception:
            pass

    def _disconnect_adb_shell(self):
        """断开 adb shell"""
        if self._adb_proc:
            try:
                self._adb_proc.stdin.write(b"exit\n")
                self._adb_proc.stdin.flush()
                self._adb_proc.stdin.close()
            except Exception:
                pass
            try:
                if sys.platform == "win32":
                    subprocess.run(["taskkill", "/F", "/T", "/PID", str(self._adb_proc.pid)],
                                   capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                else:
                    self._adb_proc.terminate()
            except Exception:
                pass
            self._adb_proc = None
            self._adb_reader = None
            self._adb_busy = False

        self.btn_adb_connect.state(['!disabled'])
        self.btn_adb_disconnect.state(['disabled'])
        self.lbl_adb_device.config(text=self._get_adb_serial() or "(未选择设备)", foreground="gray")
        self._adb_append("\n--- 已断开 ---\n")

    def _read_adb_stdout(self):
        """后台线程：读取 stdout 原始字节，按行分割，过滤标记"""
        proc = self._adb_proc
        if proc is None:
            return
        try:
            leftover = b""
            while True:
                chunk = proc.stdout.read(4096)
                if not chunk:
                    break
                leftover += chunk
                while b"\n" in leftover:
                    line_bytes, leftover = leftover.split(b"\n", 1)
                    try:
                        line = line_bytes.decode("utf-8", errors="replace")
                    except Exception:
                        line = str(line_bytes)
                    # 检测命令完成标记: __ADB_DONE__:/data/xxx
                    m = re.match(r'__ADB_DONE__:(.*)', line.strip())
                    if m:
                        self.msg_queue.put(("adb_done", m.group(1)))
                        continue
                    # 包含标记但不是有效格式 = PTY 回显或其他, 过滤
                    if "__ADB_DONE__" in line:
                        continue
                    if line.strip() == "__ADB_READY__":
                        self.msg_queue.put(("adb_ready", None))
                        continue
                    if "__ADB_READY__" in line:
                        continue  # 过滤 PTY 回显
                    # 捕获主机名
                    m = re.search(r'__ADB_HOST__(.+?)__ADB_HOST__', line)
                    if m:
                        self.msg_queue.put(("adb_hostname", m.group(1).strip()))
                        continue
                    self.msg_queue.put(("adb_output", (line + "\n", None)))
            # 发送剩余数据
            if leftover:
                try:
                    line = leftover.decode("utf-8", errors="replace")
                except Exception:
                    line = str(leftover)
                m = re.match(r'__ADB_DONE__:(.*)', line.strip())
                if m:
                    self.msg_queue.put(("adb_done", m.group(1)))
                elif line.strip() == "__ADB_READY__":
                    self.msg_queue.put(("adb_ready", None))
                else:
                    self.msg_queue.put(("adb_output", (line, None)))
        except Exception as e:
            self.msg_queue.put(("adb_output", (f"\n[reader: {e}]\n", None)))
        finally:
            self.msg_queue.put(("adb_disconnected", None))

    def _on_adb_key(self, event):
        """键盘事件：引导光标到输入区域"""
        if self._adb_busy and event.keysym not in ("Left", "Right", "Up", "Down",
                                                    "Home", "End", "Prior", "Next",
                                                    "Shift_L", "Shift_R", "Control_L", "Control_R",
                                                    "Alt_L", "Alt_R", "Tab", "Escape"):
            return "break"

        input_line = self._adb_input_start

        # 禁止在只读区域删除内容
        if event.keysym in ("BackSpace", "Delete"):
            # 如果有选区，阻止选区涉及只读区域
            sel = None
            try:
                sel = self.adb_output.tag_ranges(tk.SEL)
            except tk.TclError:
                pass
            if sel:
                if self.adb_output.compare(sel[0], "<", input_line):
                    return "break"
            else:
                # 检查光标位置
                if self.adb_output.compare("insert", "<=", input_line):
                    return "break"
            return None

        # 禁止在只读区域输入/粘贴字符，只允许光标浏览
        if event.char and event.char.isprintable():
            if self.adb_output.compare("insert", "<", input_line):
                self.adb_output.mark_set("insert", tk.END)

        # 将光标限在最后一行的输入区
        if self.adb_output.compare("insert", "<", input_line):
            self.adb_output.mark_set("insert", tk.END)
        return None

    def _on_adb_enter(self, event):
        """回车键：发送当前输入行到 adb shell"""
        if self._adb_busy:
            return "break"

        # 首次连接：自动调起
        if self._adb_proc is None:
            self._connect_adb_shell()
            return "break"

        # 进程已死，不再自动重连；提示用户手动重连
        if self._adb_proc.poll() is not None:
            self._adb_append("\n[ERROR] Shell 已断开，请点击'连接 Shell'重新连接\n", "error")
            return "break"

        # 获取当前行文本
        input_start = self._adb_input_start
        line_text = self.adb_output.get(input_start, tk.END).rstrip("\n\r")

        # 提取命令：去掉 shell 提示符（格式: anything ending with # or $）
        cmd = re.sub(r'^.*[#$]\s*', '', line_text).strip()

        if not cmd:
            # 空行，发送空回车保持连接活跃
            try:
                self._adb_proc.stdin.write(b"\n")
                self._adb_proc.stdin.flush()
            except Exception:
                pass
            return "break"

        # 在终端中换行（命令回显由 shell 自身处理）
        self.adb_output.insert(tk.END, "\n")

        try:
            # 追加标记 + $PWD 用于检测命令完成
            full_cmd = f'{cmd};echo __ADB_DONE__:$PWD\n'
            self._adb_proc.stdin.write(full_cmd.encode("utf-8"))
            self._adb_proc.stdin.flush()
            self._adb_busy = True
        except Exception as e:
            self._adb_append(f"[ERROR] 发送失败: {e}\n", "error")

        return "break"

    def _on_adb_tab(self, event):
        """Tab 自动补全目录/文件"""
        if self._adb_busy or self._adb_proc is None or self._adb_proc.poll() is not None:
            return "break"

        # 获取输入行提示符后的文本，到光标位置
        start = self._adb_input_start
        cursor = self.adb_output.index(tk.INSERT)
        # 从输入起始到光标位置
        text = self.adb_output.get(start, cursor)

        # 去掉提示符（anything ending with # or $）
        cmd_prefix = re.sub(r'^.*[#$]\s*', '', text)

        if not cmd_prefix:
            return "break"

        # 找到光标处的最后一个「词」
        # 按空白分割，最后一个 token 即为需要补全的部分
        tokens = re.split(r'(\s+)', cmd_prefix)
        partial = tokens[-1] if tokens else ""

        if partial == "" and not cmd_prefix.endswith(" "):
            # 光标紧跟在最后一个token之后，补全最后一个token
            pass
        elif partial == "" and cmd_prefix.endswith(" "):
            # 空格后，显示当前目录内容
            partial = ""

        # 重新获取完整行文本（从 input_start 到行尾），用于计算替换范围
        full_line = self.adb_output.get(start, tk.END).rstrip("\n\r")
        cmd_full = re.sub(r'^.*[#$]\s*', '', full_line)

        # 找到 partial 在完整命令文本中的位置
        idx = cmd_full.rfind(partial) if partial else len(cmd_full)
        replace_start = f"{start}+{len(full_line) - len(cmd_full) + idx}c"
        replace_end = f"{start}+{len(full_line) - len(cmd_full) + idx + len(partial)}c"

        # 确定前缀目录 (解析相对/绝对路径，用纯字符串避免 os.path 跨平台问题)
        pwd = getattr(self, '_adb_pwd', '/') or '/'
        if partial.startswith("/"):
            last_slash = partial.rfind("/")
            dir_part = partial[:last_slash] or "/"
            base_part = partial[last_slash + 1:]
        else:
            last_slash = partial.rfind("/")
            if last_slash >= 0:
                # 相对路径含目录: ./data/f 或 data/sub/f
                rel_dir = partial[:last_slash]
                dir_part = pwd.rstrip("/") + "/" + rel_dir
                base_part = partial[last_slash + 1:]
            else:
                dir_part = pwd.rstrip("/") or "/"
                base_part = partial

        # 执行 adb ls 获取匹配项
        serial = self._get_adb_serial()
        if not serial:
            return "break"

        import threading
        cmd_text = cmd_full  # 保存原命令，多匹配时恢复用
        def _do_complete():
            try:
                escaped = dir_part.replace("'", "'\\''")
                # 列出该目录所有条目，在 Python 中根据 prefix 过滤
                cmd = ['adb', '-s', serial, 'shell', f"ls -a '{escaped}'"]
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=5,
                                        creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
                lines = result.stdout.strip().split("\n")
                stderr_output = result.stderr.strip()
                # 过滤：只保留以 base_part 开头的条目
                matches = [name for name in lines
                           if name and name.startswith(base_part) and name not in (".", "..")]
                self.msg_queue.put(("adb_tab_complete",
                    (partial, replace_start, replace_end, "\n".join(sorted(matches)),
                     dir_part, base_part, cmd_text, stderr_output)))
            except Exception as e:
                self.msg_queue.put(("adb_tab_complete",
                    (partial, replace_start, replace_end, "", dir_part, base_part, cmd_text, str(e))))

        threading.Thread(target=_do_complete, daemon=True).start()
        return "break"

    def _apply_tab_completion(self, partial, rpl_start, rpl_end, stdout, dir_part, base_part, cmd_text, stderr_output=""):
        """应用 tab 补全结果"""
        if stderr_output:
            self._adb_append(f"[WARN] {stderr_output}\n", "error")

        if not stdout:
            self.root.bell()
            return

        matches = sorted(stdout.split("\n"))
        # 过滤：忽略空行和以 . 开头的隐藏文件（除非 base_part 以 . 开头）
        matches = [m for m in matches if m and (base_part.startswith(".") or not m.startswith("."))]

        if not matches:
            self.root.bell()
            return

        if len(matches) == 1:
            # 唯一匹配，用 base_part 长度切 suffix（matches 是 basename）
            suffix = matches[0][len(base_part):]
            import threading
            def _check_dir():
                try:
                    serial = self._get_adb_serial()
                    # 构造完整路径（纯字符串拼接）
                    if partial.startswith("/"):
                        last = partial.rfind("/")
                        parent = partial[:last] or "/"
                        full = f"{parent}/{matches[0]}"
                    else:
                        last = partial.rfind("/")
                        pwd = getattr(self, '_adb_pwd', '/') or '/'
                        if last >= 0:
                            parent = partial[:last]
                            full = f"{pwd.rstrip('/')}/{parent}/{matches[0]}"
                        else:
                            full = f"{pwd.rstrip('/')}/{matches[0]}"
                    r = subprocess.run(['adb', '-s', serial, 'shell', f"test -d '{full}' && echo DIR"],
                                      capture_output=True, text=True, timeout=3,
                                      creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
                    is_dir = r.stdout.strip() == "DIR"
                    self.msg_queue.put(("adb_tab_apply", (rpl_start, rpl_end, suffix, is_dir)))
                except Exception:
                    self.msg_queue.put(("adb_tab_apply", (rpl_start, rpl_end, suffix, False)))
            threading.Thread(target=_check_dir, daemon=True).start()
        else:
            # 多个匹配
            # 如果有公共前缀超过已输入部分，先补全到公共前缀
            common = os.path.commonprefix(matches)
            if common and len(common) > len(base_part):
                suffix = common[len(base_part):]
                self.adb_output.replace(rpl_start, rpl_end, partial + suffix)
                self.adb_output.mark_set("insert", tk.END)
            # 显示匹配列表
            self.adb_output.insert(tk.END, "\n")
            self.adb_output.insert(tk.END, "  " + "  ".join(matches) + "\n")
            # 重新插入提示符 + 原命令
            host = self._adb_hostname or "android"
            pwd = getattr(self, '_adb_pwd', '/') or '/'
            prompt = f"{host}:{pwd} $ "
            self.adb_output.insert(tk.END, prompt + cmd_text)
            self.adb_output.see(tk.END)
            self.adb_output.mark_set("insert", tk.END)
            self._adb_input_start = self.adb_output.index("end-1c linestart")

    def _apply_tab_result(self, rpl_start, rpl_end, suffix, is_dir):
        """应用 tab 补全结果（检查目录后回调）"""
        self.adb_output.replace(rpl_start, rpl_end, self.adb_output.get(rpl_start, rpl_end) + suffix)
        if is_dir and not suffix.endswith("/"):
            self.adb_output.insert(tk.INSERT, "/")
        self.adb_output.mark_set("insert", tk.END)

    def _adb_insert_prompt(self):
        """手动插入提示符到终端"""
        host = self._adb_hostname or "android"
        pwd = getattr(self, '_adb_pwd', '/') or '/'
        prompt = f"{host}:{pwd} $ "
        self.adb_output.insert(tk.END, prompt)
        self.adb_output.see(tk.END)
        self.adb_output.mark_set("insert", tk.END)
        self._adb_input_start = self.adb_output.index("end-1c linestart")
        self.adb_output.edit_modified(False)

    def _adb_append(self, text, tag=None):
        """追加输出文本（主线程）"""
        text = text.replace("\r", "")
        text = re.sub(r'\x1b\[[0-9;]*[a-zA-Z]', '', text)
        self.adb_output.insert(tk.END, text, tag if tag else ())
        self.adb_output.see(tk.END)
        # 将输入光标移到末尾，确保用户在新提示符后输入
        self.adb_output.mark_set("insert", tk.END)
        self._adb_input_start = self.adb_output.index("end-1c linestart")

    def _clear_adb_output(self):
        self.adb_output.delete(1.0, tk.END)
        self._adb_input_start = "1.0"
        self._adb_hostname = ""

    def _get_adb_serial(self):
        """从 frida device_id 提取 ADB serial"""
        device_id = (self.current_device_id or "").strip()
        if not device_id or device_id == "local":
            return None
        if device_id.startswith("adb:"):
            return device_id[4:]
        return device_id

    # ==================== 状态栏 ====================
    def _create_status_bar(self):
        status_bar = ttk.Frame(self.root, relief=tk.SUNKEN)
        status_bar.pack(fill=tk.X, side=tk.BOTTOM, padx=1, pady=1)

        self.lbl_device_status = ttk.Label(status_bar, text="设备: 未连接", style='Status.TLabel')
        self.lbl_device_status.pack(side=tk.LEFT, padx=5)

        self.lbl_frida_ver = ttk.Label(status_bar, text="Frida: N/A", style='Status.TLabel')
        self.lbl_frida_ver.pack(side=tk.LEFT, padx=10)

        self.lbl_inject_status = ttk.Label(status_bar, text="状态: 就绪", style='Status.TLabel')
        self.lbl_inject_status.pack(side=tk.LEFT, padx=10)

        self.lbl_env = ttk.Label(status_bar, text=f"环境: {sys.prefix}", style='Status.TLabel')
        self.lbl_env.pack(side=tk.LEFT, padx=10)

        self.lbl_time = ttk.Label(status_bar, text="", style='Status.TLabel')
        self.lbl_time.pack(side=tk.RIGHT, padx=5)
        self._update_time()

    # ==================== 设备管理 ====================
    def _refresh_devices(self):
        """刷新设备列表"""
        if not FRIDA_AVAILABLE:
            self._add_log("[WARN] frida 不可用", "warn")
            return

        self._add_log("[INFO] 正在搜索设备...", "info")
        threading.Thread(target=self._do_refresh_devices, daemon=True).start()

    def _do_refresh_devices(self):
        try:
            devices = frida.enumerate_devices()
            self.msg_queue.put(("devices", devices))
        except Exception as e:
            self.msg_queue.put(("log", ("error", f"[ERROR] 获取设备失败: {e}")))

    def _on_device_selected(self, event=None):
        selection = self.device_combo.get()
        if selection and "(" in selection:
            self.current_device_id = selection.split("(")[-1].strip(")")
            self._add_log(f"[INFO] 选中设备: {selection}", "info")
            self._update_status_bar()
            self._refresh_processes()
            # 更新 ADB Shell 设备标签
            serial = self._get_adb_serial()
            if serial:
                self.lbl_adb_device.config(text=serial, foreground="green")
            else:
                self.lbl_adb_device.config(text="(本地设备，不支持 ADB)", foreground="gray")

    def _refresh_processes(self):
        if not self.current_device_id or not FRIDA_AVAILABLE:
            return
        self._add_log("[INFO] 正在获取进程列表...", "info")
        threading.Thread(target=self._do_refresh_processes, daemon=True).start()

    def _do_refresh_processes(self):
        try:
            device = frida.get_device(self.current_device_id)
            processes = device.enumerate_processes()
            # 同时获取应用列表，用于 spawn 模式获取包名
            pkg_map = {}
            try:
                apps = device.enumerate_applications()
                for app in apps:
                    if app.pid != 0:
                        pkg_map[app.pid] = app.identifier
            except Exception:
                pass
            self.msg_queue.put(("processes", (processes, pkg_map)))
        except Exception as e:
            self.msg_queue.put(("log", ("error", f"[ERROR] 获取进程失败: {e}")))

    def _filter_processes(self):
        query = self.proc_search_var.get().strip().lower()
        self.process_listbox.delete(0, tk.END)
        if hasattr(self, '_all_processes'):
            pkg_map = getattr(self, '_pkg_map', {})
            filtered = [p for p in self._all_processes
                        if query in p.name.lower()
                        or query in str(p.pid)
                        or query in pkg_map.get(p.pid, "").lower()]
            for p in filtered:
                pkg = pkg_map.get(p.pid, "")
                if pkg and pkg != p.name:
                    # 显示包名和进程名: 中青看点 [cn.youth.news] (2904)
                    self.process_listbox.insert(tk.END, f"{p.name} [{pkg}] ({p.pid})")
                else:
                    self.process_listbox.insert(tk.END, f"{p.name} ({p.pid})")

    def _on_process_double_click(self):
        selected = self.process_listbox.curselection()
        if selected:
            idx = selected[0]
            text = self.process_listbox.get(idx)
            self.selected_process = text
            self._add_log(f"[INFO] 选中进程: {text}", "info")

    def _on_script_double_click(self):
        """双击加载脚本"""
        self._start_injection()

    # ==================== 脚本管理 ====================
    def _select_script_folder(self):
        folder = filedialog.askdirectory(title="选择脚本文件夹")
        if folder:
            self.script_folder = folder
            self.lbl_script_path.config(text=folder[-30:] if len(folder) > 30 else folder)
            self._save_config()
            self._load_script_list()

    def _load_script_list(self):
        """加载脚本库到 Treeview，支持多级文件夹展开/回收"""
        # 清空现有节点
        for item in self.script_tree.get_children():
            self.script_tree.delete(item)

        if not os.path.exists(self.script_folder):
            return

        # 递归构建树
        def build_tree(parent_path, parent_iid):
            try:
                entries = sorted(os.listdir(parent_path))
            except PermissionError:
                return

            # 先插入子目录，再插入 .js 文件
            dirs = []
            files = []
            for entry in entries:
                full = os.path.join(parent_path, entry)
                if os.path.isdir(full):
                    dirs.append(entry)
                elif entry.endswith('.js'):
                    files.append(entry)

            for d in dirs:
                full = os.path.join(parent_path, d)
                node_iid = self.script_tree.insert(parent_iid, tk.END, iid=full, text=d, open=False)
                build_tree(full, node_iid)

            for f in files:
                full = os.path.join(parent_path, f)
                self.script_tree.insert(parent_iid, tk.END, iid=full, text=f, open=False)

        build_tree(self.script_folder, "")

        # 统计 .js 文件数
        count = 0
        for root, dirs, files in os.walk(self.script_folder):
            count += sum(1 for f in files if f.endswith('.js'))
        self._add_log(f"[INFO] 加载了 {count} 个脚本文件", "info")

    # ==================== 注入控制 ====================
    def _start_injection(self):
        if self.is_running:
            messagebox.showwarning("提示", "已有脚本正在运行")
            return

        if not FRIDA_AVAILABLE:
            messagebox.showerror("错误", "frida-python 未安装")
            return

        if not self.current_device_id:
            messagebox.showwarning("提示", "请先选择设备")
            return

        # 获取选中的脚本
        selected = self.script_tree.selection()
        if not selected:
            messagebox.showwarning("提示", "请先选择脚本文件")
            return
        script_path = selected[0]  # iid 即完整路径
        if not script_path.endswith('.js'):
            messagebox.showwarning("提示", "请选择一个 .js 脚本文件")
            return
        script_display = os.path.basename(script_path)

        # 获取进程名
        proc_text = getattr(self, 'selected_process', None)
        if not proc_text:
            # 兜底：尝试从列表直接获取选中项
            proc_selected = self.process_listbox.curselection()
            if proc_selected:
                proc_text = self.process_listbox.get(proc_selected[0])
        if not proc_text:
            messagebox.showwarning("提示", "请双击选择目标进程")
            return

        # 解析进程信息: "AppName [pkg] (PID)" 或 "AppName (PID)"
        pkg_match = re.match(r'^(.+?)\s*\[(.+?)\]\s*\((\d+)\)$', proc_text)
        if pkg_match:
            # 格式: 中青看点 [cn.youth.news] (2904)
            pkg_name = pkg_match.group(2)  # cn.youth.news
            pid = pkg_match.group(3)       # 2904
        elif "(" in proc_text:
            pkg_name = proc_text.split("(")[0].strip()
            pid = proc_text.split("(")[-1].strip(")")
        else:
            pkg_name = proc_text
            pid = proc_text

        mode = self.mode_var.get()

        self.is_running = True
        self.btn_inject.state(['disabled'])
        self.btn_stop.state(['!disabled'])
        self._update_status_bar("运行中")

        self._add_log(f"[INFO] 开始注入: {script_display} -> {proc_text}", "info")
        if mode == "spawn":
            self._add_log(f"[INFO] 模式: Spawn (应用启动时注入) 包名={pkg_name}", "info")

        self._injection_id += 1
        inj_id = self._injection_id

        threading.Thread(target=self._do_injection,
                         args=(script_path, pid, pkg_name, mode, inj_id),
                         daemon=True).start()

    def _ensure_adb_forward(self):
        """确保 ADB 端口转发已设置（27042, 27043）"""
        # 尝试从已枚举设备中找到 ADB 序列号
        adb_serial = None
        if hasattr(self, '_all_devices'):
            for d in self._all_devices:
                if d.id.startswith("adb:"):
                    adb_serial = d.id[4:]
                    break

        base_cmd = ["adb"]
        if adb_serial:
            base_cmd += ["-s", adb_serial]

        for port in ["27042", "27043"]:
            try:
                result = subprocess.run(
                    base_cmd + ["forward", f"tcp:{port}", f"tcp:{port}"],
                    capture_output=True, text=True, timeout=5,
                    creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
                )
                if result.returncode != 0:
                    err = result.stderr.strip()
                    if err:
                        self.msg_queue.put(("log", ("warn", f"[WARN] adb forward {port} 失败: {err}")))
                else:
                    # 静默成功，只在 stdout 有内容时记录
                    out = result.stdout.strip()
                    if out:
                        self.msg_queue.put(("log", ("info", f"[INFO] adb forward tcp:{port} -> tcp:{port}")))
            except FileNotFoundError:
                self.msg_queue.put(("log", ("warn", "[WARN] adb 未找到，跳过端口转发")))
                break
            except Exception as e:
                pass  # 静默忽略网络/超时等异常

    def _build_device_flag(self):
        """根据 current_device_id 构建 frida CLI 设备参数，返回列表（即使为空也表示有效）"""
        device_id = (self.current_device_id or "").lower()
        if not device_id or device_id == "local":
            return []
        if "usb" in device_id or device_id.startswith("adb:"):
            return ["-U"]
        if device_id.startswith("tcp:") or device_id.startswith("socket"):
            host = device_id.replace("tcp:", "").replace("socket:", "")
            return ["-H", host]
        # 默认当作设备 ID
        return ["-D", device_id]

    def _do_injection(self, script_path, pid, pkg_name, mode, inj_id):
        """使用 frida CLI 命令执行注入"""
        try:
            # 确保 ADB 端口转发
            self._ensure_adb_forward()

            # 构建设备参数
            device_flag = self._build_device_flag()

            # 构建 frida 命令
            if mode == "spawn":
                cmd = ["frida"] + device_flag + ["-f", pkg_name, "-l", script_path]
            else:
                cmd = ["frida"] + device_flag + ["-l", script_path, pid]

            self.msg_queue.put(("log", ("info", f"[CMD] {' '.join(cmd)}")))

            # spawn 模式需要 stdin 发送 %resume，attach 模式不需要
            use_stdin = (mode == "spawn")
            creationflags = 0
            if sys.platform == "win32":
                creationflags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
            self.frida_process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.PIPE if use_stdin else subprocess.DEVNULL,
                text=True,
                bufsize=1,
                creationflags=creationflags if creationflags else None,
                encoding='utf-8',
                errors='replace'
            )

            # spawn 模式：发送 %resume 让应用继续运行
            if use_stdin:
                try:
                    self.frida_process.stdin.write("%resume\n")
                    self.frida_process.stdin.flush()
                    self.frida_process.stdin.close()
                except Exception:
                    pass

            self.msg_queue.put(("log", ("info", "[INFO] Frida 进程已启动，等待输出...")))

            # 实时读取 stdout
            for line in self.frida_process.stdout:
                line = line.strip()
                if not line:
                    continue

                # 跳过 frida CLI 的空 REPL 提示符行: [Device::PID ]->
                if re.match(r'^\[.*::.*\]->\s*$', line):
                    continue

                # 解析 frida CLI 的 message: {...} data: ... 格式
                # 格式: [Device::PID ]-> message: {json} data: {...}
                msg_match = re.match(r'^(?:\[.*::.*\]->\s+)?message:\s*(\{.*\})\s*data:\s*(.+)$', line)
                if msg_match:
                    self.msg_queue.put(("log", ("info", line)))
                    # 提取并显示 send() 消息内容（简洁日志）
                    try:
                        parsed = json.loads(msg_match.group(1))
                        payload = parsed.get('payload', '')
                        if isinstance(payload, dict):
                            msg = payload.get('message', json.dumps(payload, ensure_ascii=False))
                            self.msg_queue.put(("log", ("info", "  -> " + str(msg)[:200])))
                        elif isinstance(payload, str):
                            self.msg_queue.put(("log", ("info", "  -> " + payload[:200])))
                    except (json.JSONDecodeError, TypeError):
                        pass
                    continue

                # 解析 frida CLI 的 console.log() 输出: [Device::PID ]-> xxx
                log_match = re.match(r'^\[.*::.*\]->\s+(.+)$', line)
                if log_match:
                    console_text = log_match.group(1)
                    self.msg_queue.put(("log", ("info", "  " + console_text)))
                    continue

                # 其他输出（frida banner、Attaching...、错误等）
                self.msg_queue.put(("log", ("info", line)))

            # 进程结束
            self.frida_process.wait()
            rc = self.frida_process.returncode
            self.msg_queue.put(("log", ("info", f"[INFO] Frida 进程已退出 (code={rc})")))

        except Exception as e:
            self.msg_queue.put(("log", ("error", f"[ERROR] 注入失败: {e}")))
        finally:
            self.frida_process = None
            self.msg_queue.put(("injection_done", inj_id))

    def _stop_injection(self):
        if not self.is_running:
            return
        self.is_running = False

        try:
            if self.frida_process and self.frida_process.poll() is None:
                self._add_log("[INFO] 正在终止 Frida 进程...", "info")
                if sys.platform == "win32":
                    # Windows: 结束整个进程树
                    subprocess.run(
                        ["taskkill", "/F", "/T", "/PID", str(self.frida_process.pid)],
                        capture_output=True,
                        creationflags=subprocess.CREATE_NO_WINDOW
                    )
                else:
                    self.frida_process.terminate()
                    try:
                        self.frida_process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        self.frida_process.kill()
        except Exception as e:
            self._add_log(f"[WARN] 停止异常: {e}", "warn")

        self.frida_process = None
        self.btn_inject.state(['!disabled'])
        self.btn_stop.state(['disabled'])
        self._update_status_bar("就绪")
        self._add_log("[INFO] Hook 已停止", "info")

    # ==================== 消息处理 ====================
    def _process_queue(self):
        """定期处理消息队列"""
        try:
            while True:
                item = self.msg_queue.get_nowait()
                msg_type, data = item[0], item[1]

                if msg_type == "log":
                    self._add_log(data[1], data[0])
                elif msg_type == "devices":
                    self._update_device_list(data)
                elif msg_type == "processes":
                    self._update_process_list(data[0], data[1])
                elif msg_type == "injection_done":
                    # 仅当是当前注入任务时更新 UI（防止旧线程干扰新注入）
                    if data == self._injection_id:
                        self.is_running = False
                        self.btn_inject.state(['!disabled'])
                        self.btn_stop.state(['disabled'])
                        self._update_status_bar("就绪")
                elif msg_type == "adb_output":
                    text, _widget = data
                    self._adb_append(text)
                elif msg_type == "adb_done":
                    # 命令执行完毕 → 手动插入提示符
                    self._adb_busy = False
                    self._adb_pwd = data  # data 是 $PWD 的值
                    self._adb_insert_prompt()
                elif msg_type == "adb_ready":
                    # Shell 初始化完成
                    self._adb_busy = False
                    self._adb_append("[INFO] Shell 就绪\n")
                    self._adb_insert_prompt()
                elif msg_type == "adb_hostname":
                    self._adb_hostname = data
                elif msg_type == "adb_tab_complete":
                    partial, rpl_start, rpl_end, stdout, dir_part, base_part, cmd_text, stderr_output = data
                    self._apply_tab_completion(partial, rpl_start, rpl_end, stdout, dir_part, base_part, cmd_text, stderr_output)
                elif msg_type == "adb_tab_apply":
                    rpl_start, rpl_end, suffix, is_dir = data
                    self._apply_tab_result(rpl_start, rpl_end, suffix, is_dir)
                elif msg_type == "adb_disconnected":
                    self._adb_busy = False
                    if self._adb_proc:
                        self._adb_proc = None
                    self.btn_adb_connect.state(['!disabled'])
                    self.btn_adb_disconnect.state(['disabled'])
                    serial = self._get_adb_serial()
                    self.lbl_adb_device.config(text=serial or "(未选择设备)", foreground="gray")
                    self._adb_append("\n--- Shell 已断开 ---\n")

        except queue.Empty:
            pass
        finally:
            self.root.after(100, self._process_queue)

    def _update_device_list(self, devices):
        self._all_devices = devices
        self.device_combo['values'] = [
            f"{d.name} ({d.id})" for d in devices
        ]
        if devices:
            self.device_combo.current(0)
            self._on_device_selected()
            self._add_log(f"[INFO] 发现 {len(devices)} 个设备", "info")
        else:
            self._add_log("[WARN] 未发现设备", "warn")

    def _update_process_list(self, processes, pkg_map):
        self._all_processes = processes
        self._pkg_map = pkg_map
        self._filter_processes()
        self._add_log(f"[INFO] 获取到 {len(processes)} 个进程", "info")

    # ==================== 日志管理 ====================
    def _add_log(self, message, level="info"):
        timestamp = datetime.datetime.now().strftime("%H:%M:%S")
        self.log_text.insert(tk.END, f"[{timestamp}] {message}\n", level)
        if hasattr(self, '_autoscroll') and self._autoscroll:
            self.log_text.see(tk.END)
        elif not hasattr(self, '_autoscroll'):
            self._autoscroll = True
            self.log_text.see(tk.END)

    def _clear_log(self):
        self.log_text.delete(1.0, tk.END)

    def _auto_save_log(self):
        """自动保存日志（无弹窗，静默执行）"""
        try:
            log_dir = self.log_folder_var.get().strip() or self.log_folder
            if not os.path.exists(log_dir):
                os.makedirs(log_dir)
            filename = self.startup_time.strftime("%Y%m%d_%H%M%S") + ".log"
            file_path = os.path.join(log_dir, filename)
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(self.log_text.get(1.0, tk.END))
        except Exception:
            pass  # 自动静默保存，忽略错误

    def _start_auto_save(self):
        """启动定时自动保存（每60秒）"""
        self._auto_save_log()
        self.root.after(60000, self._start_auto_save)

    def _toggle_autoscroll(self):
        if not hasattr(self, '_autoscroll'):
            self._autoscroll = True
        self._autoscroll = not self._autoscroll
        state = "开" if self._autoscroll else "关"
        self._add_log(f"[INFO] 自动滚动: {state}", "info")

    # ==================== 状态栏更新 ====================
    def _update_status_bar(self, status=None):
        if self.current_device_id:
            self.lbl_device_status.config(text=f"设备: {self.current_device_id}")
        else:
            self.lbl_device_status.config(text="设备: 未连接")

        if FRIDA_AVAILABLE:
            self.lbl_frida_ver.config(text=f"Frida: {frida.__version__}")

        if status:
            self.lbl_inject_status.config(text=f"状态: {status}")

    def _on_close(self):
        """窗口关闭时清理所有资源"""
        self._auto_save_log()
        self._disconnect_adb_shell()
        self._stop_injection()
        self.root.destroy()

    def _update_time(self):
        self.lbl_time.config(text=datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        self.root.after(1000, self._update_time)


if __name__ == "__main__":
    root = tk.Tk()
    app = FridaWorkstation(root)
    root.mainloop()
