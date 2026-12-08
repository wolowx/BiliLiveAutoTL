# 组件下载提速 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 Python、pip 依赖、PyTorch、ASR 模型、ffmpeg、Ollama 本体和 Ollama 模型在国内网络下都能下载，并把大文件下载从单连接提速到多连接、支持断点续传和镜像回退。

**Architecture:** `src/components.py` 的 `download_to_file` 增加镜像列表、Range 多连接、单流续传和速度/ETA 回调；组件清单与 requirements 改用国内镜像；Ollama 模型改从 ModelScope 下载 GGUF 后用 `ollama create` 导入，绕开慢速 registry.ollama.ai。

**Tech Stack:** Python 3.12、httpx、pytest、ModelScope HTTP API、Ollama CLI。

**Spec:** 本次实测报告（2026-12-09）与用户要求“所有组件都能下载，不要下载得很慢”。实测：PyPI 0.07MB/s→清华 3.03MB/s（4 连接 6.38）；PyTorch 官方 0.5MB/s→南大 1.77；ModelScope 模型单流 1.9~2.5MB/s→4 连接 8.29；Ollama registry 0.19MB/s→ModelScope GGUF 1.9~8.3；Ollama 本体 1.74GB 无国内快源。

## Global Constraints

- 不改 `E:\LiveTranslate` / `E:\BiliDanmakuBridge`；只用小号；Key/凭据不入日志。
- 所有下载仍必须校验 `expected_size`/`expected_sha256`（提供时）。
- 不破坏现有 CLI/测试接口；`download_to_file` 旧参数保持兼容。
- Windows 路径与中文目录可用；Ollama 模型文件名/路径保持 ASCII 优先。
- 基线：524 项测试通过；每个任务结束跑全量 pytest 并本地提交，不推送。
- 镜像只是默认值，`components.json` 仍可由用户覆盖。

## Review Focus

- 服务器忽略 Range/返回 200：必须回退单流，不能把整个文件重复写入。
- 首个镜像 5xx/超时：必须尝试下一个镜像并清理 `.part`。
- 下载中断后重跑：已下载部分不能被截断或重复。
- pip 镜像缺包：requirements 同时保留 PyPI 作为 extra index，避免装不上。
- ModelScope 文件名含 `/` 或空格：URL 必须正确编码，`ollama create` Modelfile 路径必须可读。

---

### Task 1: 国内镜像与索引配置

**Files:**
- Modify: `components.example.json`
- Modify: `requirements.txt`
- Modify: `requirements-asr-cuda.txt`
- Modify: `requirements-asr-cpu.txt`
- Test: `tests/test_components.py`, `tests/test_asr_setup.py`

**Interfaces:**
- Produces: `components.example.json` fields `python.url`/`python.mirror`/`python.sha256`/`python.size`, `ollama.mirror`, `ffmpeg.note`.

- [ ] **Step 1: 写失败测试**

```python
def test_example_manifest_has_fast_python_mirror():
    data = load_manifest(json_files_root() / "components.example.json")
    assert "huaweicloud.com" in data["python"]["url"]
    assert data["python"]["sha256"] == "67b5635e80ea51072b87941312d00ec8927c4db9ba18938f7ad2d27b328b95fb"
    assert data["python"]["size"] == 26964224
    assert data["ollama"]["mirror"].startswith("https://gh-proxy.com/")
```

requirements 测试：读取三个文件，断言含 `pypi.tuna.tsinghua.edu.cn`；ASR 文件含 `mirrors.nju.edu.cn/pytorch/whl`。

- [ ] **Step 2: 跑测试确认失败**
- [ ] **Step 3: 修改配置**

`components.example.json`:
- `python.url` = `https://mirrors.huaweicloud.com/python/3.12.10/python-3.12.10-amd64.exe`
- `python.mirror` = `https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe`
- `python.sha256` = `67b5...95fb`
- `python.size` = `26964224`
- `ollama.url` 保持 GitHub，`ollama.mirror` = `https://gh-proxy.com/https://github.com/ollama/ollama/releases/download/v0.40.21/ollama-windows-amd64.zip`
- `ollama.sha256` = `fa72024c5efea1161a595d09838e045f2a100feb8ab0c01f4d5b3c9d92c64130`
- `ffmpeg.note` = 说明优先使用 imageio-ffmpeg

requirements:
- `requirements.txt` 首行 `-i https://pypi.tuna.tsinghua.edu.cn/simple` + `--extra-index-url https://pypi.org/simple`
- `requirements-asr-cuda.txt` 首行清华 index，`--extra-index-url https://mirrors.nju.edu.cn/pytorch/whl/cu126`
- `requirements-asr-cpu.txt` 首行清华 index，`--extra-index-url https://mirrors.nju.edu.cn/pytorch/whl/cpu`

- [ ] **Step 4: 跑测试**
- [ ] **Step 5: 提交** `feat: use domestic mirrors for component downloads`

### Task 2: 下载器支持镜像回退、续传、多连接和速度统计

**Files:**
- Modify: `src/components.py:140-204`
- Test: `tests/test_components.py`

**Interfaces:**
- `download_to_file(url: str, dest: Path, *, expected_sha256: str = "", expected_size: int | None = None, client: httpx.Client | None = None, progress=None, mirrors: Sequence[str] | None = None, connections: int = 4, resume: bool = True, on_stats=None) -> Path`
- `on_stats(downloaded: int, total: int, speed_bps: float, eta_seconds: float)`
- 保持旧 `progress(total)` 兼容。

- [ ] **Step 1: 写失败测试**
  - `test_download_to_file_falls_back_to_mirror`: 第一个 URL 500，mirror 200。
  - `test_download_to_file_resumes_partial`: 预置 `.part` 一半，handler 断言 `Range` 并返回后半。
  - `test_download_to_file_parallel_ranges`: handler 解析 `Range` 返回切片，断言至少 2 个 Range 请求，最终字节正确。
  - `test_download_to_file_reports_stats`: `on_stats` 最后 downloaded == total。
- [ ] **Step 2: 跑测试确认失败**
- [ ] **Step 3: 实现**
  - 探测 `Range: bytes=0-0`；206 支持，200 单流。
  - 多连接：每个区间写 `dest.part.N`，完成后拼接；单流写 `.part`，支持从 `.part` 大小续传。
  - 候选顺序：`url` + `mirrors`；每个候选失败清理临时文件并重试下一个。
  - 每秒/每 1MB 调 `on_stats`；保留 `progress`。
  - 完成后统一校验 size/SHA256，再 `replace(dest)`。
- [ ] **Step 4: 跑全量测试**
- [ ] **Step 5: 提交** `feat: mirror fallback and parallel resume downloads`

### Task 3: CLI 使用镜像/多连接并显示速度和 ETA

**Files:**
- Modify: `tools/python_setup.py:70-100`
- Modify: `tools/ollama_setup.py:150-190`
- Modify: `tools/components.py:80-110`
- Test: `tests/test_python_runtime.py`, `tests/test_ollama_setup.py`（必要时新增 CLI 参数测试）

**Interfaces:**
- 三个 CLI 调 `download_to_file(..., mirrors=entry.get("mirror"), connections=4, resume=True, on_stats=print_stats)`.
- `print_stats` 输出 `已下载 X MB，Y MB/s，剩余 Z`（每秒最多一次）。

- [ ] **Step 1: 写失败测试**：mock `download_to_file`，断言收到 `mirrors`、`connections=4`、`resume=True`。
- [ ] **Step 2: 跑测试确认失败**
- [ ] **Step 3: 实现 CLI 接线和速度打印**
- [ ] **Step 4: 跑全量测试**
- [ ] **Step 5: 提交** `feat: show download speed and ETA in component CLIs`

### Task 4: Ollama 模型改走 ModelScope GGUF + ollama create

**Files:**
- Modify: `models.json`（为 Hunyuan-MT-7B 各量化加 `download`）
- Modify: `src/ollama_setup.py`
- Modify: `tools/ollama_setup.py:cmd_pull`
- Test: `tests/test_ollama_setup.py`

**Interfaces:**
- `model_download_url(entry: dict) -> str`：`https://modelscope.cn/api/v1/models/{repo}/repo?Revision={rev}&FilePath={quote(file)}`
- `ensure_model(model_id: str, *, ollama_exe: str, models_dir: Path, catalog: list[dict], runner, downloader=None, progress=None) -> str`：有 `download.kind=="modelscope"` 时下载 GGUF、写 Modelfile、执行 `ollama create <model_id> -f <modelfile>`；否则执行 `ollama pull <model_id>`。
- Modelfile 内容：`FROM {gguf.as_posix()}`。

- [ ] **Step 1: 写失败测试**
  - `test_model_download_url_encodes_file`
  - `test_ensure_model_uses_modelscope_and_ollama_create`
  - `test_ensure_model_falls_back_to_pull_without_download`
- [ ] **Step 2: 跑测试确认失败**
- [ ] **Step 3: 实现**，并给 Hunyuan 五档填：
  - repo `DevQuasar/tencent.Hunyuan-MT-7B-GGUF`，file `tencent.Hunyuan-MT-7B.Q5_K_M.gguf` 等。
- [ ] **Step 4: 跑全量测试**
- [ ] **Step 5: 提交** `feat: import Ollama models from ModelScope GGUF`

### Task 5: 文档与最终验证

**Files:**
- Modify: `README.md`
- Modify: `docs/superpowers/specs/2026-10-19-bili-live-auto-translate-design.md`
- Test: 全量 `pytest`

- [ ] 更新组件页说明：国内镜像、多连接、续传、Ollama 本体限速说明、ModelScope GGUF 导入。
- [ ] 更新测试数量与变更记录。
- [ ] 跑 `.venv\Scripts\python.exe -m pytest -q`，记录通过数。
- [ ] 提交 `docs: document component download mirrors and speeds`。
