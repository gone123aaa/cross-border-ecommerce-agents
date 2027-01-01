"""独立推理服务脚本纯函数测试：适配器路径解析、消息构造与参数解析（不导入 torch）。"""

from __future__ import annotations

import importlib.util
import io
import tarfile
from pathlib import Path
from types import ModuleType

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_script() -> ModuleType:
    path = REPO_ROOT / "scripts" / "cs_model_server.py"
    spec = importlib.util.spec_from_file_location("cs_model_server_script", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_resolve_adapter_path_directory_and_tar(tmp_path: Path) -> None:
    """适配器可直接是目录，也可为 tar.gz 压缩包（解压到临时目录后返回）。"""
    module = _load_script()
    adapter_dir = tmp_path / "adapter"
    adapter_dir.mkdir()
    assert module.resolve_adapter_path(str(adapter_dir)) == adapter_dir

    tar_path = tmp_path / "lora.tar.gz"
    with tarfile.open(tar_path, "w:gz") as archive:
        payload = b'{"peft_type": "LORA"}'
        info = tarfile.TarInfo("./adapter_config.json")
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))
    extracted = module.resolve_adapter_path(str(tar_path))
    assert extracted.is_dir()
    assert (extracted / "adapter_config.json").is_file()


def test_build_messages_and_parse_args() -> None:
    """构造 chat 消息与命令行参数默认值。"""
    module = _load_script()
    assert module.build_messages("系统提示", "用户问题") == [
        {"role": "system", "content": "系统提示"},
        {"role": "user", "content": "用户问题"},
    ]
    args = module.parse_args(
        [
            "--base-model",
            "D:/models/Qwen2.5-3B-Instruct",
            "--adapter",
            "D:/code/lora_电商客服_v3.tar.gz",
            "--port",
            "8010",
        ]
    )
    assert args.host == "127.0.0.1"
    assert args.port == 8010
    assert args.max_new_tokens == 256
    assert args.base_model == "D:/models/Qwen2.5-3B-Instruct"
