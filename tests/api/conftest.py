"""API 测试公共 fixture：每个用例独立的临时库与测试客户端。"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest

from tests.api.api_support import ApiHarness


@pytest.fixture
def api(tmp_path: Path) -> Iterator[ApiHarness]:
    """提供已执行迁移并写入三个测试账号的 API 测试实例。"""
    harness = ApiHarness(tmp_path)
    try:
        yield harness
    finally:
        harness.close()
