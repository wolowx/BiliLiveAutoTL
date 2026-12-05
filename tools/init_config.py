# -*- coding: utf-8 -*-
"""首次运行：复制配置模板，不覆盖已有文件。

用 Python 做复制，避免 .bat 里出现中文文件名导致的编码问题。
"""

from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]

PAIRS = (
    ("config.example.json", "config.json"),
    ("用户设置.example.ini", "用户设置.ini"),
    ("提示词.example.txt", "提示词.txt"),
    ("components.example.json", "components.json"),
)

for source_name, target_name in PAIRS:
    source = ROOT / source_name
    target = ROOT / target_name
    if target.exists():
        print(f"已存在，跳过：{target_name}")
    elif source.exists():
        shutil.copyfile(source, target)
        print(f"已创建：{target_name}")
    else:
        print(f"缺少模板：{source_name}")
