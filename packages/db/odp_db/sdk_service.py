"""Generate typed client SDKs from the published ontology (R4-3)."""

from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES, OntologyVersionStatus
from odp_core.ids import uuid7
from odp_db.models import AuditEvent, OntologyVersion, Project
from odp_db.ontology_service import ProjectNotFound

Language = Literal["typescript", "python"]


class SdkVersionNotFound(ValueError):
    code = "SDK_VERSION_NOT_FOUND"
    status_code = 404

    def __init__(self, version: int) -> None:
        super().__init__(f"published ontology version not found: {version}")


class SDKService:
    """Generate TypeScript or Python clients from ontology contracts."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def list_versions(
        self, project_id: uuid.UUID, principal: Principal
    ) -> list[dict[str, Any]]:
        """List published ontology versions available for SDK pinning."""

        require_role(principal, MEMBER_ROLES)
        rows = self.session.scalars(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project_id,
                OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
            )
            .order_by(OntologyVersion.version.desc())
        ).all()
        return [
            {
                "version": int(row.version),
                "sdkVersion": f"0.1.{int(row.version)}",
                "revision": int(row.revision),
                "publishedAt": row.published_at.isoformat() if row.published_at else None,
            }
            for row in rows
        ]

    def distribution_manifest(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        language: Language = "typescript",
        version: int | None = None,
    ) -> dict[str, Any]:
        """Registry metadata and integrity digest for a generated package."""

        filename, archive = self.generate_package(
            project_id, principal, language=language, version=version
        )
        return {
            "name": "odp-osdk",
            "sdkVersion": f"0.1.{filename.split('-v')[1].split('-')[0]}",
            "language": language,
            "filename": f"{filename}.zip",
            "sha256": hashlib.sha256(archive).hexdigest(),
            "size": len(archive),
            "registry": "npm" if language == "typescript" else "pypi",
            "install": (
                "npm install ./odp-sdk.tgz"
                if language == "typescript"
                else "pip install ./odp-sdk.zip"
            ),
        }

    def create_subscription(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        version: int,
        channel: str,
    ) -> dict[str, Any]:
        """Record a consumer's version pin as an audited subscription."""

        require_role(principal, MEMBER_ROLES)
        available = {item["version"] for item in self.list_versions(project_id, principal)}
        if version not in available:
            raise SdkVersionNotFound(version)
        project = self.session.get(Project, project_id)
        if project is None:
            raise ProjectNotFound(project_id)
        subscription_id = uuid7()
        self.session.add(
            AuditEvent(
                id=subscription_id,
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type="sdk.subscription_created",
                resource_type="sdk_subscription",
                resource_id=str(subscription_id),
                event_metadata={
                    "version": version,
                    "sdkVersion": f"0.1.{version}",
                    "channel": channel,
                    "subscriber": principal.subject,
                },
            )
        )
        self.session.commit()
        return {
            "id": str(subscription_id),
            "projectId": str(project_id),
            "version": version,
            "sdkVersion": f"0.1.{version}",
            "channel": channel,
        }

    def list_subscriptions(
        self, project_id: uuid.UUID, principal: Principal
    ) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        rows = self.session.scalars(
            select(AuditEvent)
            .where(
                AuditEvent.project_id == project_id,
                AuditEvent.event_type == "sdk.subscription_created",
            )
            .order_by(AuditEvent.created_at.desc())
        ).all()
        return [
            {
                "id": str(row.id),
                "version": (row.event_metadata or {}).get("version"),
                "sdkVersion": (row.event_metadata or {}).get("sdkVersion"),
                "channel": (row.event_metadata or {}).get("channel"),
                "subscriber": (row.event_metadata or {}).get("subscriber"),
                "createdAt": row.created_at.isoformat(),
            }
            for row in rows
        ]

    def _published(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        requested_version: int | None = None,
    ) -> tuple[OntologyVersion | None, dict[str, Any], uuid.UUID]:
        require_role(principal, MEMBER_ROLES)
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        version_statement = select(OntologyVersion).where(
            OntologyVersion.project_id == project.id,
            OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
        )
        if requested_version is not None:
            version_statement = version_statement.where(
                OntologyVersion.version == requested_version
            )
        selected = self.session.scalar(
            version_statement.order_by(OntologyVersion.version.desc()).limit(1)
        )
        if requested_version is not None and selected is None:
            raise SdkVersionNotFound(requested_version)
        version = selected
        raw_spec = (version.schema_json.get("spec") if version is not None else {}) or {}
        spec = raw_spec if isinstance(raw_spec, dict) else {}
        return version, spec, project.id

    def _parts(self, spec: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        objects = [item for item in spec.get("objectTypes") or [] if isinstance(item, dict)]
        actions = [item for item in spec.get("actionTypes") or [] if isinstance(item, dict)]
        queries = [item for item in spec.get("queryTypes") or [] if isinstance(item, dict)]
        return objects, actions, queries

    def generate(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        language: Language = "typescript",
        version: int | None = None,
    ) -> str:
        _version, spec, project_id = self._published(project_id, principal, version)
        objects, actions, _queries = self._parts(spec)
        if language == "python":
            return self._python(project_id, objects, actions)
        return self._typescript(project_id, objects, actions)

    def generate_package(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        language: Language = "typescript",
        version: int | None = None,
    ) -> tuple[str, bytes]:
        """Return a version-bound, installable OSDK package as a ZIP archive."""

        version_row, spec, pid = self._published(project_id, principal, version)
        ontology_version = int(version_row.version) if version_row is not None else 0
        sdk_version = f"0.1.{ontology_version}"
        objects, actions, queries = self._parts(spec)
        code = (
            self._python(pid, objects, actions, queries)
            if language == "python"
            else self._typescript(pid, objects, actions, queries)
        )
        manifest = {
            "generator": "odp-core-osdk",
            "sdkVersion": sdk_version,
            "ontologyVersion": ontology_version,
            "language": language,
            "projectId": str(pid),
        }
        header = (
            f"# ODP Core SDK ({language}) v{sdk_version}\n\n"
            f"Generated from ontology version {ontology_version}. "
            "Do not edit generated sources by hand; regenerate after publishing a new version.\n\n"
        )
        if language == "typescript":
            readme = header + (
                "Install with `npm install ./odp-sdk.tgz` or copy `src/index.ts` "
                "into your project.\n\n"
                "```ts\n"
                "const client = new OdpClient('https://api.example.com', 'PROJECT_UUID', token);\n"
                "```\n"
            )
        else:
            readme = header + (
                "Install with `pip install .` from this directory.\n\n"
                "```python\n"
                "from odp_sdk.client import OdpClient\n"
                "client = OdpClient('https://api.example.com', 'PROJECT_UUID', token)\n"
                "```\n"
            )
        files: dict[str, str] = {
            "manifest.json": json.dumps(manifest, indent=2, ensure_ascii=False),
            "README.md": readme,
        }
        if language == "typescript":
            files.update(
                {
                    "package.json": json.dumps(
                        {
                            "name": "odp-osdk",
                            "version": sdk_version,
                            "main": "dist/index.js",
                            "types": "dist/index.d.ts",
                            "files": ["dist", "README.md"],
                            "scripts": {
                                "build": "tsc -p tsconfig.json",
                                "prepublishOnly": "npm run build",
                            },
                            "devDependencies": {"typescript": "^5.4.0"},
                        },
                        indent=2,
                    ),
                    "tsconfig.json": json.dumps(
                        {
                            "compilerOptions": {
                                "target": "ES2020",
                                "module": "ESNext",
                                "moduleResolution": "node",
                                "declaration": True,
                                "strict": True,
                                "outDir": "dist",
                            },
                            "include": ["src"],
                        },
                        indent=2,
                    ),
                    "src/index.ts": code,
                }
            )
        else:
            files.update(
                {
                    "pyproject.toml": (
                        "[build-system]\nrequires = ['setuptools>=68']\nbuild-backend = 'setuptools.build_meta'\n\n"
                        "[project]\nname = 'odp-osdk'\n"
                        f"version = '{sdk_version}'\ndescription = 'Generated ODP Core typed SDK'\n"
                        "readme = 'README.md'\n"
                        "requires-python = '>=3.10'\ndependencies = ['httpx']\n\n"
                        "[tool.setuptools]\npackages = ['odp_sdk']\n"
                        "package-data = { odp_sdk = ['py.typed'] }\n"
                    ),
                    "odp_sdk/__init__.py": "from .client import OdpClient\n\n__all__ = ['OdpClient']\n",
                    "odp_sdk/py.typed": "",
                    "odp_sdk/client.py": code,
                }
            )
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            for path, content in files.items():
                archive.writestr(path, content)
        return f"odp-sdk-v{ontology_version}-{language}", buffer.getvalue()

    # ------------------------------------------------------------------
    # Type mapping
    # ------------------------------------------------------------------

    @staticmethod
    def _base_type(data_type: Any) -> str:
        if isinstance(data_type, dict):
            return str(data_type.get("type") or "json")
        return "json"

    @classmethod
    def _ts_type(cls, data_type: Any) -> str:
        name = cls._base_type(data_type)
        mapping = {
            "string": "string",
            "enum": "string",
            "duration": "string",
            "objectRef": "string",
            "date": "string",
            "timestamp": "string",
            "time": "string",
            "integer": "number",
            "long": "number",
            "double": "number",
            "decimal": "number",
            "boolean": "boolean",
            "array": "unknown[]",
            "struct": "Record<string, unknown>",
            "json": "unknown",
        }
        return mapping.get(name, "unknown")

    @classmethod
    def _py_type(cls, data_type: Any) -> str:
        name = cls._base_type(data_type)
        mapping = {
            "string": "str",
            "enum": "str",
            "duration": "str",
            "objectRef": "str",
            "date": "str",
            "timestamp": "str",
            "time": "str",
            "integer": "int",
            "long": "int",
            "double": "float",
            "decimal": "float",
            "boolean": "bool",
            "array": "list[Any]",
            "struct": "dict[str, Any]",
            "json": "Any",
        }
        return mapping.get(name, "Any")

    @staticmethod
    def _snake(name: str) -> str:
        result: list[str] = []
        for index, char in enumerate(name):
            if char.isupper() and index:
                result.append("_")
            result.append(char.lower())
        return "".join(result)

    # ------------------------------------------------------------------
    # TypeScript
    # ------------------------------------------------------------------

    def _typescript(
        self,
        project_id: uuid.UUID,
        objects: list[dict[str, Any]],
        actions: list[dict[str, Any]],
        queries: list[dict[str, Any]] | None = None,
    ) -> str:
        lines = [
            "// Generated by ODP Core OSDK — do not edit by hand.",
            f"// Project: {project_id}",
            "",
            "export interface OdpPage<T> { items: T[]; total: number; limit: number; offset: number }",
            "",
        ]
        for obj in objects:
            name = obj.get("apiName")
            if not isinstance(name, str):
                continue
            lines.append(f"export interface {name} {{")
            for prop in obj.get("properties") or []:
                if not isinstance(prop, dict) or not isinstance(prop.get("apiName"), str):
                    continue
                optional = "" if prop.get("required") else "?"
                lines.append(
                    f"  {prop['apiName']}{optional}: {self._ts_type(prop.get('dataType'))};"
                )
            lines.append("}")
            lines.append("")
        for action in actions:
            name = action.get("apiName")
            if not isinstance(name, str):
                continue
            lines.append(f"export interface {name}Input {{")
            for param in action.get("parameters") or []:
                if not isinstance(param, dict) or not isinstance(param.get("name"), str):
                    continue
                optional = "" if param.get("required") else "?"
                lines.append(
                    f"  {param['name']}{optional}: {self._ts_type(param.get('dataType'))};"
                )
            lines.append("}")
            lines.append("")
        lines.extend(
            [
                "export class OdpClient {",
                "  constructor(private baseUrl: string, private projectId: string, private token?: string) {}",
                "",
                "  private async request<T>(path: string, init?: RequestInit): Promise<T> {",
                "    const headers: Record<string, string> = { 'Content-Type': 'application/json' };",
                "    if (this.token) headers['Authorization'] = `Bearer ${this.token}`;",
                "    const response = await fetch(`${this.baseUrl}${path}`, { ...init, headers });",
                "    if (!response.ok) throw new Error(`ODP ${response.status}`);",
                "    return response.json() as Promise<T>;",
                "  }",
            ]
        )
        for obj in objects:
            name = obj.get("apiName")
            if not isinstance(name, str):
                continue
            lines.extend(
                [
                    "",
                    f"  list{name}(limit = 50, offset = 0): Promise<OdpPage<{name}>> {{",
                    f"    return this.request(`/api/v1/projects/${{this.projectId}}/objects/{name}?limit=${{limit}}&offset=${{offset}}`);",
                    "  }",
                    "",
                    f"  get{name}(primaryKey: string): Promise<{name}> {{",
                    f"    return this.request(`/api/v1/projects/${{this.projectId}}/objects/{name}/${{encodeURIComponent(primaryKey)}}`);",
                    "  }",
                ]
            )
        for action in actions:
            name = action.get("apiName")
            if not isinstance(name, str):
                continue
            lines.extend(
                [
                    "",
                    f"  execute{name}(input: {name}Input): Promise<unknown> {{",
                    f"    return this.request(`/api/v1/projects/${{this.projectId}}/actions/{name}/execute`, {{",
                    "      method: 'POST',",
                    "      body: JSON.stringify(input),",
                    "    });",
                    "  }",
                ]
            )
        lines.extend(
            [
                "",
                "  listLinks(objectType: string, primaryKey: string, linkType?: string): Promise<OdpPage<unknown>> {",
                "    const query = linkType ? `&linkType=${encodeURIComponent(linkType)}` : '';",
                "    return this.request(",
                "      `/api/v1/projects/${this.projectId}/objects/${objectType}/${encodeURIComponent(primaryKey)}/links?limit=50${query}`",
                "    );",
                "  }",
                "",
                "  runQuery(queryType: string, params: Record<string, unknown>): Promise<unknown> {",
                "    return this.request(`/api/v1/projects/${this.projectId}/queries/${queryType}/run`, {",
                "      method: 'POST',",
                "      body: JSON.stringify(params),",
                "    });",
                "  }",
                "}",
                "",
                f"// Bound to project {project_id}. Pass the same UUID to OdpClient.",
                "",
            ]
        )
        for query in queries or []:
            name = query.get("apiName")
            if isinstance(name, str):
                lines.append(f"// Query type available: {name} (runQuery)")
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Python
    # ------------------------------------------------------------------

    def _python(
        self,
        project_id: uuid.UUID,
        objects: list[dict[str, Any]],
        actions: list[dict[str, Any]],
        queries: list[dict[str, Any]] | None = None,
    ) -> str:
        lines = [
            '"""Generated by ODP Core OSDK — do not edit by hand."""',
            f"# Project: {project_id}",
            "",
            "from dataclasses import dataclass",
            "from typing import Any",
            "import httpx",
            "",
            "@dataclass",
            "class OdpPage:",
            "    items: list[Any]",
            "    total: int",
            "    limit: int",
            "    offset: int",
            "",
        ]
        for obj in objects:
            name = obj.get("apiName")
            if not isinstance(name, str):
                continue
            lines.append(f"@dataclass\nclass {name}:")
            props = [
                prop
                for prop in obj.get("properties") or []
                if isinstance(prop, dict) and isinstance(prop.get("apiName"), str)
            ]
            if not props:
                lines.append("    pass")
            for prop in props:
                field_type = self._py_type(prop.get("dataType"))
                default = " = None" if not prop.get("required") else ""
                lines.append(f"    {prop['apiName']}: {field_type}{default}")
            lines.append("")
        for action in actions:
            name = action.get("apiName")
            if not isinstance(name, str):
                continue
            lines.append(f"@dataclass\nclass {name}Input:")
            params = [
                param
                for param in action.get("parameters") or []
                if isinstance(param, dict) and isinstance(param.get("name"), str)
            ]
            if not params:
                lines.append("    pass")
            for param in params:
                field_type = self._py_type(param.get("dataType"))
                default = " = None" if not param.get("required") else ""
                lines.append(f"    {param['name']}: {field_type}{default}")
            lines.append("")
        lines.extend(
            [
                "class OdpClient:",
                '    """Minimal typed client; project_id is your project UUID."""',
                "",
                "    def __init__(self, base_url: str, project_id: str, token: str | None = None):",
                "        self.base_url = base_url.rstrip('/')",
                "        self.project_id = project_id",
                "        self.token = token",
                "",
                "    def _headers(self) -> dict[str, str]:",
                '        headers = {"Content-Type": "application/json"}',
                "        if self.token:",
                '            headers["Authorization"] = f"Bearer {self.token}"',
                "        return headers",
                "",
                "    def request(self, path: str, **kwargs: Any) -> Any:",
                "        with httpx.Client() as client:",
                "            response = client.request(",
                "                kwargs.pop('method', 'GET'),",
                '                f"{self.base_url}{path}",',
                "                headers=self._headers(),",
                "                **kwargs,",
                "            )",
                "        response.raise_for_status()",
                "        return response.json()",
            ]
        )
        for obj in objects:
            name = obj.get("apiName")
            if not isinstance(name, str):
                continue
            lines.extend(
                [
                    "",
                    f"    def list_{self._snake(name)}(self, limit: int = 50, offset: int = 0) -> OdpPage:",
                    '        return self.request(',
                    f'            f"/api/v1/projects/{{self.project_id}}/objects/{name}?limit={{limit}}&offset={{offset}}",',
                    "        )",
                    "",
                    f"    def get_{self._snake(name)}(self, primary_key: str) -> {name}:",
                    '        return self.request(',
                    f'            f"/api/v1/projects/{{self.project_id}}/objects/{name}/{{primary_key}}",',
                    "        )",
                ]
            )
        for action in actions:
            name = action.get("apiName")
            if not isinstance(name, str):
                continue
            lines.extend(
                [
                    "",
                    f"    def execute_{self._snake(name)}(self, payload: {name}Input) -> Any:",
                    '        from dataclasses import asdict',
                    '        return self.request(',
                    f'            f"/api/v1/projects/{{self.project_id}}/actions/{name}/execute",',
                    "            method='POST',",
                    "            json=asdict(payload),",
                    "        )",
                ]
            )
        lines.extend(
            [
                "",
                "    def list_links(self, object_type: str, primary_key: str, link_type: str | None = None) -> Any:",
                "        suffix = f'&linkType={link_type}' if link_type else ''",
                "        return self.request(",
                "            f'/api/v1/projects/{self.project_id}/objects/{object_type}/{primary_key}/links?limit=50{suffix}'",
                "        )",
                "",
                "    def run_query(self, query_type: str, params: dict[str, Any]) -> Any:",
                "        return self.request(",
                "            f'/api/v1/projects/{self.project_id}/queries/{query_type}/run',",
                "            method='POST',",
                "            json=params,",
                "        )",
                "",
            ]
        )
        for query in queries or []:
            name = query.get("apiName")
            if isinstance(name, str):
                lines.append(f"# Query type available: {name} (run_query)")
        lines.append("")
        return "\n".join(lines)
