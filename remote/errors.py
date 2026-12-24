"""受控端核心的异常类型。

传输层 (WS / gRPC / PeerJS) 只认 ``RemoteError`` 的 ``code`` / ``message``,
把它们翻译成各自的错误帧或 gRPC status; 业务层 (``remote/ops/*``) 只管抛。
放在单独模块是为了让各 op 模块只依赖错误类型与参数助手, 不必反向 import
``remote.service`` (否则 ``service`` 与 ``ops`` 会形成循环导入)。
"""

from __future__ import annotations

__all__ = ["RemoteError"]


class RemoteError(Exception):
    """带错误码的业务异常。传输层负责把它变成错误响应。"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message}