"""Read only allowlisted project reference snapshots; never fetch URLs or local files."""

from urllib.parse import urlparse

from sqlalchemy import select

from healthops.models import ReferenceChunk

REPOSITORY_PATH = "/HuihanCui/ac215_Megatron/blob/"
DOCUMENTS = {
    f"knowledge/own/{name}.md": f"own-{name}"
    for name in (
        "healthops-guide",
        "channels-and-hrv",
        "statistical-definitions",
        "warnings-glossary",
        "reconciliation",
    )
}


def project_source(session, url: str) -> dict | None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.netloc != "github.com":
        return None
    if not parsed.path.startswith(REPOSITORY_PATH) or parsed.query or parsed.fragment:
        return None
    _, _, path = parsed.path.removeprefix(REPOSITORY_PATH).partition("/")
    if path in DOCUMENTS:
        rows = session.scalars(
            select(ReferenceChunk)
            .where(ReferenceChunk.source_id == DOCUMENTS[path], ReferenceChunk.url == url)
            .order_by(ReferenceChunk.chunk_index)
        ).all()
        if not rows:
            return None
        return {
            "title": rows[0].source_title,
            "origin": "Project document in this installation's knowledge index",
            "path": path,
            "sections": [{"heading": row.section, "text": row.text} for row in rows],
        }
    from healthops.tools.daily_summary import DEFINITIONS as daily
    from healthops.tools.period_comparison import PERIOD_DEFINITIONS as period
    from healthops.tools.reconcile import DEFINITIONS as reconciliation

    definitions = {
        "src/api-service/healthops/tools/daily_summary.py": daily,
        "src/api-service/healthops/tools/period_comparison.py": period,
        "src/api-service/healthops/tools/reconcile.py": reconciliation,
    }
    if path not in definitions:
        return None
    return {
        "title": "Project tool definitions",
        "origin": "Definitions used by this running API",
        "path": path,
        "sections": [{"heading": key, "text": value} for key, value in definitions[path].items()],
    }
