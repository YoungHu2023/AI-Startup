"""Local multi-agent software project builder."""

__all__ = ["DeliveryManager"]


def __getattr__(name: str):
    if name == "DeliveryManager":
        from llm_startup.orchestrator import DeliveryManager

        return DeliveryManager
    raise AttributeError(name)
