# -*- coding: utf-8 -*-
import os

import pytest

tkinter = pytest.importorskip("tkinter")

from packaging.installer import installer_gui


@pytest.mark.skipif(os.name != "nt", reason="Windows Tk only")
def test_close_is_refused_while_installing(tmp_path, monkeypatch):
    messages = []
    monkeypatch.setattr(
        installer_gui.messagebox,
        "showinfo",
        lambda *args, **kwargs: messages.append(args),
    )
    root = tkinter.Tk()
    root.withdraw()
    app = installer_gui.InstallerApp(root, tmp_path, tmp_path / "target")
    try:
        app.installing = True
        app.on_close()
        assert root.winfo_exists()
        assert messages
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="Windows Tk only")
def test_close_cancels_asr_and_waits(tmp_path, monkeypatch):
    monkeypatch.setattr(
        installer_gui.messagebox,
        "askyesno",
        lambda *args, **kwargs: True,
    )
    root = tkinter.Tk()
    root.withdraw()
    app = installer_gui.InstallerApp(root, tmp_path, tmp_path / "target")
    try:
        app.installing = False
        app.asr_running = True
        app.on_close()
        assert app.asr_cancel.is_set()
        assert app.close_when_done is True
        assert root.winfo_exists()
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="Windows Tk only")
def test_close_destroys_when_idle(tmp_path):
    root = tkinter.Tk()
    root.withdraw()
    app = installer_gui.InstallerApp(root, tmp_path, tmp_path / "target")
    app.installing = False
    app.asr_running = False
    app.on_close()
    with pytest.raises(tkinter.TclError):
        root.winfo_exists()


@pytest.mark.skipif(os.name != "nt", reason="Windows Tk only")
def test_existing_asr_is_preserved_without_offer(tmp_path, monkeypatch):
    monkeypatch.setattr(installer_gui, "asr_installed", lambda _t: True)
    asked = []
    monkeypatch.setattr(
        installer_gui.messagebox,
        "askyesno",
        lambda *args, **kwargs: asked.append(args) or False,
    )
    root = tkinter.Tk()
    root.withdraw()
    app = installer_gui.InstallerApp(root, tmp_path, tmp_path / "target")
    finished = []
    monkeypatch.setattr(app, "_finish", lambda: finished.append(True))
    try:
        app._on_install_done({"version": "1.0.0"})
        assert asked == []
        assert finished == [True]
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="Windows Tk only")
def test_existing_asr_runtime_update_is_started(tmp_path, monkeypatch):
    monkeypatch.setattr(installer_gui, "asr_installed", lambda _t: True)
    monkeypatch.setattr(
        installer_gui,
        "asr_runtime_needs_update",
        lambda _t: (True, "cpu", "旧版 ASR 依赖"),
    )
    root = tkinter.Tk()
    root.withdraw()
    app = installer_gui.InstallerApp(root, tmp_path, tmp_path / "target")
    started = []
    monkeypatch.setattr(
        app,
        "_start_asr",
        lambda flavor="auto", updating=False: started.append(
            (flavor, updating)
        ),
    )
    try:
        app._on_install_done({"version": "1.1.8"})
        assert started == [("cpu", True)]
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="Windows Tk only")
def test_asr_progress_event_updates_installer_status(tmp_path):
    root = tkinter.Tk()
    root.withdraw()
    app = installer_gui.InstallerApp(root, tmp_path, tmp_path / "target")
    try:
        app.queue.put(
            ("progress", "已下载 12.3/897.0 MB，3.5 MB/s，剩余 200 秒")
        )
        app._poll()
        text = app.status.cget("text")
        assert "已下载 12.3/897.0 MB" in text
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="Windows Tk only")
def test_install_error_sets_nonzero_exit_code(tmp_path, monkeypatch):
    monkeypatch.setattr(
        installer_gui.messagebox,
        "showerror",
        lambda *args, **kwargs: None,
    )
    root = tkinter.Tk()
    root.withdraw()
    app = installer_gui.InstallerApp(root, tmp_path, tmp_path / "target")
    app._on_install_error(RuntimeError("boom"))
    assert app.exit_code == 1
