"""Reviewed facts in Neo4j. PostgreSQL records decisions and pending graph updates atomically."""

import os
import re
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from socket import gaierror

from neo4j import GraphDatabase, Query
from neo4j.exceptions import DriverError, Neo4jError

from .contracts.common import fingerprint
from .db import connect, current_model
from .errors import DomainError
from .facts import FACT_SQL


@lru_cache(maxsize=1)
def driver():
    return GraphDatabase.driver(
        os.environ["NEO4J_URI"],
        auth=("neo4j", Path("/keys/neo4j").read_text().strip()),
        connection_timeout=4,
        connection_acquisition_timeout=8,
        max_transaction_retry_time=4,
    )


@contextmanager
def session():
    try:
        with driver().session(database="neo4j") as conn:
            yield conn
    except (DriverError, Neo4jError) as exc:
        raise DomainError("graph_unavailable", "Neo4j 图谱暂不可用，请检查服务后重试。", 503) from exc
    except ValueError as exc:
        # The driver wraps a disappeared Compose hostname in ValueError rather than DriverError.
        if isinstance(exc.__cause__, gaierror):
            raise DomainError("graph_unavailable", "无法连接 Neo4j，请检查图数据库服务。", 503) from exc
        raise


def initialize():
    with session() as conn:
        for label in ("OCEntity", "OCFact", "OCGraph"):
            conn.run(f"CREATE CONSTRAINT IF NOT EXISTS FOR (n:{label}) REQUIRE n.id IS UNIQUE").consume()
    access(lambda conn: None)


def changed(db, ids):
    if ids:
        db.execute("UPDATE graph_state SET generation=generation+1 WHERE id=1")
        with db.cursor() as cur:
            cur.executemany(
                "INSERT INTO graph_dirty VALUES (%s) ON CONFLICT DO NOTHING", [(fid,) for fid in ids]
            )


def fact_record(row, types, relations):
    result = {
        k: row[k]
        for k in (
            "id",
            "version",
            "kind",
            "object_type",
            "subject",
            "field",
            "value",
            "unit_id",
            "quote",
            "revision_id",
            "filename",
            "number",
            "label",
        )
    }
    obj = types[row["object_type"]]
    result["type_name"] = obj["name"]
    if type(row["value"]) is int and not -(2**63) <= row["value"] < 2**63:
        result["value"] = str(row["value"])  # Preserve precision beyond Neo4j's integer range.
    result["source_id"] = fingerprint([row["object_type"], row["subject"]])
    if row["kind"] == "relation":
        relation = relations[row["field"]]
        result["field_name"] = relation["name"]
        result["target_type"] = relation["target"]
        result["target_id"] = fingerprint([result["target_type"], row["value"]])
    else:
        result["field_name"] = next(p["name"] for p in obj["properties"] if p["id"] == row["field"])
    return result


def write_graph(tx, generation, dirty, rows, names):
    if dirty is None:
        tx.run("MATCH (n) WHERE n:OCEntity OR n:OCFact DETACH DELETE n").consume()
    elif dirty:
        tx.run("MATCH ()-[r:OC_REL]->() WHERE r.id IN $ids DELETE r", ids=dirty).consume()
        tx.run("UNWIND $ids AS id MATCH (n:OCFact {id:id}) DETACH DELETE n", ids=dirty).consume()
    for start in range(0, len(rows), 500):
        batch = rows[start : start + 500]
        tx.run(
            """UNWIND $rows AS r MERGE (s:OCEntity {id:r.source_id})
            SET s.type_id=r.object_type,s.name=r.subject,s.type_name=r.type_name
            MERGE (f:OCFact {id:r.id}) SET f=r MERGE (s)-[:ASSERTS]->(f)""",
            rows=batch,
        ).consume()
        tx.run(
            """UNWIND $rows AS r MATCH (s:OCEntity {id:r.source_id})
            MERGE (t:OCEntity {id:r.target_id}) SET t.type_id=r.target_type,t.name=r.value,t.type_name=$names[r.target_type]
            MERGE (s)-[e:OC_REL {id:r.id}]->(t)
            SET e.field=r.field,e.name=r.field_name,e.unit_id=r.unit_id,e.revision_id=r.revision_id""",
            rows=[r for r in batch if r["kind"] == "relation"],
            names=names,
        ).consume()
    tx.run("MATCH (n:OCEntity) WHERE NOT (n)--() DELETE n").consume()
    tx.run(
        "MERGE (m:OCGraph {id:'community'}) SET m.generation=$generation", generation=generation
    ).consume()


def access(read):
    # This short lock serializes graph updates and reads for the single-user workspace.
    with connect() as db, session() as conn:
        state = db.execute("SELECT * FROM graph_state WHERE id=1 FOR UPDATE").fetchone()
        marker = conn.run("MATCH (m:OCGraph {id:'community'}) RETURN m.generation AS g").single()
        if not marker or marker["g"] != state["generation"] or state["synced"] != state["generation"]:
            dirty = None
            sql = FACT_SQL + " WHERE f.status='accepted' AND d.active=r.id AND NOT d.archived"
            params = ()
            if marker and marker["g"] == state["synced"]:
                dirty = [r["fact_id"] for r in db.execute("SELECT fact_id FROM graph_dirty")]
                sql += " AND f.id=ANY(%s)"
                params = (dirty,)
            model = current_model(db)["definition"]
            types = {o["id"]: o for o in model.get("objects", [])}
            names = {key: obj["name"] for key, obj in types.items()}
            relations = {r["id"]: r for r in model.get("relations", [])}
            rows = [fact_record(row, types, relations) for row in db.execute(sql, params)]
            conn.execute_write(write_graph, state["generation"], dirty, rows, names)
            db.execute("DELETE FROM graph_dirty")
            db.execute("UPDATE graph_state SET synced=generation WHERE id=1")
        return read(conn)


def sync_pending(db):
    if db.execute("SELECT 1 FROM graph_state WHERE generation<>synced").fetchone():
        access(lambda conn: None)


def confirmed(question, hits):
    return access(
        lambda conn: [
            r["fact"]
            for r in conn.run(
                """
        MATCH (f:OCFact)
        WITH f, toLower($q) CONTAINS toLower(f.subject) AS subj,
             toLower($q) CONTAINS toLower(f.field_name) AS field, f.unit_id IN $units AS hit
        WHERE subj OR field OR hit OR toLower($q) CONTAINS toLower(toString(f.value))
        RETURN properties(f) AS fact ORDER BY subj DESC, field DESC, hit DESC, f.id LIMIT 8""",
                q=question,
                units=[r["id"] for r in hits],
            )
        ]
    )


def entities(q):
    return access(
        lambda conn: [
            r["node"]
            for r in conn.run(
                """MATCH (n:OCEntity)
        WHERE toLower(n.name) CONTAINS toLower($q) RETURN properties(n) AS node
        ORDER BY n.name,n.type_id LIMIT 80""",
                q=q,
            )
        ]
    )


def walk(conn, entity, hops, direction, target=None, limit=20):
    if direction not in {"out", "in", "both"} or not 1 <= hops <= 4:
        raise DomainError("graph_path", "请选择 1 至 4 跳及有效的查询方向。", 422)
    paths = []
    for length in range(1, hops + 1):
        pattern = {"out": "-[r:OC_REL*%d]->", "in": "<-[r:OC_REL*%d]-", "both": "-[r:OC_REL*%d]-"}[
            direction
        ] % length
        cypher = (
            """MATCH p=(s:OCEntity {id:$entity})"""
            + pattern
            + """(t:OCEntity)
            WHERE ($target IS NULL OR t.id=$target) AND (length(p)=1 OR all(n IN nodes(p) WHERE single(x IN nodes(p) WHERE x=n)))
            RETURN [n IN nodes(p) | properties(n)] AS nodes,
                [a IN relationships(p) | a{.id,.field,.name,.revision_id,.unit_id,source_id:startNode(a).id,
                                                             target_id:endNode(a).id}] AS edges LIMIT $limit"""
        )
        paths.extend(conn.run(Query(cypher, timeout=5), entity=entity, target=target, limit=limit).data())
    return paths


def explore(entity, hops, direction, target=None):
    def read(conn):
        record = conn.run("MATCH (n:OCEntity {id:$id}) RETURN properties(n) AS n", id=entity).single()
        if not record:
            raise DomainError("entity_missing", "当前图谱中没有这个实体。", 404)
        attrs = conn.run(
            """MATCH (:OCEntity {id:$id})-[:ASSERTS]->(f:OCFact {kind:'property'})
                           RETURN properties(f) AS f ORDER BY f.field_name,f.id""",
            id=entity,
        )
        return {
            "entity": record["n"],
            "facts": [r["f"] for r in attrs],
            "paths": walk(conn, entity, hops, direction, target),
            "limit_per_depth": 20,
        }

    return access(read)


def related_values(conn, question, start, targets):
    """Resolve explicitly named relationships and a terminal property using the graph."""
    fields = conn.run(
        """MATCH (f:OCFact) WHERE $q CONTAINS f.field_name
        RETURN DISTINCT f.kind AS kind, f.field_name AS name""",
        q=question,
    ).data()
    relations = {f["name"] for f in fields if f["kind"] == "relation"}
    properties = [f["name"] for f in fields if f["kind"] == "property"]
    if not relations or not properties:
        return []
    words = "|".join(re.escape(n) for n in sorted(relations, key=len, reverse=True))
    steps = re.findall(words, question)
    if not 1 <= len(steps) <= 4:
        return []
    pattern = f"-[rels:OC_REL*{len(steps)}]-"
    cypher = (
        """MATCH p=(s:OCEntity {id:$start})"""
        + pattern
        + """(dest:OCEntity)
        MATCH (dest)-[:ASSERTS]->(f:OCFact)
        WHERE f.kind='property' AND f.field_name IN $properties AND (size($targets)=0 OR dest.id IN $targets)
        AND [a IN rels | a.name]=$steps AND (length(p)=1 OR all(n IN nodes(p) WHERE single(x IN nodes(p) WHERE x=n)))
        RETURN [n IN nodes(p) | properties(n)] AS nodes, [a IN rels | a{.id,.name,
          source_id:startNode(a).id,target_id:endNode(a).id}] AS edges, f.id AS property_id, f.field_name AS property_name LIMIT 8"""
    )
    return conn.run(
        Query(cypher, timeout=5), start=start, steps=steps, properties=properties, targets=targets
    ).data()


def paths_for_question(question, explicit):
    def read(conn):
        anchors = [
            r["n"]
            for r in conn.run(
                """MATCH (n:OCEntity) WHERE toLower($q) CONTAINS toLower(n.name)
                RETURN properties(n) AS n ORDER BY size(n.name) DESC, n.id LIMIT 16""",
                q=question,
            )
        ]
        # Prefer the longest mentioned entity at each position in the question.
        text = question.lower()
        mentions, covered = [], []
        for n in anchors:
            name = n["name"].lower()
            positions = []
            start = text.find(name)
            while start != -1:
                end = start + len(name)
                if not any(
                    left <= start and end <= right and right - left > len(name) for left, right in covered
                ):
                    positions.append((start, end))
                start = text.find(name, start + 1)
            if positions:
                mentions.append((positions[0][0], n))
                covered.extend(positions)
        anchors = [n for _, n in sorted(mentions, key=lambda item: item[0])]
        relational = any(
            word in question for word in ("关系", "联系", "关联", "路径", "多跳", "间接", "通过")
        )
        if not anchors:
            return [] if explicit else None
        start = anchors[0]
        targets = [n for n in anchors if n["name"] != start["name"]]
        if not explicit:
            values = related_values(conn, question, start["id"], [n["id"] for n in targets])
            if not values and not relational:
                return None
        else:
            values = []
        if any(n["name"] == start["name"] and n["id"] != start["id"] for n in anchors):
            raise DomainError("ambiguous_entity", "这个名称对应多个类型，请在知识图谱中选择具体实体。", 422)
        if len({n["name"] for n in targets}) != len(targets):
            raise DomainError("ambiguous_entity", "目标名称对应多个类型，请在知识图谱中选择具体实体。", 422)
        if values:
            return values
        paths = []
        for target in targets[:4] or [None]:
            paths.extend(walk(conn, start["id"], 4, "both", target and target["id"], limit=4))
        return sorted(paths, key=lambda p: len(p["edges"]))[:8]

    return access(read)
