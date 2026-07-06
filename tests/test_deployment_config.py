from pathlib import Path

import yaml


def test_compose_uses_non_conflicting_host_ports():
    compose = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))

    assert compose["services"]["app"]["ports"] == ["8090:8080"]
    assert compose["services"]["postgres"]["ports"] == ["127.0.0.1:5434:5432"]
