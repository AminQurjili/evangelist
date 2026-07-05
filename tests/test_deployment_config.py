from pathlib import Path

import yaml


def test_compose_uses_non_conflicting_host_ports():
    compose = yaml.safe_load(Path("docker-compose.yml").read_text(encoding="utf-8"))

    assert compose["services"]["app"]["ports"] == ["8090:8080"]
    assert compose["services"]["postgres"]["ports"] == ["127.0.0.1:5434:5432"]


def test_deploy_workflow_initializes_server_checkout():
    workflow = yaml.safe_load(Path(".github/workflows/deploy.yml").read_text(encoding="utf-8"))

    deploy_steps = workflow["jobs"]["deploy"]["steps"]
    ssh_step = next(step for step in deploy_steps if step["name"] == "Deploy over SSH")
    script = ssh_step["with"]["script"]

    assert "if [ ! -d .git ]; then" in script
    assert "git init" in script
    assert 'cd "${DEPLOY_PATH}"' in script
    assert "https://github.com/${GITHUB_REPOSITORY}.git" in script
    assert "x-access-token:%s" in script
    assert 'git -c http.extraheader="${auth_header}" fetch origin main' in script
    assert "git checkout -B main FETCH_HEAD" in script
    assert "for attempt in 1 2 3 4 5 6 7 8 9 10; do" in script
    assert "curl --fail --silent --show-error http://127.0.0.1:8090/readyz" in script
    assert "docker compose logs --tail=200 app" in script
    assert "docker compose logs --tail=200 postgres" in script
    assert ssh_step["with"]["envs"] == "GITHUB_TOKEN,GITHUB_REPOSITORY,DEPLOY_PATH"
