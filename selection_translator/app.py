"""Tk user interface. Network calls run on worker threads and report through a queue."""
import queue
import threading
import tkinter as tk
from dataclasses import replace
from tkinter import ttk

from . import config, winapi
from .engines import ENGINES, LANGUAGES, TranslationError, make_engine
from .hotkey import canonical
from .textproc import normalize

FONT = ("Microsoft JhengHei UI", 11)
SMALL = ("Microsoft JhengHei UI", 9)


def place_popup(cursor, size, work, gap=16):
    """Top-left corner near the cursor with the whole window inside the work area."""
    (cx, cy), (width, height), (left, top, right, bottom) = cursor, size, work
    x = cx + gap if cx + gap + width <= right else cx - gap - width
    y = cy + gap if cy + gap + height <= bottom else cy - gap - height
    return max(left, min(x, right - width)), max(top, min(y, bottom - height))


class _Cancelled(Exception):
    pass


class App:
    def __init__(self, engine_factory=make_engine):
        self.settings = config.load()
        self._make_engine = engine_factory
        self.events = queue.Queue()
        self.source = ""
        self.notice = ""
        self._job = 0  # results of any older job are ignored
        self._pending_hotkey = None

        self.root = tk.Tk()
        self.root.title("選取翻譯")
        self.root.resizable(False, False)
        self.root.protocol("WM_DELETE_WINDOW", self.quit)
        self.root.option_add("*TCombobox*Listbox.font", SMALL)
        ttk.Style().configure(".", font=SMALL)
        self._build_settings()
        self._build_popup()
        self.hotkeys = winapi.HotkeyThread(self.settings.hotkey, self.events)
        self.hotkeys.start()
        self._timer = self.root.after(30, self._poll)

    # --- windows -----------------------------------------------------------
    def _build_settings(self):
        f = ttk.Frame(self.root, padding=14)
        f.grid()
        self.engine_var = tk.StringVar(value=ENGINES[self.settings.engine])
        self.lang_var = tk.StringVar(value=LANGUAGES[self.settings.target_language][0])
        self.hotkey_var = tk.StringVar(value=self.settings.hotkey)
        self.model_var = tk.StringVar(value=self.settings.claude_model)
        rows = (
            ("翻譯引擎", ttk.Combobox(f, textvariable=self.engine_var, state="readonly",
                                  values=list(ENGINES.values()), width=28)),
            ("目標語言", ttk.Combobox(f, textvariable=self.lang_var, state="readonly",
                                  values=[v[0] for v in LANGUAGES.values()], width=28)),
            ("快速鍵", ttk.Entry(f, textvariable=self.hotkey_var, width=31)),
            ("Claude 模型", ttk.Entry(f, textvariable=self.model_var, width=31)),
        )
        for i, (label, widget) in enumerate(rows):
            ttk.Label(f, text=label).grid(row=i, column=0, sticky="w", pady=4, padx=(0, 12))
            widget.grid(row=i, column=1, pady=4)
        ttk.Button(f, text="套用並儲存", command=self.apply).grid(row=4, column=1, sticky="e", pady=(8, 4))
        self.main_status = tk.StringVar(value="正在註冊快速鍵…")
        ttk.Label(f, textvariable=self.main_status, wraplength=340, justify="left").grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Label(f, text="可將此視窗最小化；關閉視窗會結束程式。", foreground="#666").grid(
            row=6, column=0, columnspan=2, sticky="w")

    def _build_popup(self):
        p = self.popup = tk.Toplevel(self.root)
        p.withdraw()
        p.title("翻譯")
        p.attributes("-topmost", True)
        p.attributes("-toolwindow", True)
        p.minsize(360, 180)
        p.protocol("WM_DELETE_WINDOW", self.close_popup)
        p.bind("<Escape>", lambda e: self.close_popup())
        bar = ttk.Frame(p, padding=(8, 6))
        bar.pack(side="top", fill="x")
        self.popup_engine = ttk.Combobox(bar, state="readonly", values=list(ENGINES.values()), width=12)
        self.popup_engine.pack(side="left")
        self.popup_engine.bind("<<ComboboxSelected>>", lambda e: self._popup_engine_changed())
        self.retry_button = ttk.Button(bar, text="重新翻譯", command=self.translate)
        self.retry_button.pack(side="left", padx=6)
        self.copy_button = ttk.Button(bar, text="複製譯文", command=self.copy_result)
        self.copy_button.pack(side="right")
        self.popup_status = tk.StringVar()
        ttk.Label(p, textvariable=self.popup_status, padding=(8, 4), foreground="#555").pack(
            side="bottom", fill="x")
        body = ttk.Frame(p)
        body.pack(fill="both", expand=True)
        scroll = ttk.Scrollbar(body)
        scroll.pack(side="right", fill="y")
        self.text = tk.Text(body, wrap="word", font=FONT, padx=10, pady=8, relief="flat",
                            yscrollcommand=scroll.set, state="disabled", width=1, height=1)
        self.text.pack(side="left", fill="both", expand=True)
        self.text.bind("<Button-1>", lambda e: self.text.focus_set())
        self.text.bind("<Control-a>", self._select_all)
        scroll.configure(command=self.text.yview)

    def _select_all(self, _event):
        self.text.tag_add("sel", "1.0", "end-1c")
        return "break"

    # --- settings ----------------------------------------------------------
    def apply(self):
        try:
            hotkey = canonical(self.hotkey_var.get())
        except ValueError as e:
            self.main_status.set(str(e))
            return
        model = self.model_var.get().strip()
        if not model:
            self.main_status.set("Claude 模型名稱不能空白。")
            return
        self.settings.engine = next(k for k, v in ENGINES.items() if v == self.engine_var.get())
        self.settings.target_language = next(
            k for k, v in LANGUAGES.items() if v[0] == self.lang_var.get())
        self.settings.claude_model = model
        self._save()
        # The hotkey is saved only once Windows has accepted it.
        self._pending_hotkey = hotkey
        self.hotkeys.set_hotkey(hotkey)

    def _save(self):
        try:
            config.save(self.settings)
        except OSError:
            self.main_status.set("無法寫入 settings.json，這次的設定不會保留。")

    def _hotkey_result(self, error):
        if self._pending_hotkey and not error:
            self.settings.hotkey = self._pending_hotkey
            self._save()
        self._pending_hotkey = None
        self.hotkey_var.set(self.settings.hotkey)
        if error:
            self.main_status.set(error)
            self.root.deiconify()
        else:
            self.main_status.set(f"執行中。反白文字後按 {self.settings.hotkey}。")

    def _popup_engine_changed(self):
        self.settings.engine = next(k for k, v in ENGINES.items() if v == self.popup_engine.get())
        self.engine_var.set(self.popup_engine.get())
        self._save()
        self.popup_engine.selection_clear()
        self.translate()

    # --- popup -------------------------------------------------------------
    def _set_text(self, value):
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", value)
        self.text.configure(state="disabled")

    def show_popup(self):
        cursor, work = winapi.cursor_and_work_area()
        scale = self.root.winfo_fpixels("1i") / 96
        frame = int(40 * scale)  # title bar and borders, outside Tk's own size
        width = min(int(500 * scale), work[2] - work[0] - frame)
        height = min(int(320 * scale), work[3] - work[1] - frame)
        x, y = place_popup(cursor, (width + frame // 2, height + frame), work)
        self.popup.geometry(f"{width}x{height}+{x}+{y}")
        self.popup.deiconify()
        self.popup.lift()
        self.popup.focus_force()
        self.text.focus_set()

    def close_popup(self):
        self._job += 1  # stops a running translation
        self.popup.withdraw()

    def copy_result(self):
        value = self.text.get("1.0", "end-1c")
        if value:
            self.root.clipboard_clear()
            self.root.clipboard_append(value)
            self.popup_status.set("已複製譯文。")

    def _show_message(self, message, retry=False):
        self._set_text(message)
        self.popup_status.set("按 Esc 關閉")
        self.copy_button.state(["disabled"])
        self.retry_button.state(["!disabled" if retry else "disabled"])
        self.popup_engine.configure(state="readonly" if retry else "disabled")

    # --- translating -------------------------------------------------------
    def translate(self):
        if not self.source:
            return
        self._job += 1
        job = self._job
        self.popup_engine.set(ENGINES[self.settings.engine])
        self._show_message("翻譯中…", retry=True)
        self.popup_status.set(f"原文共 {len(self.source)} 個字元")
        threading.Thread(target=self._work, daemon=True,
                         args=(job, replace(self.settings), self.source)).start()

    def _work(self, job, settings, source):
        def progress(i, total):
            if job != self._job:
                raise _Cancelled
            if total > 1:
                self.events.put(("progress", (job, f"翻譯中…（第 {i}／{total} 段）")))
        try:
            result = self._make_engine(settings).translate(source, settings.target_language, progress)
            self.events.put(("translated", (job, settings.engine, result)))
        except _Cancelled:
            pass
        except TranslationError as e:
            self.events.put(("failed", (job, str(e))))
        except Exception as e:  # the type name holds no user text
            self.events.put(("failed", (job, f"發生未預期的錯誤（{type(e).__name__}）。")))

    # --- events ------------------------------------------------------------
    def _poll(self):
        try:
            while True:
                self._handle(*self.events.get_nowait())
        except queue.Empty:
            pass
        self._timer = self.root.after(30, self._poll)

    def _handle(self, kind, value):
        if kind == "hotkey":
            self._hotkey_result(value)
        elif kind == "captured":
            self.source, self.notice = normalize(value.text), value.notice
            self.translate()
            self.show_popup()
        elif kind == "error":
            self._job += 1
            self.source = ""
            self._show_message(value)
            self.show_popup()
        elif value[0] != self._job:
            return
        elif kind == "progress":
            self._set_text(value[1])
        elif kind == "failed":
            self._show_message(value[1], retry=True)
        elif kind == "translated":
            _, engine, result = value
            self._set_text(result)
            self.copy_button.state(["!disabled"])
            status = f"{ENGINES[engine]}｜原文共 {len(self.source)} 個字元｜Esc 關閉"
            self.popup_status.set(status + (f"\n{self.notice}" if self.notice else ""))

    def quit(self):
        self._job += 1
        self.root.after_cancel(self._timer)
        self.hotkeys.stop()
        self.root.destroy()

    def run(self):
        self.root.mainloop()


def main():
    winapi.enable_dpi_awareness()
    App().run()
