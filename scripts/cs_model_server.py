"""模块五独立本地推理服务：加载 Qwen2.5-3B-Instruct 基座 + LoRA 适配器，提供 HTTP /generate。

平台后端不安装 torch/transformers/peft；本脚本在独立 Python 环境中运行：

    python -m venv .venv-cs-model
    .venv-cs-model/Scripts/pip install -r scripts/cs_model_server_requirements.txt
    .venv-cs-model/Scripts/python scripts/cs_model_server.py \\
        --base-model D:/models/Qwen2.5-3B-Instruct \\
        --adapter D:/code/lora_电商客服_v3.tar.gz \\
        --host 127.0.0.1 --port 8010

协议（与 contexts/cs_operations/infrastructure/model_adapter.py 对齐）：
    GET  /health   -> {"status": "ok"}
    POST /generate -> 请求 {"system": "...", "user": "...", "maxNewTokens": 256}
                      响应 {"text": "..."}
平台后端配置 CS_MODEL_ENABLED=true、CS_MODEL_BASE_URL=http://127.0.0.1:8010 后启用；
单次生成最多 1 次调用、不自动重试，失败/超时降级确定性草稿模板。
"""

from __future__ import annotations

import argparse
import json
import shutil
import tarfile
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

DEFAULT_BASE_MODEL = "D:/models/Qwen2.5-3B-Instruct"
DEFAULT_ADAPTER = "D:/code/lora_电商客服_v3.tar.gz"
DEFAULT_MAX_NEW_TOKENS = 256


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """解析命令行参数。

    Args:
        argv: 参数列表；None 表示使用进程参数。

    Returns:
        已解析的 argparse.Namespace。
    """
    parser = argparse.ArgumentParser(description="模块五本地 LoRA 客服模型 HTTP 推理服务")
    parser.add_argument(
        "--base-model", default=DEFAULT_BASE_MODEL, help="Qwen2.5-3B-Instruct 本地目录"
    )
    parser.add_argument(
        "--adapter", default=DEFAULT_ADAPTER, help="LoRA 适配器目录或 tar.gz 压缩包"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8010)
    parser.add_argument("--max-new-tokens", type=int, default=DEFAULT_MAX_NEW_TOKENS)
    return parser.parse_args(argv)


def resolve_adapter_path(adapter: str) -> Path:
    """解析 LoRA 适配器路径：目录直接返回；tar.gz 解压到临时目录后返回目录。

    Args:
        adapter: 适配器目录或 tar.gz 压缩包路径。

    Returns:
        包含 adapter_config.json 等文件的适配器目录。

    Raises:
        FileNotFoundError: 路径不存在。
        ValueError: 压缩包内含越界路径。
    """
    path = Path(adapter)
    if path.is_dir():
        return path
    if not path.is_file():
        raise FileNotFoundError(f"adapter not found: {adapter}")
    target = Path(tempfile.mkdtemp(prefix="cs_lora_adapter_")).resolve()
    with tarfile.open(path, "r:gz") as archive:
        for member in archive.getmembers():
            member_path = (target / member.name).resolve()
            if member_path != target and target not in member_path.parents:
                raise ValueError(f"unsafe tar member path: {member.name}")
            if member.isdir():
                member_path.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                member_path.parent.mkdir(parents=True, exist_ok=True)
                source = archive.extractfile(member)
                if source is not None:
                    member_path.write_bytes(source.read())
    return target


def filter_adapter_config(
    config: dict[str, object], allowed_keys: set[str]
) -> dict[str, object]:
    """仅保留当前 peft 版本 LoraConfig 支持的字段（兼容新版 peft 保存的配置）。"""
    return {key: value for key, value in config.items() if key in allowed_keys}


def prepare_adapter_dir(adapter_dir: Path, allowed_keys: set[str] | None = None) -> Path:
    """清洗 adapter_config.json 中当前 peft 不认识的字段；有改动时返回临时副本目录。

    Args:
        adapter_dir: 解压/已有的适配器目录。
        allowed_keys: 允许保留的字段集合；None 时按已安装 peft 的 LoraConfig 字段计算。

    Returns:
        可直接用于 PeftModel.from_pretrained 的目录路径。
    """
    config_path = adapter_dir / "adapter_config.json"
    if not config_path.is_file():
        return adapter_dir
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        return adapter_dir
    if allowed_keys is None:
        import dataclasses

        from peft import LoraConfig

        allowed_keys = {field.name for field in dataclasses.fields(LoraConfig)}
    filtered = filter_adapter_config(raw, allowed_keys)
    if filtered == raw:
        return adapter_dir
    target = Path(tempfile.mkdtemp(prefix="cs_lora_sanitized_"))
    for item in adapter_dir.iterdir():
        if item.is_file():
            shutil.copyfile(item, target / item.name)
    (target / "adapter_config.json").write_text(
        json.dumps(filtered, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return target


def build_messages(system_prompt: str, user_prompt: str) -> list[dict[str, str]]:
    """构造 Qwen chat template 需要的 system/user 消息列表。"""
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


def extract_messages(payload: dict[str, object]) -> tuple[list[dict[str, str]], str]:
    """从请求体提取消息列表与推理模式（lora/base）。

    支持 {"messages": [...]} 或 {"system": ..., "user": ...} 两种载荷。
    """
    raw_mode = str(payload.get("mode", "lora") or "lora").strip().lower()
    mode = raw_mode if raw_mode in ("lora", "base") else "lora"
    messages: list[dict[str, str]] = []
    raw_messages = payload.get("messages")
    if isinstance(raw_messages, list):
        for item in raw_messages:
            if (
                isinstance(item, dict)
                and item.get("role")
                and item.get("content") is not None
            ):
                messages.append(
                    {"role": str(item["role"]), "content": str(item["content"])}
                )
    if not messages:
        messages = build_messages(
            str(payload.get("system", "")), str(payload.get("user", ""))
        )
    return messages, mode


class ModelRuntime:
    """懒加载基座 + LoRA 适配器的推理运行时（仅在实际运行时导入 torch 等依赖）。"""

    def __init__(self, base_model: str, adapter: str, max_new_tokens: int) -> None:
        import torch
        from peft import PeftModel
        from transformers import AutoModelForCausalLM, AutoTokenizer

        base_path = Path(base_model)
        if not base_path.exists():
            raise FileNotFoundError(f"base model not found: {base_model}")
        adapter_dir = prepare_adapter_dir(resolve_adapter_path(adapter))
        self._torch = torch
        self.max_new_tokens = max_new_tokens
        cuda = torch.cuda.is_available()
        if cuda:
            dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
        else:
            dtype = torch.float32
        self.tokenizer = AutoTokenizer.from_pretrained(str(base_path), local_files_only=True)
        model = AutoModelForCausalLM.from_pretrained(
            str(base_path),
            torch_dtype=dtype,
            device_map={"": 0 if cuda else "cpu"},
            attn_implementation="sdpa",
            local_files_only=True,
        )
        self.model = PeftModel.from_pretrained(model, str(adapter_dir)).eval()

    def _decode(
        self, ids: object, attention: object, limit: int, mode: str
    ) -> object:
        """执行贪心解码；mode=base 时临时禁用 LoRA 适配器。"""
        kwargs = {
            "attention_mask": attention,
            "max_new_tokens": limit,
            "do_sample": False,
            "num_beams": 1,
            "temperature": None,
            "top_p": None,
            "top_k": None,
            "pad_token_id": self.tokenizer.pad_token_id,
        }
        if mode == "base":
            with self.model.disable_adapter():
                return self.model.generate(ids, **kwargs)
        return self.model.generate(ids, **kwargs)

    def generate(
        self,
        messages: list[dict[str, str]],
        max_new_tokens: int | None = None,
        mode: str = "lora",
    ) -> str:
        """按 chat template 编码、贪心解码并返回新生成的文本（支持 lora/base）。"""
        encoded = self.tokenizer.apply_chat_template(
            messages, tokenize=True, add_generation_prompt=True, return_tensors="pt"
        )
        if self._torch.is_tensor(encoded):
            ids = encoded
        else:
            ids = encoded["input_ids"]
        ids = ids.to(self.model.device)
        attention = self._torch.ones_like(ids)
        limit = max_new_tokens if max_new_tokens and max_new_tokens > 0 else self.max_new_tokens
        with self._torch.inference_mode():
            output = self._decode(ids, attention, limit, mode)
        return self.tokenizer.decode(
            output[0, ids.size(1) :], skip_special_tokens=True
        ).strip()


def make_handler(runtime: ModelRuntime, max_new_tokens: int) -> type[BaseHTTPRequestHandler]:
    """构造绑定运行时的 HTTP 处理器类（/health 与 /generate）。"""

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            """关闭默认访问日志，避免输出请求细节。"""
            return

        def _send_json(self, status: int, payload: dict[str, object]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            """健康检查。"""
            if self.path == "/health":
                self._send_json(200, {"status": "ok"})
                return
            self._send_json(404, {"error": "not found"})

        def do_POST(self) -> None:
            """生成接口：解析 system/user/maxNewTokens 并返回 text。"""
            if self.path != "/generate":
                self._send_json(404, {"error": "not found"})
                return
            length = int(self.headers.get("Content-Length", "0") or 0)
            try:
                payload = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._send_json(400, {"error": "invalid json"})
                return
            if not isinstance(payload, dict):
                self._send_json(400, {"error": "invalid payload"})
                return
            messages, mode = extract_messages(payload)
            if not any(
                item["role"] == "user" and item["content"].strip() for item in messages
            ):
                self._send_json(400, {"error": "user prompt is required"})
                return
            try:
                limit = int(payload.get("maxNewTokens", max_new_tokens))
            except (TypeError, ValueError):
                limit = max_new_tokens
            try:
                text = runtime.generate(messages, limit, mode)
            except Exception as exc:  # noqa: BLE001 - 只返回异常类型，不暴露细节
                self._send_json(500, {"error": type(exc).__name__})
                return
            self._send_json(200, {"text": text})

    return Handler


def main(argv: list[str] | None = None) -> None:
    """启动独立推理服务。"""
    args = parse_args(argv)
    runtime = ModelRuntime(args.base_model, args.adapter, args.max_new_tokens)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(runtime, args.max_new_tokens))
    print(f"CS model server listening on http://{args.host}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
