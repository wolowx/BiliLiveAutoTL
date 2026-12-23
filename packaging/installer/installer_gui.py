# -*- coding: utf-8 -*-
"""安装器助手：复制 payload、创建 venv、可选安装 ASR。"""

from __future__ import annotations

import argparse
import queue
import subprocess
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

HERE = Path(__file__).resolve().parent
for _path in (HERE, HERE.parents[1] if len(HERE.parents) > 1 else HERE):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from packaging.installer.apply import install  # noqa: E402
from packaging.installer.asr_step import (  # noqa: E402
    asr_installed,
    asr_runtime_needs_update,
    run_asr,
)


class InstallerApp:
    def __init__(self, root: tk.Tk, payload: Path, target: Path):
        self.root = root
        self.payload = Path(payload)
        self.target = Path(target)
        self.queue: queue.Queue = queue.Queue()
        self.asr_cancel = threading.Event()
        self.asr_running = False
        self.asr_updating = False
        self.installing = True
        self.exit_code = 0
        self.close_when_done = False

        root.title("BiliLiveAutoTL 安装")
        root.geometry("620x420")
        root.minsize(520, 360)

        frame = ttk.Frame(root, padding=14)
        frame.pack(fill="both", expand=True)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(2, weight=1)

        self.status = ttk.Label(frame, text="准备安装…")
        self.status.grid(row=0, column=0, sticky="w")
        self.progress = ttk.Progressbar(frame, mode="indeterminate")
        self.progress.grid(row=1, column=0, sticky="ew", pady=8)
        self.progress.start(12)

        self.log = tk.Text(frame, height=14, state="disabled", wrap="word")
        self.log.grid(row=2, column=0, sticky="nsew")

        buttons = ttk.Frame(frame)
        buttons.grid(row=3, column=0, sticky="e", pady=(10, 0))
        self.cancel_button = ttk.Button(
            buttons, text="取消 ASR", command=self.cancel_asr,
            state="disabled",
        )
        self.cancel_button.pack(side="right")

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self.start_install)

    def _append(self, text: str) -> None:
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n")
        self.log.see("end")
        self.log.configure(state="disabled")

    def _progress(self, message: str) -> None:
        self.queue.put(("status", message))

    def start_install(self) -> None:
        self.status.configure(text="正在安装…")
        threading.Thread(target=self._install_worker, daemon=True).start()
        self.root.after(100, self._poll)

    def _install_worker(self) -> None:
        try:
            marker = install(
                self.payload, self.target, progress=self._progress
            )
            self.queue.put(("install_done", marker))
        except Exception as exc:  # noqa: BLE001
            self.queue.put(("install_error", exc))

    def _poll(self) -> None:
        try:
            while True:
                kind, value = self.queue.get_nowait()
                if kind == "status":
                    self.status.configure(text=str(value))
                    self._append(str(value))
                elif kind == "line":
                    self._append(str(value))
                elif kind == "progress":
                    text = str(value).strip()
                    if text:
                        self.status.configure(text=f"语音识别：{text}")
                elif kind == "install_done":
                    self._on_install_done(value)
                elif kind == "install_error":
                    self._on_install_error(value)
                elif kind == "asr_done":
                    self._on_asr_done(value)
                elif kind == "asr_error":
                    self._on_asr_error(value)
        except queue.Empty:
            pass
        try:
            if self.root.winfo_exists():
                self.root.after(150, self._poll)
        except tk.TclError:
            pass

    def _on_install_done(self, marker: dict) -> None:
        self.installing = False
        self.progress.stop()
        self.status.configure(text=f"安装完成：版本 {marker.get('version')}")
        self._append("机器人文件安装完成。")
        if asr_installed(self.target):
            self._append("已保留现有语音识别组件。")
            needs_update, flavor, reason = asr_runtime_needs_update(
                self.target
            )
            if needs_update:
                self._append(f"语音识别运行时需要更新：{reason}")
                if flavor == "cuda" and not messagebox.askyesno(
                    "更新语音识别运行库",
                    "检测到语音识别运行库需要更新（CUDA 版约 3GB）。\n\n"
                    "选“否”可稍后在设置窗口“组件”页重新安装。",
                    parent=self.root,
                ):
                    self._finish()
                    return
                self._start_asr(flavor, updating=True)
                return
            self._finish()
            return
        if messagebox.askyesno(
            "安装语音识别",
            "现在安装语音识别组件吗？\n\n"
            "约 4~6GB，需要联网，走国内镜像；\n"
            "可以跳过，之后在设置窗口“组件”页安装。",
            parent=self.root,
        ):
            self._start_asr()
        else:
            self._finish()

    def _on_install_error(self, exc: Exception) -> None:
        self.installing = False
        self.exit_code = 1
        self.progress.stop()
        self.status.configure(text="安装失败")
        messagebox.showerror("安装失败", str(exc), parent=self.root)
        self.root.destroy()

    def _start_asr(self, flavor: str = "auto", *, updating: bool = False) -> None:
        self.asr_running = True
        self.asr_updating = updating
        self.asr_cancel.clear()
        self.cancel_button.configure(state="normal")
        self.status.configure(
            text=(
                "正在更新语音识别运行库，请稍候…"
                if updating
                else "正在安装语音识别，请稍候…"
            )
        )
        self._append(
            "正在更新语音识别运行库（PyTorch），请稍候…"
            if updating
            else "正在安装语音识别组件（运行时与模型），请稍候…"
        )
        self.progress.start(12)
        python = self.target / "python" / "python.exe"
        threading.Thread(
            target=self._asr_worker, args=(python, flavor), daemon=True
        ).start()

    def _asr_worker(self, python: Path, flavor: str) -> None:
        try:
            ok = run_asr(
                self.target,
                python,
                on_line=lambda line: self.queue.put(("line", line)),
                on_progress=lambda text: self.queue.put(("progress", text)),
                cancel=self.asr_cancel,
                flavor=flavor,
            )
            self.queue.put(("asr_done", ok))
        except Exception as exc:  # noqa: BLE001
            self.queue.put(("asr_error", exc))

    def cancel_asr(self) -> None:
        if self.asr_running:
            self.asr_cancel.set()
            self.status.configure(text="正在取消 ASR…")

    def on_close(self) -> None:
        if self.installing:
            messagebox.showinfo(
                "安装进行中",
                "机器人文件还在安装，请等待完成后再关闭。",
                parent=self.root,
            )
            return
        if self.asr_running:
            if not messagebox.askyesno(
                "取消语音识别",
                "语音识别仍在安装，取消并关闭窗口吗？",
                parent=self.root,
            ):
                return
            self.asr_cancel.set()
            self.close_when_done = True
            self.status.configure(text="正在取消语音识别…")
            return
        self.root.destroy()

    def _on_asr_done(self, ok: bool) -> None:
        self.asr_running = False
        self.progress.stop()
        self.cancel_button.configure(state="disabled")
        action = "更新" if self.asr_updating else "安装"
        if ok:
            self._append(f"语音识别{action}完成。")
            self.status.configure(text=f"语音识别{action}完成")
        else:
            self._append(f"语音识别{action}已取消。")
            self.status.configure(text=f"语音识别{action}未完成")
        if self.close_when_done:
            self.root.destroy()
            return
        self._finish()

    def _on_asr_error(self, exc: Exception) -> None:
        self.asr_running = False
        self.progress.stop()
        self.cancel_button.configure(state="disabled")
        action = "更新" if self.asr_updating else "安装"
        self._append(f"语音识别{action}失败：{exc}")
        if self.close_when_done:
            self.root.destroy()
            return
        messagebox.showwarning(
            "语音识别未完成",
            f"语音识别{action}失败：\n{exc}\n\n"
            "机器人已安装，可以之后在设置窗口“组件”页重试。",
            parent=self.root,
        )
        self._finish()

    def _finish(self) -> None:
        self.progress.stop()
        if self.close_when_done:
            self.root.destroy()
            return
        if messagebox.askyesno(
            "安装完成",
            "安装已完成。现在打开设置窗口吗？",
            parent=self.root,
        ):
            pythonw = self.target / ".venv" / "Scripts" / "pythonw.exe"
            script = self.target / "tools" / "settings_gui.py"
            try:
                subprocess.Popen(
                    [str(pythonw), str(script)],
                    cwd=str(self.target),
                )
            except OSError as exc:
                messagebox.showerror(
                    "打开设置失败", str(exc), parent=self.root
                )
        self.root.destroy()


def run_quiet(payload: Path, target: Path) -> int:
    try:
        marker = install(
            Path(payload),
            Path(target),
            progress=lambda message: print(message, flush=True),
        )
    except Exception as exc:  # noqa: BLE001
        print(f"install failed: {exc}", file=sys.stderr, flush=True)
        return 1
    print(f"installed {marker.get('version')}", flush=True)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--payload", required=True)
    parser.add_argument("--target", required=True)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    if args.quiet:
        return run_quiet(Path(args.payload), Path(args.target))
    root = tk.Tk()
    app = InstallerApp(root, Path(args.payload), Path(args.target))
    root.mainloop()
    return app.exit_code


if __name__ == "__main__":
    raise SystemExit(main())
