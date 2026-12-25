import socket
import pytest
from src.utils.port_cleaner import is_port_in_use, cleanup_ports


def test_port_cleaner_detects_free_port():
    # An arbitrarily high port that is free
    free_port = 58921
    assert is_port_in_use(free_port) is False


def test_port_cleaner_detects_and_frees_bound_port():
    test_port = 58922
    # Bind a temporary socket
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", test_port))
    sock.listen(1)

    assert is_port_in_use(test_port) is True

    sock.close()
    assert is_port_in_use(test_port) is False


def test_sitecustomize_imports_cleanly():
    import sitecustomize
    assert sitecustomize is not None
