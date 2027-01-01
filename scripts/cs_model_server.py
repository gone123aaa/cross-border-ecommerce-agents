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


def build_messages(system_prompt: str, user_prompt: str) -> list[dict[str, str]]:
    """构造 Qwen chat template 需要的 system/user 消息列表。"""
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]


class ModelRuntime:
    """懒加载基座 + LoRA 适配器的推理运行时（仅在实际运行时导入 torch 等依赖）。"""

    def __init__(self, base_model: str, adapter: str, max_new_tokens: int) -> None:
        import torch
        from peft import PeftModel
        from transformers import AutoModelForCausalLM, AutoTokenizer

        base_path = Path(base_model)
        if not base_path.exists():
            raise FileNotFoundError(f"base model not found: {base_model}")
        adapter_dir = resolve_adapter_path(adapter)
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

    def generate(
        self, system_prompt: str, user_prompt: str, max_new_tokens: int | None = None
    ) -> str:
        """按 chat template 编码、贪心解码并返回新生成的文本。"""
        messages = build_messages(system_prompt, user_prompt)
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
            output = self.model.generate(
                ids,
                attention_mask=attention,
                max_new_tokens=limit,
                do_sample=False,
                num_beams=1,
                temperature=None,
                top_p=None,
                top_k=None,
                pad_token_id=self.tokenizer.pad_token_id,
            )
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
            system_prompt = str(payload.get("system", ""))
            user_prompt = str(payload.get("user", ""))
            if not user_prompt.strip():
                self._send_json(400, {"error": "user prompt is required"})
                return
            try:
                limit = int(payload.get("maxNewTokens", max_new_tokens))
            except (TypeError, ValueError):
                limit = max_new_tokens
            try:
                text = runtime.generate(system_prompt, user_prompt, limit)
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
