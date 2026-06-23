"""
Base Memory — 抽象记忆存储

所有 Memory 模块继承此基类，提供统一的 CRUD 接口。
"""
from abc import ABC, abstractmethod
from src.storage.database import Database


class BaseMemory(ABC):
    """抽象记忆存储基类"""

    def __init__(self):
        self.db = Database.get()

    @abstractmethod
    def search(self, query: str, **kwargs) -> list[dict]:
        """搜索记忆。

        Args:
            query: 搜索键
            **kwargs: 额外过滤条件

        Returns:
            list[dict]: 匹配的记录列表，可能为空
        """
        ...

    @abstractmethod
    def insert(self, data: dict) -> int | None:
        """插入一条记忆记录。

        Args:
            data: 记录字段

        Returns:
            新记录 ID，或 None（插入失败时）
        """
        ...

    @abstractmethod
    def update(self, record_id: int, data: dict) -> bool:
        """更新一条记忆记录。

        Args:
            record_id: 记录主键
            data:       要更新的字段

        Returns:
            是否成功
        """
        ...
