import os
import re
from pathlib import Path
from jinja2 import Environment, FileSystemLoader
from app.config import settings

TEMPLATES_DIR = Path(__file__).parent / "templates" / "k8s"

jinja_env = Environment(
    loader=FileSystemLoader(str(TEMPLATES_DIR)),
    autoescape=False,
    trim_blocks=True,
    lstrip_blocks=True
)

def slugify(text: str) -> str:
    text = re.sub(r"[^\w\s-]", "", text.lower()).strip()
    return re.sub(r"[-\s]+", "-", text)

def render_manifests(
    project_name: str,
    environment: str = "staging",
    image_uri: str | None = None,
    replicas: int = 2,
    container_port: int = 8000,
    host_domain: str | None = None,
    env_vars: dict[str, str] | None = None,
    namespace: str | None = None
) -> dict[str, str]:
    cfg = settings()
    project_slug = slugify(project_name)
    ns = namespace or cfg.kubernetes_namespace
    img = image_uri or f"{cfg.registry_host}/{project_slug}:latest"
    domain = host_domain or f"{project_slug}-{environment}.teamdeploy.local"
    variables = env_vars or {}

    context = {
        "project_slug": project_slug,
        "environment": environment,
        "namespace": ns,
        "image_uri": img,
        "replicas": replicas,
        "container_port": container_port,
        "host_domain": domain,
        "env_vars": variables,
    }

    dep_tpl = jinja_env.get_template("deployment.yaml.j2")
    svc_tpl = jinja_env.get_template("service.yaml.j2")
    ing_tpl = jinja_env.get_template("ingress.yaml.j2")

    dep_yaml = dep_tpl.render(**context)
    svc_yaml = svc_tpl.render(**context)
    ing_yaml = ing_tpl.render(**context)
    combined = f"{dep_yaml}\n---\n{svc_yaml}\n---\n{ing_yaml}"

    return {
        "deployment_yaml": dep_yaml,
        "service_yaml": svc_yaml,
        "ingress_yaml": ing_yaml,
        "combined_yaml": combined,
    }
