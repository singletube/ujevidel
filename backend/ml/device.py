import torch


def get_compute_device() -> torch.device:
    """
    Безопасно выбирает устройство (CUDA GPU или CPU).
    Выполняет пробную операцию на GPU, чтобы корректно обработать случаи
    несовместимости драйвера/архитектуры (например, старый PyTorch на RTX 5060 Blackwell).
    """
    if torch.cuda.is_available():
        try:
            dev = torch.device("cuda")
            probe = torch.tensor([1.0, 2.0], device=dev)
            _ = (probe * 2.0).sum().item()
            return dev
        except Exception:
            pass
    return torch.device("cpu")


def get_device_label() -> str:
    dev = get_compute_device()
    if dev.type == "cuda":
        try:
            name = torch.cuda.get_device_name(0)
            return f"cuda ({name})"
        except Exception:
            return "cuda"
    return "cpu"
