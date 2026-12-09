"""DozerDB / Neo4j 5.x knowledge base layer."""

from novelcraft.kb.connection import IsolationMode, Neo4jConnectionManager
from novelcraft.kb.memory import InMemoryKnowledgeBase
from novelcraft.kb.repository import KnowledgeBaseRepository

__all__ = [
    "InMemoryKnowledgeBase",
    "IsolationMode",
    "KnowledgeBaseRepository",
    "Neo4jConnectionManager",
]
